"""Emptying an account without closing it.

The person keeps the account itself: the name, the way in (username, password, messengers, API keys, the
sessions already open) and the time zone. Everything they kept in it goes, and they start again with the one
empty personal book a new account has.

What is only theirs is destroyed. What other people also use is not theirs to destroy, so there they simply
leave: the book, its records and its members stay exactly as they were. A shared book they *own* cannot be
left without an owner, so it passes to a member first. That differs from closing an account, which refuses
until the book is handed over by hand: a reset names who takes each book before it is agreed to.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..activity import recorder
from ..activity.models import ActivityEvent
from ..banks.models import BankAccount, BankAccountLink
from ..books.models import Book, BookType, Membership
from ..books.service import BookService
from ..income.models import IncomeLink
from .models import AuditEvent, User

# Signing in and out, keys: about the way into the account, which a reset keeps, not about its books.
KEPT_CATEGORY = "account"


@dataclass(frozen=True)
class ResetPreview:
    """What a reset would do, by name, before it is agreed to."""

    books_to_delete: List[str]
    # (book, who takes it over)
    books_to_pass_on: List[Tuple[str, str]]
    books_to_leave: List[str]


@dataclass
class _Plan:
    delete: List[Book] = field(default_factory=list)
    pass_on: List[Tuple[Book, User]] = field(default_factory=list)
    leave: List[Book] = field(default_factory=list)


async def _plan(session: AsyncSession, user_id: uuid.UUID, *, lock: bool) -> _Plan:
    books = BookService(session)
    plan = _Plan()
    owned = select(Book).where(Book.owner_user_id == user_id).order_by(Book.created_at)
    if lock:
        # Accepting an invitation takes the same lock, so nobody can join a book between finding it
        # empty and destroying it.
        owned = owned.with_for_update()
    for book in (await session.scalars(owned)).all():
        heir = await books.heir(book.id)
        if heir is None:
            plan.delete.append(book)
        else:
            plan.pass_on.append((book, heir))
    plan.leave = list(
        await session.scalars(
            select(Book).join(Membership, Membership.book_id == Book.id)
            .where(
                Membership.user_id == user_id, Membership.is_active.is_(True),
                Book.owner_user_id != user_id,
            )
            .order_by(Book.created_at)
        )
    )
    return plan


async def preview(session: AsyncSession, user_id: uuid.UUID) -> ResetPreview:
    plan = await _plan(session, user_id, lock=False)
    return ResetPreview(
        books_to_delete=[book.name for book in plan.delete],
        books_to_pass_on=[(book.name, heir.display_name) for book, heir in plan.pass_on],
        books_to_leave=[book.name for book in plan.leave],
    )


async def empty_account(
    session: AsyncSession, user: User, holder_name: str
) -> Optional[Tuple[str, str]]:
    """Take everything out of the account. The caller gives it its fresh book.

    Returns the currency and calendar their first personal book was kept in, so the fresh one is kept in
    the same: starting again is not a reason to go back to guessing them from the time zone.
    """
    books = BookService(session)
    plan = await _plan(session, user.id, lock=True)
    units = next(
        ((b.base_currency, b.calendar) for b in plan.delete if b.type is BookType.PERSONAL), None
    )

    # The links that wrote income into this person's books, before the books at either end of them go.
    await session.execute(delete(IncomeLink).where(IncomeLink.user_id == user.id))

    for book, heir in plan.pass_on:
        await books.transfer_ownership(user.id, book.id, heir.id)
        await books.leave_book(user.id, book.id)
    for book in plan.leave:
        await books.leave_book(user.id, book.id)

    doomed = [book.id for book in plan.delete]
    # The log of a destroyed book goes with it, and destroying it is not logged row by row.
    with recorder.paused():
        await session.execute(delete(ActivityEvent).where(ActivityEvent.book_id.in_(doomed)))
        for book_id in doomed:
            await books.delete_book(user.id, book_id)
        await session.execute(
            delete(ActivityEvent).where(
                ActivityEvent.user_id == user.id,
                ActivityEvent.book_id.is_(None),
                ActivityEvent.category != KEPT_CATEGORY,
            )
        )
        await _let_go_of_bank_accounts(session, user.id, holder_name)

    # The notification choices of a new account.
    for name in ("digest_enabled", "digest_hour", "reminder_days"):
        setattr(user, name, User.__table__.c[name].default.arg)
    session.add(AuditEvent(user_id=user.id, action="user.reset"))
    await session.flush()
    return units


async def _let_go_of_bank_accounts(
    session: AsyncSession, user_id: uuid.UUID, holder_name: str
) -> None:
    """Delete the person's bank accounts, except where a book they left still has money recorded on one.

    Such an account is part of that book's ledger, so it stays there, and an account must have an owner.
    It cannot be the book's new owner: one account may serve several books, and its owner sees them all.
    So it goes to a nameless account nobody can sign in to, as it does when a person closes theirs.
    """
    await session.execute(
        delete(BankAccount).where(
            BankAccount.owner_user_id == user_id,
            BankAccount.id.notin_(select(BankAccountLink.bank_account_id)),
        )
    )
    left = (
        await session.scalars(select(BankAccount.id).where(BankAccount.owner_user_id == user_id))
    ).all()
    if not left:
        return
    holder = User(display_name=holder_name, is_active=False)
    session.add(holder)
    await session.flush()
    await session.execute(
        update(BankAccount).where(BankAccount.id.in_(left)).values(owner_user_id=holder.id)
    )
