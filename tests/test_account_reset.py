"""Emptying an account: everything of its own goes, what others share stays theirs, the way in is kept."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select

from kasbbook.modules.activity.models import ActivityEvent
from kasbbook.modules.banks.models import BankAccount
from kasbbook.modules.banks.service import BankService
from kasbbook.modules.books.models import Book, BookType, Permission, Role
from kasbbook.modules.books.service import BookService
from kasbbook.modules.identity.models import DEMO_USERNAME, Provider, User
from kasbbook.modules.identity.service import DEFAULT_BOOK_NAME, IdentityService
from kasbbook.modules.income.service import IncomeSyncService
from kasbbook.modules.ledger.models import Flow, JournalLine, Scope, Transaction
from kasbbook.modules.ledger.service import LedgerService
from kasbbook.shared.errors import NotFound, ValidationError
from tests.test_api_auth import bearer, register
from tests.test_conversation import conversation, press, says

pytestmark = pytest.mark.asyncio

DAY = date(2026, 8, 24)
TG = Provider.TELEGRAM


async def count(session, model):
    return (await session.execute(select(func.count(model.id)))).scalar_one()


async def person(session, name, external_id):
    return await IdentityService(session).create_account_from_messenger(TG, external_id, display_name=name)


async def sale(session, book, user, amount=250_000, **extra):
    return await LedgerService(session).record(
        book.id, user.id, Flow.INCOME, Scope.WORK, "فروش", amount, occurred_on=DAY, **extra
    )


async def test_everything_of_ones_own_goes_and_the_way_in_stays(session):
    identity, books = IdentityService(session), BookService(session)
    me = await person(session, "عماد", "1")
    await identity.set_password(me.id, "a-good-password")
    await identity.set_username(me.id, "emad")
    await identity.update_profile(me.id, digest_enabled=False, digest_hour=7, timezone="Asia/Dubai")
    shop = await books.create_book(me.id, "مغازه", BookType.BUSINESS)
    bank = await BankService(session).create(
        me.id, bank_name="ملت", holder_name="عماد", opening_balance=900, book_ids=[shop.id]
    )
    await sale(session, shop, me, bank_account_id=bank.id)

    await identity.reset_account(me.id)

    mine = await books.books_for_user(me.id)
    assert [(b.name, b.type) for b in mine] == [(DEFAULT_BOOK_NAME, BookType.PERSONAL)]
    assert await count(session, Book) == 1
    for model in (Transaction, JournalLine, BankAccount):
        assert await count(session, model) == 0
    assert (me.display_name, me.timezone) == ("عماد", "Asia/Dubai")
    assert (me.digest_enabled, me.digest_hour, me.reminder_days) == (True, 21, 3)
    assert (await identity.user_for_identity(TG, "1")).id == me.id
    assert (await identity.authenticate("emad", "a-good-password")).id == me.id


async def test_the_fresh_book_keeps_the_money_and_calendar_already_in_use(session):
    """The zone follows the browser, so guessing from it again would change someone's currency."""
    identity, books = IdentityService(session), BookService(session)
    me = await person(session, "عماد", "1")
    first = (await books.books_for_user(me.id))[0]
    await sale(session, first, me)
    await identity.update_profile(me.id, timezone="Asia/Kabul")

    await identity.reset_account(me.id)

    fresh = (await books.books_for_user(me.id))[0]
    assert fresh.id != first.id
    assert (fresh.base_currency, fresh.calendar) == ("IRT", "jalali")


async def test_a_book_of_someone_else_is_only_left(session):
    books = BookService(session)
    owner, me = await person(session, "سارا", "1"), await person(session, "عماد", "2")
    team = await books.create_book(owner.id, "کارگاه", BookType.TEAM)
    await books.add_member(owner.id, team.id, me.id, Role.ADMIN)
    recorded = await sale(session, team, me)

    preview = await IdentityService(session).reset_preview(me.id)
    await IdentityService(session).reset_account(me.id)

    assert preview.books_to_leave == ["کارگاه"]
    assert (preview.books_to_delete, preview.books_to_pass_on) == ([DEFAULT_BOOK_NAME], [])
    assert team.id not in [b.id for b in await books.books_for_user(me.id)]
    with pytest.raises(NotFound):
        await books.require(team.id, me.id, Permission.VIEW_REPORTS)
    # Untouched for the others, entry and all, and the owner's own books are none of its business.
    assert len(await books.books_for_user(owner.id)) == 2
    assert (await session.get(Transaction, recorded.id)).actor_user_id == me.id
    debit, credit = await LedgerService(session).trial_balance(team.id)
    assert debit == credit == 250_000


async def test_a_shared_book_of_ones_own_passes_to_the_strongest_member(session):
    books = BookService(session)
    me = await person(session, "عماد", "1")
    viewer, manager = await person(session, "نوید", "2"), await person(session, "سارا", "3")
    team = await books.create_book(me.id, "کارگاه", BookType.TEAM)
    await books.add_member(me.id, team.id, viewer.id, Role.VIEWER)
    await books.add_member(me.id, team.id, manager.id, Role.ADMIN)
    await sale(session, team, me)

    preview = await IdentityService(session).reset_preview(me.id)
    await IdentityService(session).reset_account(me.id)

    assert preview.books_to_pass_on == [("کارگاه", "سارا")]
    assert (await books.get_book(team.id)).owner_user_id == manager.id
    assert (await books.membership(team.id, manager.id)).role is Role.OWNER
    assert {m.user_id for m in await books.members(team.id)} == {viewer.id, manager.id}
    assert await count(session, Transaction) == 1


async def test_a_colleague_added_by_name_does_not_keep_a_book_alive(session):
    books = BookService(session)
    me = await person(session, "عماد", "1")
    team = await books.create_book(me.id, "کارگاه", BookType.TEAM)
    named = await books.add_person(me.id, team.id, "رضا")
    named_id = named.user_id

    preview = await IdentityService(session).reset_preview(me.id)
    await IdentityService(session).reset_account(me.id)

    assert "کارگاه" in preview.books_to_delete
    assert await session.scalar(select(User.id).where(User.id == named_id)) is None


async def test_a_bank_account_a_shared_book_still_uses_stays_there_and_leaves_me(session):
    books, banks = BookService(session), BankService(session)
    me, other = await person(session, "عماد", "1"), await person(session, "سارا", "2")
    team = await books.create_book(me.id, "کارگاه", BookType.TEAM)
    await books.add_member(me.id, team.id, other.id, Role.ADMIN)
    bank = await banks.create(me.id, bank_name="ملت", holder_name="عماد", book_ids=[team.id])
    await sale(session, team, me, bank_account_id=bank.id)

    await IdentityService(session).reset_account(me.id)

    assert await banks.mine(me.id) == []
    # Not handed to the new owner either: an account's owner sees every book it serves.
    assert await banks.mine(other.id) == []
    kept = await banks.for_book(team.id, other.id)
    assert [(row.bank.id, row.balance) for row in kept] == [(bank.id, 250_000)]


async def test_income_links_from_a_shared_book_end(session):
    books, income = BookService(session), IncomeSyncService(session)
    owner, me = await person(session, "سارا", "1"), await person(session, "عماد", "2")
    team = await books.create_book(owner.id, "کارگاه", BookType.TEAM)
    await books.add_member(owner.id, team.id, me.id, Role.MEMBER)
    own = (await books.books_for_user(me.id))[0]
    await income.create_link(
        me.id, source_book_id=team.id, target_book_id=own.id, mode="payment", starts_on=DAY
    )

    await IdentityService(session).reset_account(me.id)

    assert await income.mine(me.id) == []
    await sale(session, team, owner)  # and the team's next entry has nothing dangling to follow


async def test_another_account_is_not_touched(session):
    books = BookService(session)
    me, stranger = await person(session, "عماد", "1"), await person(session, "غریبه", "2")
    theirs = await books.create_book(stranger.id, "فروشگاه", BookType.BUSINESS)
    await sale(session, theirs, stranger)
    before = {b.id for b in await books.books_for_user(stranger.id)}

    await IdentityService(session).reset_account(me.id)

    assert {b.id for b in await books.books_for_user(stranger.id)} == before
    assert await count(session, Transaction) == 1


async def test_the_shared_demo_is_not_reset(session):
    identity = IdentityService(session)
    demo = await identity.create_guest()
    demo.username = DEMO_USERNAME
    await session.flush()

    with pytest.raises(ValidationError):
        await identity.reset_account(demo.id)


# ------------------------------------------------------------------ over HTTP
async def new_book(api, headers, name, kind="business"):
    made = await api.post("/api/v1/books", headers=headers, json={"name": name, "type": kind})
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def test_the_api_wants_the_password_and_keeps_the_session(api):
    headers = bearer(await register(api))
    await new_book(api, headers, "مغازه")

    seen = (await api.get("/api/v1/auth/me/reset-preview", headers=headers)).json()
    assert seen == {
        "books_to_delete": [DEFAULT_BOOK_NAME, "مغازه"], "books_to_pass_on": [], "books_to_leave": [],
    }
    for body in ({}, {"password": "not-it-at-all"}):
        refused = await api.post("/api/v1/auth/me/reset", headers=headers, json=body)
        assert refused.status_code == 422
    assert len((await api.get("/api/v1/books", headers=headers)).json()) == 2

    done = await api.post("/api/v1/auth/me/reset", headers=headers, json={"password": "a-good-password"})

    assert done.status_code == 200, done.text
    # The same token still works: the way in is not what was reset.
    left = (await api.get("/api/v1/books", headers=headers)).json()
    assert [b["name"] for b in left] == [DEFAULT_BOOK_NAME]


async def test_a_programs_key_cannot_reset_the_account(api):
    headers = bearer(await register(api))
    key = (await api.post("/api/v1/auth/api-keys", headers=headers, json={"name": "nightly"})).json()["key"]

    for refused in (
        await api.get("/api/v1/auth/me/reset-preview", headers={"X-API-Key": key}),
        await api.post("/api/v1/auth/me/reset", headers={"X-API-Key": key},
                       json={"password": "a-good-password"}),
    ):
        assert refused.status_code == 403


async def test_the_log_forgets_what_went_and_the_team_keeps_its_own(api, session):
    mine = bearer(await register(api))
    boss = bearer(await register(api, email="sara@example.com"))
    me = (await api.get("/api/v1/auth/me", headers=mine)).json()["id"]
    team = await new_book(api, boss, "کارگاه", "team")
    joined = await api.post(f"/api/v1/books/{team}/members", headers=boss,
                            json={"identifier": "emad@example.com", "role": "member"})
    assert joined.status_code == 201, joined.text
    shop = await new_book(api, mine, "مغازه")
    for book in (shop, team):
        made = await api.post(f"/api/v1/books/{book}/transactions", headers=mine, json={
            "flow": "income", "category": "فروش", "amount": "1000", "occurred_on": DAY.isoformat()})
        assert made.status_code == 201, made.text

    await api.post("/api/v1/auth/me/reset", headers=mine, json={"password": "a-good-password"})

    async def sales(headers):
        page = await api.get("/api/v1/activity", headers=headers, params={"category": "transactions"})
        return page.json()["items"]

    assert await sales(mine) == []
    assert [row["user_id"] for row in await sales(boss)] == [me]
    # Only the team's line is still stored at all.
    stored = await session.scalar(
        select(func.count(ActivityEvent.id)).where(ActivityEvent.category == "transactions"))
    assert stored == 1


# ------------------------------------------------------------------ in the bot
async def test_the_bot_names_the_books_and_needs_the_word(session):
    books = BookService(session)
    me = await person(session, "عماد", "555001")
    await books.create_book(me.id, "مغازه", BookType.BUSINESS)
    convo = await conversation(session)

    panel = await convo.handle(press("acc:panel"))
    assert any(b.data == "acc:reset" for row in panel.buttons for b in row)
    shown = await convo.handle(press("acc:reset"))
    assert "مغازه" in shown.text and "برگشت ندارد" in shown.text

    await convo.handle(press("acc:resetok"))
    await convo.handle(says("بله"))
    assert len(await books.books_for_user(me.id)) == 2

    await convo.handle(press("acc:reset"))
    await convo.handle(press("acc:resetok"))
    done = await convo.handle(says("ریست"))

    assert "از صفر" in done.text
    assert [b.name for b in await books.books_for_user(me.id)] == [DEFAULT_BOOK_NAME]
