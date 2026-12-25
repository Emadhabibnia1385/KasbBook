"""Request and response shapes.

Money crosses this boundary as a string, never a number. JSON has one numeric
type and it is a float; 12_500_000.15 does not survive the trip intact, and a
bookkeeping API that loses rials is not a bookkeeping API.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_serializer


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MoneyModel(Model):
    """Base for anything carrying a Decimal, so the rule is applied once."""

    @field_serializer("*", when_used="json")
    def _decimals_as_strings(self, value):
        return str(value) if isinstance(value, Decimal) else value


# ----------------------------------------------------------------- auth
class RegisterRequest(Model):
    # Optional when a username is given: the web sign-up asks for a username and the password twice,
    # nothing else, and the name shown is the username until the person changes it.
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    username: Optional[str] = Field(default=None, max_length=64)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=32)
    password: str = Field(min_length=8, max_length=200)
    # The same password again. Checked when present, so a client that asks twice is held to it.
    password_confirm: Optional[str] = Field(default=None, max_length=200)


class LoginRequest(Model):
    identifier: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(Model):
    refresh_token: str = Field(min_length=1)


class TokenResponse(Model):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int


class UserResponse(Model):
    id: uuid.UUID
    display_name: str
    username: Optional[str] = None
    is_guest: bool = False
    # The shared demo account: it is kept when anyone signs out of it.
    is_demo: bool = False
    # What a new book would start with, from where this account's time zone says it is.
    suggested_currency: str = "IRT"
    suggested_calendar: str = "jalali"
    # Whether a secret is set for the web login; the hash itself never leaves the server.
    web_login_ready: bool = False
    email: Optional[str] = None
    phone: Optional[str] = None
    locale: str
    timezone: str
    digest_enabled: bool
    digest_hour: int
    reminder_days: int


class ProfileRequest(Model):
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    timezone: Optional[str] = Field(default=None, max_length=64)
    locale: Optional[str] = Field(default=None, max_length=8)
    # Ranges are the service's to enforce, so the bot and the API cannot differ.
    digest_enabled: Optional[bool] = None
    digest_hour: Optional[int] = None
    reminder_days: Optional[int] = None


class UsernameRequest(Model):
    username: str = Field(min_length=1, max_length=32)


class ContactRequest(Model):
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=32)


class PasswordRequest(Model):
    # Required once one is set; the service decides, not the schema, so the bot
    # and the API cannot disagree about when it is needed.
    current_password: Optional[str] = Field(default=None, max_length=200)
    # Instead of the current password: the code a linked messenger was sent when it was forgotten.
    reset_code: Optional[str] = Field(default=None, max_length=32)
    new_password: str = Field(min_length=8, max_length=200)


class ResetCodeResponse(Model):
    # Which messenger the code went to, so the screen can say where to look.
    sent_to: str


class CloseAccountRequest(Model):
    # Proof it is really them, when there is a password to prove it with. An
    # account that has none is proven by the bearer token alone.
    password: Optional[str] = Field(default=None, max_length=200)


class DeletionPreviewResponse(Model):
    books_to_delete: List[str]
    books_to_hand_over: List[str]
    other_books_left: int
    blocked: bool


class ResetAccountRequest(Model):
    # As for closing: proof it is really them, when there is a password to prove it with.
    password: Optional[str] = Field(default=None, max_length=200)


class PassedOnBook(Model):
    name: str
    # The member who becomes its owner.
    to: str


class ResetPreviewResponse(Model):
    books_to_delete: List[str]
    books_to_pass_on: List[PassedOnBook]
    books_to_leave: List[str]


class SessionResponse(Model):
    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    user_agent: Optional[str] = None
    ip_address: Optional[str] = None


class ApiKeyRequest(Model):
    name: str = Field(min_length=1, max_length=80)
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=3650)


class ApiKeyResponse(Model):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None


class ApiKeyCreated(ApiKeyResponse):
    """The only response that ever contains the key itself."""

    key: str


# ----------------------------------------------------------- identities
class IdentityResponse(Model):
    id: uuid.UUID
    provider: str
    external_id: str
    external_username: Optional[str] = None
    display_name: Optional[str] = None
    linked_at: datetime
    last_seen_at: Optional[datetime] = None


class StartLinkRequest(Model):
    provider: str


class StartLinkResponse(Model):
    token: str
    expires_at: str
    deep_link: Optional[str] = None


class ClaimLinkRequest(Model):
    code: str = Field(min_length=1, max_length=64)


class AccountLoginRequest(Model):
    identity_id: uuid.UUID
    identifier: str = Field(min_length=1, max_length=320)


class AccountLoginResponse(Model):
    challenge_id: uuid.UUID
    expires_in: int = 300


class AccountLoginComplete(Model):
    identity_id: uuid.UUID
    challenge_id: uuid.UUID
    code: str = Field(min_length=1, max_length=64)


class AccountLoginResult(Model):
    success: bool


# ---------------------------------------------------------------- books
class BookRequest(Model):
    name: str = Field(min_length=1, max_length=120)
    type: str
    # None means the service's own default, so a book made here and a book made
    # in the bot agree. Hardcoding "IRR" gave the API rial books while the bot
    # made toman ones, and nothing ever compared the two.
    currency: Optional[str] = None
    cost_policy: Optional[str] = None
    # "jalali" or "gregorian": where this book's months, years and weeks begin. None keeps the Jalali default.
    calendar: Optional[str] = None


class CostPolicyRequest(Model):
    cost_policy: str


class BookUpdate(Model):
    """What may change on a book; whatever is left out stays."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    type: Optional[str] = None


class CalendarRequest(Model):
    calendar: str


class BookResponse(Model):
    id: uuid.UUID
    name: str
    type: str
    currency: str
    cost_policy: str
    calendar: str = "jalali"
    created_at: datetime


class MemberResponse(Model):
    user_id: uuid.UUID
    display_name: str
    role: str
    # False for a colleague added by name only: paid and counted, but nobody can sign in as them yet.
    has_account: bool = True


class InviteRequest(Model):
    identifier: str = Field(min_length=1, max_length=320)
    role: str


class PersonRequest(Model):
    name: str = Field(min_length=1, max_length=120)
    role: str = "viewer"


class LinkPersonRequest(Model):
    identifier: str = Field(min_length=1, max_length=320)
    role: str = "member"


class MemberUpdateRequest(Model):
    """Either field may be given; a name only changes for someone added by name."""

    role: Optional[str] = None
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=120)


class CategoryRequest(Model):
    name: str = Field(min_length=1, max_length=80)
    flow: str


class CategoryUpdate(Model):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    flow: Optional[str] = None


class CategoryResponse(Model):
    id: uuid.UUID
    book_id: uuid.UUID
    name: str
    flow: Optional[str]


class TeamInviteRequest(Model):
    provider: str
    identifier: str = Field(min_length=1, max_length=120)
    role: str = "member"


class InvitationResponse(Model):
    id: uuid.UUID
    book_id: uuid.UUID
    status: str
    expires_at: datetime


class InvitationReply(Model):
    accept: bool


# --------------------------------------------------------- transactions
class CurrencyOptionResponse(Model):
    code: str
    name: str
    enabled: bool
    is_base: bool
    # From the catalog. Optional so a client written before them still parses.
    kind: str = "fiat"
    symbol: str = ""
    region: str = ""


class CatalogCurrencyResponse(Model):
    code: str
    name: str
    symbol: str
    kind: str
    region: str
    popular: bool


class BaseCurrencyRequest(Model):
    code: str = Field(min_length=2, max_length=8)


class CurrencyToggleRequest(Model):
    enabled: bool


class CurrencyBalanceResponse(MoneyModel):
    code: str
    name: str
    amount: Decimal
    is_base: bool


class ConversionRequest(MoneyModel):
    from_currency: str
    from_amount: Decimal = Field(gt=0)
    to_currency: str
    to_amount: Decimal = Field(gt=0)
    # Only needed when neither side is the book's own currency; the service
    # says so rather than guessing a rate.
    base_value: Optional[Decimal] = Field(default=None, gt=0)
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=500)
    # The account the book's own currency left or arrived in, when it is one side: left out is the
    # book's default, null is none. Between two other currencies there is no account.
    bank_account_id: Optional[uuid.UUID] = None


class ConversionUpdate(MoneyModel):
    """Every part of a conversion may be corrected; whatever is left out stays."""

    from_currency: Optional[str] = None
    from_amount: Optional[Decimal] = Field(default=None, gt=0)
    to_currency: Optional[str] = None
    to_amount: Optional[Decimal] = Field(default=None, gt=0)
    base_value: Optional[Decimal] = Field(default=None, gt=0)
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=500)
    # Another of the book's accounts, or null for none; left out, it stays while it still applies.
    bank_account_id: Optional[uuid.UUID] = None


class ConversionResponse(MoneyModel):
    id: uuid.UUID
    occurred_on: date
    from_currency: str
    from_amount: Decimal
    to_currency: str
    to_amount: Decimal
    base_value: Decimal
    base_currency: str
    note: Optional[str] = None
    attachment_count: int = 0
    bank_account_id: Optional[uuid.UUID] = None


class ConversionPage(MoneyModel):
    items: List[ConversionResponse]
    total: int
    page: int
    per_page: int


class TransactionRequest(MoneyModel):
    flow: str
    category: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0)
    # None means "whatever this book counts in". The old default of "IRR" was
    # not the base currency of a book the bot had created, so every plain
    # transaction posted over HTTP to one was refused.
    currency: Optional[str] = None
    # Without this the API could name a foreign currency but never price it,
    # so every non-base amount was refused for want of a rate the caller had
    # no way to send.
    conversion_rate: Optional[Decimal] = Field(default=None, gt=0)
    description: Optional[str] = Field(default=None, max_length=500)
    occurred_on: Optional[date] = None
    scope: Optional[str] = None
    # The bank account the money moved through, one of this book's own. Left out, it is the book's
    # default account; an explicit null means no account at all.
    bank_account_id: Optional[uuid.UUID] = None


class TransactionUpdate(MoneyModel):
    category: Optional[str] = Field(default=None, min_length=1, max_length=80)
    amount: Optional[Decimal] = Field(default=None, gt=0)
    description: Optional[str] = Field(default=None, max_length=500)
    # A date typed wrongly decides which period pays whom, and was permanent.
    occurred_on: Optional[date] = None
    # Income or expense, and the money it was paid in; changing these rebuilds the entry.
    flow: Optional[str] = None
    currency: Optional[str] = Field(default=None, min_length=2, max_length=8)
    conversion_rate: Optional[Decimal] = Field(default=None, gt=0)
    # Moves it to another book of the same base currency: «recorded in the wrong one».
    book_id: Optional[uuid.UUID] = None
    # Another of this book's accounts, or null for none. Left out, it stays as it was.
    bank_account_id: Optional[uuid.UUID] = None


class TransactionActivityResponse(Model):
    kind: str
    user_id: Optional[uuid.UUID]
    display_name: str
    at: datetime


class TransactionResponse(MoneyModel):
    id: uuid.UUID
    flow: str
    scope: str
    category: str
    original_amount: Decimal
    original_currency: str
    # What one unit of the original currency was worth in the book's own when this was recorded.
    conversion_rate: Decimal
    converted_amount: Decimal
    description: Optional[str] = None
    occurred_on: date
    created_at: datetime
    activity: TransactionActivityResponse
    # Enough to know a receipt exists and what it is. The file itself stays on
    # the messenger that received it — the id is opaque and provider-scoped, so
    # it would mean nothing to an HTTP client and is deliberately not returned.
    has_receipt: bool = False
    # Files attached from the web panel; the list of them is its own call.
    attachment_count: int = 0
    receipt_kind: Optional[str] = None
    receipt_file_name: Optional[str] = None
    bank_account_id: Optional[uuid.UUID] = None
    # What the account is called: its own name, or the bank and the holder.
    bank_account_title: Optional[str] = None


class AttachmentResponse(Model):
    id: uuid.UUID
    file_name: str
    content_type: str
    size: int
    created_at: datetime


class TransactionPage(MoneyModel):
    items: List[TransactionResponse]
    total: int
    page: int
    per_page: int
    # Over every match, not just this page: «how much did I spend on rent» is the question.
    total_income: Decimal = Decimal("0")
    total_expense: Decimal = Decimal("0")


class BookedTransactionResponse(TransactionResponse):
    """A transaction in the list that spans every book: it says which book it belongs to."""

    book_id: uuid.UUID
    book_name: str
    book_currency: str


class CurrencyTotal(MoneyModel):
    currency: str
    income: Decimal
    expense: Decimal


class AllTransactionPage(MoneyModel):
    items: List[BookedTransactionResponse]
    total: int
    page: int
    per_page: int
    # How many pages there are. Not total / per_page: with `whole_days` a page holds whole days, so
    # only the server knows where each one ends.
    page_count: int
    # One line per base currency among the books listed, because adding toman to dollars means nothing.
    totals: List[CurrencyTotal]


class TransactionSearchPage(MoneyModel):
    items: List[TransactionResponse]
    total: int
    # Over every match, not just this page: "what did rent cost this year".
    total_amount: Decimal
    page: int
    per_page: int


# ------------------------------------------------------------ recurring
class RecurringRequest(MoneyModel):
    flow: str
    category: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0)
    period: str
    starts_on: date
    description: Optional[str] = Field(default=None, max_length=500)
    # "ask" (the default) waits for a confirmation on every date; "auto" records on its own.
    mode: str = "ask"
    # True when the person has just recorded the first date by hand, so the schedule begins after it.
    first_booked: bool = False
    # The account each date is recorded through: left out is the book's default at this moment, null is
    # none. Kept on the rule, so a later change of default does not move it.
    bank_account_id: Optional[uuid.UUID] = None


class RecurringUpdate(MoneyModel):
    mode: Optional[str] = None
    amount: Optional[Decimal] = Field(default=None, gt=0)
    description: Optional[str] = Field(default=None, max_length=500)
    # Another of the book's accounts, or null for none; left out, it stays.
    bank_account_id: Optional[uuid.UUID] = None


class ConfirmOccurrence(MoneyModel):
    # Changes what this one date records; the rule keeps its own amount.
    amount: Optional[Decimal] = Field(default=None, gt=0)


class PendingOccurrenceResponse(MoneyModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    book_id: uuid.UUID
    book_name: str
    currency: str
    due_on: date
    flow: str
    category: str
    amount: Decimal
    description: Optional[str] = None


class RecurringResponse(MoneyModel):
    id: uuid.UUID
    flow: str
    category: str
    amount: Decimal
    description: Optional[str] = None
    period: str
    next_run_on: date
    last_run_on: Optional[date] = None
    is_active: bool
    mode: str = "auto"
    bank_account_id: Optional[uuid.UUID] = None


# -------------------------------------------------------------- reports
class SummaryResponse(MoneyModel):
    income: Decimal
    expense: Decimal
    net: Decimal
    transaction_count: int


class DayResponse(MoneyModel):
    """One book's day, in the same split the bot's daily list shows."""

    on: date
    business_income: Decimal
    business_expense: Decimal
    business_net: Decimal
    personal_income: Decimal
    personal_expense: Decimal
    installment: Decimal
    savings_operational: Decimal
    savings_final: Decimal
    transaction_count: int


class MonthlyPoint(MoneyModel):
    """`period` is the Jalali month in the same form the other reports accept."""

    period: str
    label: str
    income: Decimal
    expense: Decimal
    net: Decimal
    transaction_count: int


class DailyPoint(MoneyModel):
    on: date
    income: Decimal
    expense: Decimal


class CategoryLine(MoneyModel):
    category: str
    total: Decimal
    share_percent: Decimal


# -------------------------------------------------- budgets, debts, loans
class BudgetRequest(MoneyModel):
    target: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0)
    # "category" caps one named category; "flow" caps everything going one way.
    kind: str = "category"


class BudgetResponse(MoneyModel):
    id: uuid.UUID
    label: str
    kind: str
    limit: Decimal
    spent: Decimal
    remaining: Decimal
    percent_used: int


class DebtRequest(MoneyModel):
    person: str = Field(min_length=1, max_length=120)
    amount: Decimal = Field(gt=0)
    direction: str
    due_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=500)
    # The account the cash went through, when money really changed hands (lent, or borrowed). Left out or
    # null, none moved: a debt from a credit sale moves none, and guessing would count it twice.
    bank_account_id: Optional[uuid.UUID] = None
    # The day the money moved; left out, today.
    occurred_on: Optional[date] = None


class DebtIncreaseRequest(MoneyModel):
    """The debt grew: more lent to them, or more borrowed from them."""

    amount: Decimal = Field(gt=0)
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)
    bank_account_id: Optional[uuid.UUID] = None


class DebtMovementResponse(MoneyModel):
    id: uuid.UUID
    # "increase" (it grew) or "payment" (some was paid).
    kind: str
    amount: Decimal
    occurred_on: date
    note: Optional[str] = None
    bank_account_id: Optional[uuid.UUID] = None
    # The income or expense it was recorded as, when it was.
    transaction_id: Optional[uuid.UUID] = None


class DebtSettleRequest(Model):
    # Off unless asked: if the original sale or purchase is already recorded,
    # recording the payment as well counts the same money twice.
    record_transaction: bool = False
    # A part payment: how much of what is left was paid. Left out, the whole of it is.
    amount: Optional[Decimal] = Field(default=None, gt=0)
    # The day it was paid; left out, today.
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)
    # Cash that really moved goes through this account and is neither income nor expense. Left out or
    # null, none moved (a credit sale already counted it). With `record_transaction`, this is instead the
    # account of the income or expense recorded: left out is the book's default, null is none.
    bank_account_id: Optional[uuid.UUID] = None


class DebtResponse(MoneyModel):
    id: uuid.UUID
    person: str
    amount: Decimal
    paid: Decimal = Decimal("0")
    remaining: Optional[Decimal] = None
    direction: str
    is_settled: bool
    due_on: Optional[date] = None
    note: Optional[str] = None
    # Real cash moved on it (through an account, or recorded as income or expense): deleting it then
    # needs `undo_cash`, which takes that cash back too.
    cash_moved: bool = False


class LoanRequest(MoneyModel):
    title: str = Field(min_length=1, max_length=120)
    # The amount of one instalment, not the total. That is how the domain
    # models a loan and how a person is told about one: "twelve of 4,000,000".
    installment_amount: Decimal = Field(gt=0)
    installment_count: int = Field(gt=0, le=600)
    starts_on: date


class LoanResponse(MoneyModel):
    id: uuid.UUID
    title: str
    # "consumer" (every installment is an expense) or "capital" (it bought something kept).
    kind: str = "consumer"
    principal: Optional[Decimal] = None
    installment_amount: Decimal
    installment_count: int
    paid_count: int
    paid_amount: Decimal
    remaining: Decimal
    percent_paid: int
    next_due_on: Optional[date] = None
    # Every instalment's due date, in order: the first `paid_count` are the paid ones.
    due_dates: List[date] = []


class HealthResponse(Model):
    status: str
    database: str
    version: str


# ---------------------------------------------------- payroll and treasury
class PeriodRequest(Model):
    label: str = Field(min_length=1, max_length=60)
    starts_on: date
    ends_on: date


class PeriodUpdateRequest(Model):
    """Any of a period's name, start or end. Omitted fields stay as they are."""

    label: Optional[str] = Field(default=None, min_length=1, max_length=40)
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None


class PeriodResponse(Model):
    id: uuid.UUID
    label: str
    status: str
    starts_on: date
    ends_on: date
    locked_at: Optional[datetime] = None


class DistributionResponse(MoneyModel):
    gross_income: Decimal
    direct_costs: Decimal
    net_profit: Decimal
    treasury_total: Decimal
    # What the treasury keeps after this book's cost policy is applied. Under
    # FROM_TREASURY it can be negative, and saying so is the point.
    treasury_net: Decimal
    distributable: Decimal
    # How far a losing month fell short; the distributable floors at zero.
    shortfall: Decimal
    cost_policy: str


class ShareRequest(MoneyModel):
    user_id: uuid.UUID
    basis: str
    value: Decimal = Field(gt=0)
    effective_from: Optional[date] = None
    # With it, the cut holds only through this day and the previous one resumes after.
    effective_to: Optional[date] = None


class ShareResponse(MoneyModel):
    user_id: uuid.UUID
    display_name: str
    basis: str
    value: Decimal
    effective_from: date
    # Set when this cut is temporary: the day it stops holding.
    effective_to: Optional[date] = None


class PerformanceRequest(MoneyModel):
    user_id: uuid.UUID
    hours_worked: Optional[Decimal] = Field(default=None, ge=0)
    days_worked: Optional[Decimal] = Field(default=None, ge=0)
    overtime_hours: Optional[Decimal] = Field(default=None, ge=0)
    absence_days: Optional[Decimal] = Field(default=None, ge=0)
    leave_days: Optional[Decimal] = Field(default=None, ge=0)
    mission_days: Optional[Decimal] = Field(default=None, ge=0)
    late_count: Optional[Decimal] = Field(default=None, ge=0)
    points: Optional[Decimal] = Field(default=None, ge=0)


class PerformanceResponse(MoneyModel):
    user_id: uuid.UUID
    display_name: str
    hours_worked: Decimal
    days_worked: Decimal
    overtime_hours: Decimal
    absence_days: Decimal
    leave_days: Decimal
    mission_days: Decimal
    late_count: Decimal
    points: Decimal


class AdjustmentRequest(MoneyModel):
    user_id: uuid.UUID
    kind: str
    mode: str = "amount"
    # Signed: negative is a deduction. One field rather than a value plus a
    # direction, because two fields can disagree and a sign cannot.
    value: Decimal
    reason: Optional[str] = Field(default=None, max_length=500)


class AdjustmentResponse(MoneyModel):
    id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    kind: str
    mode: str
    value: Decimal
    reason: Optional[str] = None


class PaymentResponse(MoneyModel):
    id: uuid.UUID
    amount: Decimal
    currency: str
    # Into the payslip's currency; 1 when paid in it. Without it, "50 USDT"
    # in this list could not be reconciled with the payslip's `paid`.
    conversion_rate: Decimal
    paid_on: date
    reference: Optional[str] = None
    # The bank account the money left, when it was paid in the book's own currency.
    bank_account_id: Optional[uuid.UUID] = None


class PayslipResponse(MoneyModel):
    id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    distributable_snapshot: Decimal
    share_basis: str
    share_value: Decimal
    base_share: Decimal
    adjustments_total: Decimal
    net_pay: Decimal
    paid: Decimal
    # Negative once a recalculation leaves the payslip below what was paid.
    outstanding: Decimal
    # What was paid beyond the payslip, less the fraction a token settlement
    # may land past it — the figure a person should be shown. Zero otherwise.
    overpaid: Decimal
    currency: str
    payments: List[PaymentResponse]


class PayRequest(MoneyModel):
    amount: Decimal = Field(gt=0)
    # None means the payslip's own currency. Another must be one the book has
    # enabled and holds enough of, and must carry `conversion_rate` into the
    # payslip's currency. The bot could pay a member in tether; this could not.
    currency: Optional[str] = None
    conversion_rate: Optional[Decimal] = Field(default=None, gt=0)
    paid_on: Optional[date] = None
    # The column is 80 wide. Allowing 120 here passed validation and then
    # failed the write on PostgreSQL with a 500 that SQLite never showed.
    reference: Optional[str] = Field(default=None, max_length=80)
    # The account the money left: left out is the book's default, null is none. Only a payment in the
    # book's own currency leaves an account.
    bank_account_id: Optional[uuid.UUID] = None


class FundRequest(Model):
    name: str = Field(min_length=1, max_length=80)
    kind: str = "main"


class FundResponse(MoneyModel):
    id: uuid.UUID
    name: str
    kind: str
    is_active: bool
    balance: Decimal


class TreasuryRuleRequest(MoneyModel):
    basis: str
    value: Decimal = Field(gt=0)
    effective_from: Optional[date] = None
    category: Optional[str] = Field(default=None, max_length=80)
    # A cut that changes between periods needs the old one to stop, or both
    # apply and the treasury takes the sum of them.
    effective_to: Optional[date] = None


class CloseRuleRequest(Model):
    effective_to: date


class TreasuryRuleResponse(MoneyModel):
    id: uuid.UUID
    fund_id: uuid.UUID
    basis: str
    value: Decimal
    category: Optional[str] = None
    effective_from: date
    effective_to: Optional[date] = None
    is_active: bool


# ----------------------------------------------------------------- market
class MarketRateResponse(Model):
    pair: str
    base: str
    quote: str
    # A string, not MoneyModel's `str(Decimal)`: that switches to scientific
    # notation for a very small price (`4.5E-7`), which no client should have
    # to parse. The route writes it positionally.
    value: str
    source: str
    fetched_at: datetime
    age_seconds: int
    stale: bool


class QuoteResponse(Model):
    """One unit of `code` in `base`. `exact` false means an estimate and must be shown as one."""

    code: str
    base: str
    value: str
    exact: bool
    source: str
    fetched_at: Optional[datetime] = None
    age_seconds: int = 0


# ------------------------------------------------- assets, funds, capital
class AssetRequest(MoneyModel):
    # Left empty, a priced `instrument` names it («طلای ۱۸ عیار»); one with neither is refused.
    name: str = Field(default="", max_length=80)
    kind: str = "other"
    cost: Decimal = Field(gt=0)
    acquired_on: date
    quantity: Optional[Decimal] = Field(default=None, gt=0)
    unit: Optional[str] = Field(default=None, max_length=16)
    note: Optional[str] = Field(default=None, max_length=500)
    # Bought with a loan: what was paid now, then the installment and how many. Left out, it was paid in cash.
    down_payment: Optional[Decimal] = Field(default=None, ge=0)
    installment_amount: Optional[Decimal] = Field(default=None, gt=0)
    installment_count: Optional[int] = Field(default=None, ge=1, le=600)
    loan_starts_on: Optional[date] = None
    # Or tied to a loan already made under the instalments (one with no payments yet), after `down_payment`.
    loan_id: Optional[uuid.UUID] = None
    # What it is, when the market prices it (`gold18`, `EMAMI`, `TRX`…): then it is valued at today's price.
    instrument: Optional[str] = Field(default=None, max_length=16)
    # The account the cash paid now came out of: left out is the book's default, null is none.
    bank_account_id: Optional[uuid.UUID] = None


class AssetResponse(MoneyModel):
    id: uuid.UUID
    name: str
    kind: str
    cost: Decimal
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    acquired_on: date
    loan_id: Optional[uuid.UUID] = None
    instrument: Optional[str] = None
    note: Optional[str] = None
    sold_on: Optional[date] = None
    sold_for: Optional[Decimal] = None


class AssetSaleRequest(MoneyModel):
    price: Decimal = Field(gt=0)
    sold_on: date
    # The account the money arrived in: left out is the book's default, null is none.
    bank_account_id: Optional[uuid.UUID] = None


class CircleRequest(MoneyModel):
    name: str = Field(min_length=1, max_length=80)
    monthly_amount: Decimal = Field(gt=0)
    months: int = Field(ge=1, le=600)
    payout_amount: Decimal = Field(gt=0)
    starts_on: date
    turn_month: Optional[int] = Field(default=None, ge=1, le=600)


class CircleResponse(MoneyModel):
    id: uuid.UUID
    name: str
    monthly_amount: Decimal
    months: int
    payout_amount: Decimal
    starts_on: date
    turn_month: Optional[int] = None
    paid_months: int
    claim: Decimal
    owed: Decimal
    received_on: Optional[date] = None
    received_amount: Optional[Decimal] = None


class CircleMovementRequest(MoneyModel):
    on: date
    # Left out, the fund's own monthly amount (or, for the turn, its payout).
    amount: Optional[Decimal] = Field(default=None, gt=0)
    # The account the money moved through: left out is the book's default, null is none.
    bank_account_id: Optional[uuid.UUID] = None


class CapitalOverviewResponse(MoneyModel):
    assets: Decimal
    fund_claims: Decimal
    liabilities: Decimal
    net: Decimal


# ------------------------------------------------ portfolio and financial notes
class InstrumentResponse(MoneyModel):
    code: str
    name: str
    unit: str
    group: str
    source: str
    # Toman for one unit, when the market can price it.
    price: Optional[Decimal] = None
    exact: bool = False
    price_source: str = ""
    as_of: Optional[datetime] = None


class PortfolioHoldingRequest(MoneyModel):
    instrument: str = Field(min_length=1, max_length=16)
    quantity: Decimal = Field(gt=0)
    cost: Optional[Decimal] = Field(default=None, ge=0)
    acquired_on: Optional[date] = None
    label: Optional[str] = Field(default=None, max_length=80)
    # Only for an instrument with no feed ("other"): what one unit is worth, in the book's currency.
    unit_price: Optional[Decimal] = Field(default=None, gt=0)
    note: Optional[str] = Field(default=None, max_length=500)


class PortfolioHoldingUpdate(MoneyModel):
    quantity: Optional[Decimal] = Field(default=None, gt=0)
    cost: Optional[Decimal] = Field(default=None, ge=0)
    unit_price: Optional[Decimal] = Field(default=None, gt=0)
    label: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)
    acquired_on: Optional[date] = None


class PortfolioHoldingResponse(MoneyModel):
    id: uuid.UUID
    # "holding": written down here. "asset": bought and kept (it moved the wallet, and may have a loan).
    kind: str = "holding"
    instrument: str
    name: str
    unit: str
    group: str
    quantity: Decimal
    cost: Optional[Decimal] = None
    acquired_on: Optional[date] = None
    note: Optional[str] = None
    price: Optional[Decimal] = None
    value: Optional[Decimal] = None
    profit: Optional[Decimal] = None
    profit_percent: Optional[Decimal] = None
    price_source: str = ""
    exact: bool = False
    as_of: Optional[datetime] = None
    loan_id: Optional[uuid.UUID] = None
    sold_on: Optional[date] = None
    sold_for: Optional[Decimal] = None


class PortfolioResponse(MoneyModel):
    currency: str
    holdings: List[PortfolioHoldingResponse]
    total_value: Decimal
    total_cost: Decimal
    total_profit: Decimal
    unpriced: int


class FinancialNoteRequest(MoneyModel):
    title: str = Field(min_length=1, max_length=120)
    text: Optional[str] = Field(default=None, max_length=2000)


class NoteEntryRequest(MoneyModel):
    # "spent" puts money into the thing, "value" says what it is worth, "note" is only words.
    kind: str
    occurred_on: date
    amount: Optional[Decimal] = Field(default=None, gt=0)
    memo: Optional[str] = Field(default=None, max_length=1000)


class NoteEntryUpdate(MoneyModel):
    """What may change on a line already written; whatever is left out stays."""

    occurred_on: Optional[date] = None
    amount: Optional[Decimal] = Field(default=None, gt=0)
    memo: Optional[str] = Field(default=None, max_length=1000)


class NoteEntryResponse(MoneyModel):
    id: uuid.UUID
    kind: str
    occurred_on: date
    amount: Optional[Decimal] = None
    memo: Optional[str] = None


class FinancialNoteUpdate(MoneyModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    text: Optional[str] = Field(default=None, max_length=2000)


class FinancialNoteResponse(MoneyModel):
    id: uuid.UUID
    title: str
    text: Optional[str] = None
    entries: List[NoteEntryResponse]
    spent: Decimal
    value: Optional[Decimal] = None
    value_on: Optional[date] = None
    gain: Optional[Decimal] = None



# ------------------------------------------------------------ bank accounts
class BankAccountRequest(MoneyModel):
    # The bank and the holder are required; everything else is for whoever needs to copy a number.
    # Both are left out for a cash wallet (`kind: "cash"`), which has no bank, holder or numbers.
    bank_name: Optional[str] = Field(default=None, max_length=80)
    holder_name: Optional[str] = Field(default=None, max_length=120)
    kind: str = Field(default="bank", pattern="^(bank|cash)$")
    # Shown instead of "bank holder" when given.
    display_name: Optional[str] = Field(default=None, max_length=80)
    card_number: Optional[str] = Field(default=None, max_length=40)
    account_number: Optional[str] = Field(default=None, max_length=40)
    sheba: Optional[str] = Field(default=None, max_length=40)
    # What was in the account before anything was recorded here: not income, not a transaction.
    opening_balance: Decimal = Decimal("0")
    # Defaults to the first book's base currency (or toman); a book links it only if it matches.
    currency: Optional[str] = Field(default=None, max_length=8)
    # Books to link it to straight away; the owner must be allowed to manage accounts in each.
    book_ids: List[uuid.UUID] = Field(default_factory=list)


class BankAccountUpdate(MoneyModel):
    bank_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    holder_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    # Null clears it, and the account goes back to being shown as "bank holder".
    display_name: Optional[str] = Field(default=None, max_length=80)
    card_number: Optional[str] = Field(default=None, max_length=40)
    account_number: Optional[str] = Field(default=None, max_length=40)
    sheba: Optional[str] = Field(default=None, max_length=40)
    opening_balance: Optional[Decimal] = None
    # What the bank says the account holds now. The opening balance is worked out from it (this minus
    # what every book put in or took out), so the total matches the bank. Instead of `opening_balance`.
    current_balance: Optional[Decimal] = None
    is_active: Optional[bool] = None


class BankLinkRequest(Model):
    make_default: bool = False


class BankLinkUpdate(Model):
    is_active: Optional[bool] = None
    is_default: Optional[bool] = None


class BankShareResponse(MoneyModel):
    """One book's part of an account."""

    book_id: uuid.UUID
    book_name: str
    # What this book's own transactions have put into the account, net of what they took out.
    balance: Decimal
    is_active: bool
    is_default: bool


class BankAccountResponse(MoneyModel):
    """An account as its owner sees it: every number, every book, and the one real balance."""

    id: uuid.UUID
    title: str
    bank_name: str
    holder_name: str
    display_name: Optional[str] = None
    card_number: Optional[str] = None
    account_number: Optional[str] = None
    sheba: Optional[str] = None
    currency: str
    kind: str = "bank"
    opening_balance: Decimal
    is_active: bool
    # Opening balance plus every book's share: the balance the bank itself would show.
    total_balance: Decimal
    shares: List[BankShareResponse]
    created_at: datetime


class BookBankResponse(MoneyModel):
    """An account as one book sees it, which is what is chosen from when recording."""

    id: uuid.UUID
    title: str
    bank_name: str
    holder_name: str
    display_name: Optional[str] = None
    card_last4: Optional[str] = None
    # Only for the account's owner and the book's account managers; empty for everyone else.
    card_number: Optional[str] = None
    account_number: Optional[str] = None
    sheba: Optional[str] = None
    currency: str
    # Off in this book, or off everywhere: not offered for a new transaction, still shown on old ones.
    is_active: bool
    is_default: bool
    is_owner: bool
    # This book's own share; null for someone who may not view reports. Never the account's total,
    # which would show what other books did.
    balance: Optional[Decimal] = None


class BankShareCheckResponse(MoneyModel):
    book_id: uuid.UUID
    book_name: str
    journal: Decimal
    transactions: Decimal


class BankReconciliationResponse(MoneyModel):
    bank_id: uuid.UUID
    opening: Decimal
    shares: List[BankShareCheckResponse]
    from_journal: Decimal
    from_transactions: Decimal
    consistent: bool


class BankTransferRequest(MoneyModel):
    from_bank_account_id: uuid.UUID
    to_bank_account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=500)


class BankTransferUpdate(MoneyModel):
    from_bank_account_id: Optional[uuid.UUID] = None
    to_bank_account_id: Optional[uuid.UUID] = None
    amount: Optional[Decimal] = Field(default=None, gt=0)
    occurred_on: Optional[date] = None
    # Null clears the note.
    note: Optional[str] = Field(default=None, max_length=500)


class BankTransferResponse(MoneyModel):
    id: uuid.UUID
    from_bank_account_id: uuid.UUID
    from_title: str
    to_bank_account_id: uuid.UUID
    to_title: str
    amount: Decimal
    occurred_on: date
    note: Optional[str] = None
    created_at: datetime


class BankAssignRequest(Model):
    # Limit it to a stretch of time; both left out means every transaction that names no account.
    since: Optional[date] = None
    until: Optional[date] = None


class BankAssignResponse(Model):
    moved: int
    # Closed periods are not rewritten; this is how many were left as they were.
    left: int


class BookTransferRequest(MoneyModel):
    """Money moved from one of your books to another: an account of each, and how much."""

    from_book_id: uuid.UUID
    to_book_id: uuid.UUID
    from_bank_account_id: uuid.UUID
    to_bank_account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    occurred_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=500)


class BookTransferResponse(MoneyModel):
    """One book's side of a transfer between books."""

    pair_id: uuid.UUID
    # "out": the money left this book; "in": it arrived here.
    direction: str
    bank_account_id: uuid.UUID
    bank_title: str
    other_book_id: uuid.UUID
    # Null when you are not a member of the other book: you are not told what it is called.
    other_book_name: Optional[str] = None
    amount: Decimal
    occurred_on: date
    note: Optional[str] = None
    created_at: datetime


# ------------------------------------------------------ income into a personal book
class IncomeLinkRequest(MoneyModel):
    """Write my income from a team or business book into one of my own."""

    source_book_id: uuid.UUID
    target_book_id: uuid.UUID
    # payment (each time I am paid), period (my net pay when a payroll period closes), or a running
    # share of the book's net income: daily, weekly or monthly.
    mode: str
    # What the income is filed under, one of the target book's income categories; left out, the name of the
    # source book.
    category: Optional[str] = Field(default=None, max_length=80)
    # Nothing before this day is written; left out, today.
    starts_on: Optional[date] = None
    # The target book's account the income arrives in: left out is its default, null is none.
    bank_account_id: Optional[uuid.UUID] = None
    # Also take the same amount out of the source business as the owner's draw, so what that business
    # holds follows what its owner took. Left out: on for a business, off for anything else (a team pays
    # through payroll). Only a business can take draws.
    draws: Optional[bool] = None


class IncomeLinkUpdate(MoneyModel):
    mode: Optional[str] = None
    category: Optional[str] = Field(default=None, min_length=1, max_length=80)
    starts_on: Optional[date] = None
    is_active: Optional[bool] = None
    draws: Optional[bool] = None


class IncomeLinkResponse(MoneyModel):
    id: uuid.UUID
    source_book_id: uuid.UUID
    source_book_name: str
    target_book_id: uuid.UUID
    target_book_name: str
    mode: str
    category: str
    starts_on: date
    bank_account_id: Optional[uuid.UUID] = None
    is_active: bool
    # Incomes written so far, what they add up to, and how many the target book refused.
    entries: int
    total: Decimal
    problems: int
    draws: bool = False
    # Plain sentences about why nothing (or not everything) was written: a start day that has not come, or
    # transactions from before it.
    notes: List[str] = Field(default_factory=list)
    created_at: datetime


class IncomeEntryResponse(MoneyModel):
    ref: str
    occurred_on: date
    amount: Decimal
    transaction_id: Optional[uuid.UUID] = None
    # Why the target book refused it, when it did; a resync tries again.
    problem: Optional[str] = None
