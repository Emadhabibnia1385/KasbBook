"""Account and identity-linking rules.

This is an application service: every interface — the web panel and all four
messenger adapters — goes through it. No adapter and no HTTP route decides who
an identity belongs to.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo
from typing import List, Optional, Sequence, Tuple

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...shared.errors import (
    AlreadyLinked,
    IdentityTakenError,
    InvalidLinkToken,
    NotFound,
    ValidationError,
)
from ...shared.security import (
    expires_in,
    hash_password,
    is_expired,
    new_link_code,
    new_token,
    token_digest,
    utcnow,
    valid_reset_code,
    verify_password,
)
from ...shared.parsing import to_ascii_digits
from ...shared.regions import region_for_zone
from .merge import MergePreview, merge_accounts
from .merge import preview as merge_preview
from .reset import ResetPreview, empty_account
from .reset import preview as reset_preview
from .models import (
    DEMO_USERNAME,
    MESSENGERS,
    AuditEvent,
    Identity,
    LinkDirection,
    LinkToken,
    Provider,
    User,
)

# Long enough to switch apps and paste, short enough that a leaked link is dead
# before anyone finds it.
LINK_TTL_MINUTES = 15

# Matches the API's own floor, so a password accepted in one client is accepted
# in the other.
MIN_PASSWORD_LENGTH = 8

# What a closed account is called once its records have to keep an author.
ANONYMISED_NAME = "حساب حذف‌شده"

# Every account starts with one book, so the first thing a person does is record, not set up.
DEFAULT_BOOK_NAME = "حساب‌داری شخصی"

LAST_SEEN_EVERY_SECONDS = 60

GUEST_NAME = "مهمان"
GUEST_LIFETIME_HOURS = 24
DEMO_REFUSAL = "این حساب دمو برای همه است و بسته نمی‌شود"
DEMO_RESET_REFUSAL = "این حساب دمو برای همه است و ریست نمی‌شود"
GUEST_REFUSAL = "حساب مهمان ذخیره نمی‌شود؛ برای نگه‌داشتن اطلاعات با تلگرام یا نام کاربری وارد شو"

USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9_.]{2,31}$")


# Notification preferences; the bot clamps to the same ceiling.
MAX_DIGEST_HOUR = 23
MAX_REMINDER_DAYS = 60


@dataclass(frozen=True)
class DeletionPreview:
    """What closing an account would cost, before it is agreed to."""

    books_to_delete: list
    books_to_hand_over: list
    other_books_left: int

    @property
    def blocked(self) -> bool:
        return bool(self.books_to_hand_over)


@dataclass(frozen=True)
class IssuedLink:
    """What the user is shown once, and never again."""

    token: str
    expires_at_iso: str
    direction: LinkDirection


class IdentityService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------- accounts
    async def create_user(
        self,
        display_name: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        with_book: bool = False,
    ) -> "User":

        user = User(
            display_name=display_name,
            email=email.lower().strip() if email else None,
            phone=phone.strip() if phone else None,
            password_hash=hash_password(password) if password else None,
        )
        self.session.add(user)
        await self.session.flush()
        await self._audit(user.id, "user.created", subject=email or phone or display_name)
        if with_book:
            await self.ensure_default_book(user.id)
        return user

    async def create_guest(self) -> "User":
        """A throwaway account for someone who only wants to look around.

        It has its own personal book so every screen has something to show, and
        it is removed when they sign out. Guests older than a day are swept here
        too, so a browser that was simply closed does not leave one behind.
        """
        await self.purge_guests()
        user = User(display_name=GUEST_NAME, is_guest=True)
        self.session.add(user)
        await self.session.flush()
        await self.ensure_default_book(user.id)
        return user

    async def purge_guests(self) -> None:
        cutoff = utcnow() - timedelta(hours=GUEST_LIFETIME_HOURS)
        old = (
            await self.session.execute(
                select(User.id).where(
                    User.is_guest.is_(True),
                    User.created_at < cutoff,
                    # The shared demo is not a visitor's own: it stays, and is renewed when it is stale.
                    func.coalesce(User.username, "") != DEMO_USERNAME,
                )
            )
        ).scalars().all()
        for user_id in old:
            await self.delete_account(user_id)

    async def ensure_default_book(
        self, user_id: uuid.UUID, *, units: Optional[Tuple[str, str]] = None
    ) -> None:
        """Give an account with no book its personal one; leave any other alone.

        `units` is the currency and the calendar to keep it in, for someone who has already chosen.
        """
        # Imported here: the book service reads the identity models, so a top-level import loops.
        from ..books.models import BookType
        from ..books.service import BookService

        books = BookService(self.session)
        if await books.books_for_user(user_id):
            return
        if units is None:
            # The money and the calendar of wherever this person's time zone says they are.
            region = region_for_zone((await self.get_user(user_id)).timezone)
            units = region.currency, region.calendar
        currency, calendar = units
        await books.create_book(
            user_id, DEFAULT_BOOK_NAME, BookType.PERSONAL, currency, calendar=calendar
        )

    async def adopt_region(self, user_id: uuid.UUID) -> None:
        """Re-suggest the default book's money and calendar after the person's zone changed.

        Only the untouched default book is ever changed: the one account made for
        them, still holding nothing. A book with any history keeps what it has,
        since its figures already mean something.
        """
        from ..books.models import BookType
        from ..books.service import BookService
        from ..exchange.service import ExchangeService

        books = BookService(self.session)
        mine = list(await books.books_for_user(user_id))
        if len(mine) != 1:
            return
        book = mine[0]
        if book.name != DEFAULT_BOOK_NAME or book.type is not BookType.PERSONAL:
            return
        region = region_for_zone((await self.get_user(user_id)).timezone)
        try:
            await ExchangeService(self.session).set_base(user_id, book.id, region.currency)
        except ValidationError:
            # It has history after all; leave the money as it is, and the calendar with it.
            return
        await books.set_calendar(user_id, book.id, region.calendar)

    async def create_account_from_messenger(
        self,
        provider: Provider,
        external_id: str,
        display_name: Optional[str] = None,
        external_username: Optional[str] = None,
    ) -> "User":
        """Make an account for someone who arrived from a messenger.

        The messenger is attached in the same unit of work, because an account
        with no identity is unreachable and an identity with no account cannot
        own anything. This exists so the conversation layer does not have to
        call `_attach` itself — it did, and reaching past a service is how the
        two clients drift apart.

        The account starts with no email, no phone and no password. That is
        survivable but not good: until one is set it cannot sign in to the API,
        a colleague cannot find it to add to a book, and losing the messenger
        loses the books. `set_contact` and `set_password` are how it stops
        being a dead end, and the bot asks for both.
        """
        if await self.find_identity(provider, external_id) is not None:
            raise AlreadyLinked("this messenger already belongs to an account")

        user = await self.create_user(display_name or "کاربر تازه", with_book=True)
        await self._attach(
            user_id=user.id,
            provider=provider,
            external_id=external_id,
            external_username=external_username,
            display_name=display_name,
        )
        return user

    async def set_contact(
        self,
        user_id: uuid.UUID,
        email: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> "User":
        """Give an account a way to be reached, and so a way to be recovered.

        One call sets one of them; passing neither is a mistake worth naming
        rather than a no-op that looks like it worked.
        """
        user = await self.get_user(user_id)

        if email is None and phone is None:
            raise ValidationError("ایمیل یا شمارهٔ تلفن لازم است")

        if email is not None:
            # The same validator the API's EmailStr uses, so an address the bot
            # accepts is one the web login accepts. A hand-rolled check drifted
            # from it immediately: it let "@example.com" through, and it would
            # have taken "emad@localhost" too.
            try:
                validated = validate_email(email.strip(), check_deliverability=False)
                # `normalized` lowercases the domain but keeps the local part's
                # case, because RFC-wise it is significant. Here it must not be:
                # `authenticate` and `find_by_identifier` both lowercase what
                # they are given, so storing "Emad@example.com" would make the
                # account impossible to sign in to or be found by.
                email = validated.normalized.lower()
            except EmailNotValidError:
                raise ValidationError("این ایمیل درست به نظر نمی‌رسد") from None

            taken = await self.find_by_identifier(email)
            if taken is not None and taken.id != user_id:
                # Deliberately vague: confirming which addresses are registered
                # would make this an account-finder.
                raise ValidationError("این ایمیل قابل استفاده نیست")
            user.email = email

        if phone is not None:
            phone = to_ascii_digits(phone).strip()
            if not phone.isdigit() or not (10 <= len(phone) <= 15):
                raise ValidationError("شمارهٔ تلفن درست نیست")
            taken = await self.find_by_identifier(phone)
            if taken is not None and taken.id != user_id:
                raise ValidationError("این شماره قابل استفاده نیست")
            user.phone = phone

        await self.session.flush()
        await self._audit(user_id, "user.contact_changed")
        return user

    @staticmethod
    def check_username(username: str) -> str:
        """The username as it is stored, or the reason it cannot be one."""
        value = to_ascii_digits((username or "").strip()).lower()
        if not USERNAME_PATTERN.match(value):
            raise ValidationError(
                "نام کاربری باید 3 تا 32 نویسه باشد: حرف انگلیسی، عدد، نقطه یا زیرخط، و با حرف شروع شود"
            )
        return value

    async def username_taken(self, username: str, except_user: Optional[uuid.UUID] = None) -> bool:
        stmt = select(User.id).where(User.username == username)
        if except_user is not None:
            stmt = stmt.where(User.id != except_user)
        return (await self.session.execute(stmt)).first() is not None

    async def set_username(self, user_id: uuid.UUID, username: str) -> "User":
        """The name the web login takes next to the password."""
        user = await self.get_user(user_id)
        if user.is_guest:
            raise ValidationError(GUEST_REFUSAL)
        value = self.check_username(username)
        if await self.username_taken(value, except_user=user_id):
            raise ValidationError("این نام کاربری قابل استفاده نیست")
        user.username = value
        await self.session.flush()
        await self._audit(user_id, "user.username_changed")
        return user

    async def set_password(
        self,
        user_id: uuid.UUID,
        new_password: str,
        current_password: Optional[str] = None,
        reset_code: Optional[str] = None,
        secret: Optional[str] = None,
    ) -> "User":
        """Set or change the password the API signs in with.

        When one is already set, the current one is required. Whoever holds the
        linked messenger can already read and change the books, so this buys
        less than it looks — but it does stop a stolen phone from quietly
        taking the web side too, and it costs one screen.

        Someone who has forgotten it proves they hold a linked messenger
        instead: a code sent there (`password_reset_code`) stands in for the
        current password.
        """
        user = await self.get_user(user_id)
        if user.is_guest:
            raise ValidationError(GUEST_REFUSAL)

        if len(new_password or "") < MIN_PASSWORD_LENGTH:
            raise ValidationError(
                f"رمز باید دست‌کم {MIN_PASSWORD_LENGTH} نویسه باشد"
            )

        if user.password_hash:
            if reset_code:
                if not secret or not valid_reset_code(secret, user.id, user.password_hash, reset_code):
                    raise ValidationError("کد تأیید درست نیست یا مهلتش تمام شده")
            elif not current_password or not verify_password(
                current_password, user.password_hash
            ):
                raise ValidationError("رمز فعلی درست نیست")

        user.password_hash = hash_password(new_password)
        await self.session.flush()
        await self._audit(user_id, "user.password_changed")
        return user

    async def update_profile(
        self,
        user_id: uuid.UUID,
        display_name: Optional[str] = None,
        timezone: Optional[str] = None,
        locale: Optional[str] = None,
        digest_enabled: Optional[bool] = None,
        digest_hour: Optional[int] = None,
        reminder_days: Optional[int] = None,
    ) -> "User":
        user = await self.get_user(user_id)

        if display_name is not None:
            display_name = display_name.strip()
            if not display_name:
                raise ValidationError("نام نمی‌تواند خالی باشد")
            user.display_name = display_name[:120]

        if timezone is not None:
            try:
                ZoneInfo(timezone)
            except Exception:
                # A bad zone would make the digest arrive at the wrong hour and
                # nobody would connect the two.
                raise ValidationError("این منطقهٔ زمانی شناخته نشد") from None
            changed = timezone != user.timezone
            user.timezone = timezone
            if changed:
                await self.session.flush()
                await self.adopt_region(user_id)

        if locale is not None:
            user.locale = locale.strip()[:8] or "fa"

        if digest_enabled is not None:
            user.digest_enabled = digest_enabled

        # The hour is a wall-clock hour in the user's own zone. 24 would be
        # accepted by an integer column and never fire: the loop compares it
        # against a local hour that tops out at 23.
        if digest_hour is not None:
            if not 0 <= digest_hour <= MAX_DIGEST_HOUR:
                raise ValidationError("ساعت باید بین 0 تا 23 باشد")
            user.digest_hour = digest_hour

        if reminder_days is not None:
            if not 0 <= reminder_days <= MAX_REMINDER_DAYS:
                raise ValidationError("تعداد روز باید بین 0 تا 60 باشد")
            user.reminder_days = reminder_days

        await self.session.flush()
        return user

    async def authenticate(self, identifier: str, password: str) -> Optional["User"]:

        needle = identifier.lower().strip()
        stmt = select(User).where(
            (User.email == needle) | (User.phone == identifier.strip()) | (User.username == needle)
        )
        user = (await self.session.execute(stmt)).scalar_one_or_none()

        if user is None or not user.password_hash or not user.is_active:
            # Same answer for "no such user" and "wrong password", so the
            # endpoint cannot be used to enumerate accounts.
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    async def find_by_identifier(self, identifier: str) -> Optional["User"]:
        """Look someone up the way a person would name them.

        Any of: email, phone, the web login name, a messenger's numeric id or its @username. Used to
        add a colleague to a book or to link a person who was added by name. It returns the account
        without any credential check, so nothing that reaches this may expose more than a display
        name — knowing an address should not reveal what else it does.

        A name that matches two different accounts is refused rather than guessed.
        """
        needle = to_ascii_digits((identifier or "").strip())
        if not needle:
            return None
        bare = needle.lstrip("@").lower()

        found: dict = {}
        stmt = select(User).where(
            User.is_placeholder.is_(False),
            User.is_active.is_(True),
            (User.email == needle.lower()) | (User.phone == needle) | (User.username == bare),
        )
        for user in (await self.session.execute(stmt)).scalars():
            found[user.id] = user

        by_handle = select(Identity).where(
            Identity.provider.in_(MESSENGERS),
            (Identity.external_id == bare) | (func.lower(Identity.external_username) == bare),
        )
        for identity in (await self.session.execute(by_handle)).scalars():
            owner = identity.user
            if owner is not None and owner.is_active and not owner.is_placeholder:
                found[owner.id] = owner

        if len(found) > 1:
            raise ValidationError("این شناسه به بیش از یک حساب می‌خورد؛ شناسهٔ عددی پیام‌رسان را بده.")
        return next(iter(found.values()), None)

    async def get_user(self, user_id: uuid.UUID) -> "User":

        user = await self.session.get(User, user_id)
        if user is None:
            raise NotFound(f"user {user_id}")
        return user

    # -------------------------------------------------------------- closing
    async def deletion_preview(self, user_id: uuid.UUID) -> "DeletionPreview":
        """What closing this account would destroy, and what would stop it.

        Shown before the confirmation, because "are you sure" is a useless
        question when the person cannot see what they are agreeing to.
        """
        from ..books.models import Book, Membership
        from ..books.service import BookService

        books = BookService(self.session)
        owned = (
            await self.session.execute(select(Book).where(Book.owner_user_id == user_id))
        ).scalars().all()

        solo, shared = [], []
        for book in owned:
            others = [m for m in await books.members(book.id) if m.user_id != user_id]
            (shared if others else solo).append(book)

        member_of = (
            await self.session.execute(
                select(func.count(Membership.id)).where(
                    Membership.user_id == user_id,
                    Membership.is_active.is_(True),
                    Membership.book_id.notin_([b.id for b in owned]) if owned else True,
                )
            )
        ).scalar() or 0

        return DeletionPreview(
            books_to_delete=[b.name for b in solo],
            books_to_hand_over=[b.name for b in shared],
            other_books_left=int(member_of),
        )

    async def delete_account(self, user_id: uuid.UUID, *, renewing_demo: bool = False) -> bool:
        """Close an account (see `_delete_account`); a guest's demo colleagues go with it.

        The shared demo belongs to everyone who tries it, so no one can close it; only the demo's own
        renewal (`renewing_demo`) may.
        """
        user = await self.get_user(user_id)
        if user.is_demo and not renewing_demo:
            raise ValidationError(DEMO_REFUSAL)
        colleagues = await self._release_demo_members(user_id) if user.is_guest else []
        gone = await self._delete_account(user_id)
        for member_id in colleagues:
            await self._delete_account(member_id)
        return gone

    async def _release_demo_members(self, owner_id: uuid.UUID) -> List[uuid.UUID]:
        """The made-up colleagues of a guest's demo books: take them off so the books can go.

        A guest cannot add members (see `BookService._refuse_guest`), so anyone else on a guest's book is a
        demo colleague with no way to sign in. They are returned so they can be removed once the books
        are gone.
        """
        from ..books.models import Book, Membership

        books = (
            await self.session.execute(select(Book.id).where(Book.owner_user_id == owner_id))
        ).scalars().all()
        if not books:
            return []
        others = (
            await self.session.execute(
                select(Membership.user_id).where(
                    Membership.book_id.in_(books), Membership.user_id != owner_id
                ).distinct()
            )
        ).scalars().all()
        await self.session.execute(
            delete(Membership).where(Membership.book_id.in_(books), Membership.user_id != owner_id)
        )
        await self.session.flush()
        return list(others)

    async def _delete_account(self, user_id: uuid.UUID) -> bool:
        """Close an account. Returns True if the row went, False if it stayed.

        Books nobody else is on are destroyed with everything in them. Books
        shared with other people are not this person's to destroy, so the whole
        operation refuses until they are handed over — `deletion_preview` names
        them.

        What happens to the row itself depends on whether anything still points
        at it. `transactions.actor_user_id`, `adjustments.recorded_by` and
        `recurring_rules.created_by_user_id` are RESTRICT, which is the ledger
        saying a financial record must not lose its author. If records in other
        people's books name this person, the row survives with every personal
        detail stripped: no name, no email, no phone, no password, no way in.
        The books keep an author reference that no longer identifies anyone.

        If nothing points at it, there is nothing to preserve and the row goes.
        """
        from ..books.models import Book, Membership
        from ..books.service import BookService
        from ..ledger.models import Transaction
        from ..payroll.models import Adjustment
        from ..recurring.models import RecurringRule

        user = await self.get_user(user_id)
        preview = await self.deletion_preview(user_id)

        if preview.books_to_hand_over:
            raise ValidationError(
                "اول این دفترها را به کسی واگذار کن: "
                + "، ".join(preview.books_to_hand_over)
            )

        books = BookService(self.session)
        for book in (
            await self.session.execute(
                select(Book).where(Book.owner_user_id == user_id)
            )
        ).scalars().all():
            await books.delete_book(user_id, book.id)

        # Accounts nobody uses any more go with their owner. One still linked to a book that someone
        # else keeps stays, and counts below as something this person authored.
        from ..banks.models import BankAccount, BankAccountLink

        await self.session.execute(delete(BankAccount).where(
            BankAccount.owner_user_id == user_id,
            BankAccount.id.notin_(select(BankAccountLink.bank_account_id)),
        ))
        await self.session.flush()

        # Access to everyone else's books ends here, whether or not the row does.
        await self.session.execute(
            delete(Membership).where(Membership.user_id == user_id)
        )
        await self.session.execute(delete(Identity).where(Identity.user_id == user_id))
        await self.session.execute(delete(LinkToken).where(LinkToken.user_id == user_id))
        await self.session.flush()

        authored = 0
        for model, column in (
            (Transaction, Transaction.actor_user_id),
            (Adjustment, Adjustment.recorded_by),
            (RecurringRule, RecurringRule.created_by_user_id),
            (BankAccount, BankAccount.owner_user_id),
        ):
            authored += (
                await self.session.execute(
                    select(func.count(model.id)).where(column == user_id)
                )
            ).scalar() or 0

        self.session.add(
            AuditEvent(
                user_id=None,
                action="user.deleted",
                detail="anonymised" if authored else "removed",
            )
        )

        if authored:
            user.display_name = ANONYMISED_NAME
            user.email = None
            user.phone = None
            user.password_hash = None
            user.is_active = False
            # Any token still in flight stops working immediately.
            user.token_generation += 1
            await self.session.flush()
            return False

        await self.session.delete(user)
        await self.session.flush()
        return True

    # ------------------------------------------------------------ resetting
    async def reset_preview(self, user_id: uuid.UUID) -> ResetPreview:
        """What `reset_account` would destroy, pass on and leave, by name."""
        return await reset_preview(self.session, user_id)

    async def reset_account(self, user_id: uuid.UUID) -> "User":
        """Empty the account and start it again with one personal book; the way in stays (see `reset`)."""
        # Held for the whole of it, so a second press waits and then finds only the fresh book.
        # `key_share` lets a transaction being recorded right now finish: it only refers to this row.
        user = await self.session.scalar(
            select(User).where(User.id == user_id).with_for_update(key_share=True)
        )
        if user is None:
            raise NotFound(f"user {user_id}")
        if user.is_demo:
            raise ValidationError(DEMO_RESET_REFUSAL)
        colleagues = await self._release_demo_members(user_id) if user.is_guest else []
        units = await empty_account(self.session, user, ANONYMISED_NAME)
        for member_id in colleagues:
            await self._delete_account(member_id)
        await self.ensure_default_book(user_id, units=units)
        return user

    # ----------------------------------------------------------- identities
    async def find_identity(self, provider: Provider, external_id: str) -> Optional[Identity]:
        stmt = select(Identity).where(
            Identity.provider == provider, Identity.external_id == str(external_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def observe_username(self, provider, external_id, username):
        """A provider update identifies the numeric sender; usernames can change."""
        identity = await self.find_identity(provider, external_id)
        if identity is not None:
            identity.external_username = username
            # Every update from the messenger passes here, so this is also when it was last heard from.
            # Written at most once a minute: a burst of taps should not queue up on one row.
            now = utcnow()
            seen = identity.last_seen_at
            if seen is not None and seen.tzinfo is None:
                # Some databases hand back a time without its zone; ours are always UTC.
                seen = seen.replace(tzinfo=now.tzinfo)
            if seen is None or (now - seen).total_seconds() >= LAST_SEEN_EVERY_SECONDS:
                identity.last_seen_at = now
            await self.session.flush()

    async def owned_identity(self, user_id, identity_id):
        identity = await self.session.get(Identity, identity_id)
        if identity is None or identity.user_id != user_id:
            raise NotFound("هویت پیدا نشد.")
        return identity

    async def user_for_identity(self, provider: Provider, external_id: str) -> Optional["User"]:
        identity = await self.find_identity(provider, external_id)
        return identity.user if identity else None

    async def list_identities(self, user_id: uuid.UUID) -> Sequence[Identity]:
        stmt = select(Identity).where(Identity.user_id == user_id).order_by(Identity.linked_at)
        return (await self.session.execute(stmt)).scalars().all()

    async def unlink(self, user_id: uuid.UUID, identity_id: uuid.UUID) -> None:
        identity = await self.session.get(Identity, identity_id)
        if identity is None or identity.user_id != user_id:
            # Refusing to say which of the two it was keeps this from being an
            # oracle for identity ids belonging to other accounts.
            raise NotFound("identity")

        await self.session.delete(identity)
        await self._audit(
            user_id,
            "identity.unlinked",
            subject=f"{identity.provider.value}:{identity.external_id}",
        )

    # ---------------------------------------------------------- link tokens
    async def start_link_from_web(self, user_id: uuid.UUID, provider: Provider) -> IssuedLink:
        """The account is known; we are waiting for the messenger to prove itself."""
        if provider not in (Provider.TELEGRAM, Provider.BALE, Provider.RUBIKA, Provider.EITAA):
            raise ValueError(f"{provider} is not a messenger")

        token = new_token()
        record = LinkToken(
            token_digest=token_digest(token),
            direction=LinkDirection.FROM_WEB,
            user_id=user_id,
            provider=provider,
            expires_at=expires_in(LINK_TTL_MINUTES),
        )
        self.session.add(record)
        await self.session.flush()
        await self._audit(user_id, "link.started", subject=provider.value)

        return IssuedLink(token, record.expires_at.isoformat(), LinkDirection.FROM_WEB)

    async def start_link_from_messenger(
        self,
        provider: Provider,
        external_id: str,
        external_username: Optional[str] = None,
    ) -> IssuedLink:
        """The messenger is known; we are waiting for someone to log in and claim it."""
        existing = await self.find_identity(provider, external_id)
        if existing is not None:
            raise AlreadyLinked(
                f"{provider.value}:{external_id} is already attached to an account"
            )

        code = new_link_code()
        record = LinkToken(
            token_digest=token_digest(code),
            direction=LinkDirection.FROM_MESSENGER,
            provider=provider,
            external_id=str(external_id),
            external_username=external_username,
            expires_at=expires_in(LINK_TTL_MINUTES),
        )
        self.session.add(record)
        await self.session.flush()

        return IssuedLink(code, record.expires_at.isoformat(), LinkDirection.FROM_MESSENGER)

    async def _claim(self, token: str) -> LinkToken:
        stmt = select(LinkToken).where(LinkToken.token_digest == token_digest(token))
        record = (await self.session.execute(stmt)).scalar_one_or_none()

        if record is None:
            raise InvalidLinkToken("unknown code")
        if not record.is_open:
            raise InvalidLinkToken("this code has already been used")
        if is_expired(record.expires_at):
            raise InvalidLinkToken("this code has expired")
        return record

    async def complete_link_from_messenger(
        self,
        token: str,
        provider: Provider,
        external_id: str,
        external_username: Optional[str] = None,
        display_name: Optional[str] = None,
    ) -> Identity:
        """A messenger redeems a code that the web panel issued."""
        record = await self._claim(token)

        if record.direction is not LinkDirection.FROM_WEB:
            raise InvalidLinkToken("this code is not for a messenger")
        if record.provider is not provider:
            # A Telegram deep link must not be redeemable from Bale.
            raise InvalidLinkToken("this code was issued for a different messenger")

        identity = await self._attach(
            user_id=record.user_id,
            provider=provider,
            external_id=external_id,
            external_username=external_username,
            display_name=display_name,
        )
        record.consumed_at = utcnow()
        await self.session.flush()
        return identity

    async def complete_link_from_web(self, token: str, user_id: uuid.UUID) -> Identity:
        """A logged-in account redeems a code that a messenger issued."""
        record = await self._claim(token)

        if record.direction is not LinkDirection.FROM_MESSENGER:
            raise InvalidLinkToken("this code is not for the web panel")

        identity = await self._attach(
            user_id=user_id,
            provider=record.provider,
            external_id=record.external_id,
            external_username=record.external_username,
        )
        record.consumed_at = utcnow()
        await self.session.flush()
        return identity

    async def preview_merge(
        self, token: str, provider: Provider, external_id: str
    ) -> "MergePreview":
        """What linking this messenger to a web account would fold together, before anyone agrees.

        The messenger already belongs to an account; the token names the web account that asked to link
        it. Both are checked here so the screen that asks is never offered for something that would fail.
        """
        record, absorb_id = await self._merge_parties(token, provider, external_id)
        return await merge_preview(self.session, record.user_id, absorb_id)

    async def complete_merge_from_messenger(
        self, token: str, provider: Provider, external_id: str
    ) -> uuid.UUID:
        """The messenger's account is folded into the web account that asked, after the person agreed.

        The web account survives: it holds the username and password the person just chose.
        """
        record, absorb_id = await self._merge_parties(token, provider, external_id)
        # Read before the merge, which expires everything the session holds.
        record_id, keep_id = record.id, record.user_id
        await merge_accounts(self.session, keep_id, absorb_id)
        record = await self.session.get(LinkToken, record_id)
        record.consumed_at = utcnow()
        await self.session.flush()
        return keep_id

    async def _merge_parties(
        self, token: str, provider: Provider, external_id: str
    ) -> "tuple[LinkToken, uuid.UUID]":
        record = await self._claim(token)
        if record.direction is not LinkDirection.FROM_WEB:
            raise InvalidLinkToken("this code is not for a messenger")
        if record.provider is not provider:
            raise InvalidLinkToken("this code was issued for a different messenger")
        existing = await self.find_identity(provider, external_id)
        if existing is None:
            raise InvalidLinkToken("this messenger has no account to merge")
        if existing.user_id == record.user_id:
            raise AlreadyLinked("this messenger is already attached to your account")
        return record, existing.user_id

    async def revoke_link(self, token_id: uuid.UUID, user_id: Optional[uuid.UUID] = None) -> None:
        record = await self.session.get(LinkToken, token_id)
        if record is None or (user_id is not None and record.user_id != user_id):
            raise NotFound("link token")
        record.revoked_at = utcnow()
        await self.session.flush()

    # ------------------------------------------------------------- internals
    async def _attach(
        self,
        user_id: uuid.UUID,
        provider: Provider,
        external_id: str,
        external_username: Optional[str] = None,
        display_name: Optional[str] = None,
    ) -> Identity:
        existing = await self.find_identity(provider, external_id)
        if existing is not None:
            if existing.user_id == user_id:
                raise AlreadyLinked("this messenger is already attached to your account")
            # The whole point of the unique constraint: an identity never moves
            # between accounts without being unlinked from the first one.
            raise IdentityTakenError(
                "this messenger account is already attached to a different KasbBook account"
            )

        identity = Identity(
            user_id=user_id,
            provider=provider,
            external_id=str(external_id),
            external_username=external_username,
            display_name=display_name,
            linked_at=utcnow(),
            # Linking is itself the first word from this messenger.
            last_seen_at=utcnow(),
        )
        self.session.add(identity)
        await self.session.flush()
        await self._audit(
            user_id, "identity.linked", subject=f"{provider.value}:{external_id}"
        )
        return identity

    async def _audit(
        self,
        user_id: Optional[uuid.UUID],
        action: str,
        subject: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        self.session.add(
            AuditEvent(user_id=user_id, action=action, subject=subject, detail=detail)
        )
