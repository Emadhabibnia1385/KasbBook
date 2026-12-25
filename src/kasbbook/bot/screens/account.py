"""The account screens: profile, password, messengers, API key, sessions."""

from __future__ import annotations

from typing import Iterable, List

from ...adapters.base import Button
from ...modules.identity.models import Identity, Provider
from ...shared import jalali
from .common import (
    Screen,
    back_row,
    cancel_row,
    home_row,
    rows_of,
    rtl,
)


PROVIDER_LABELS = {
    Provider.TELEGRAM: "تلگرام",
    Provider.BALE: "بله",
    Provider.RUBIKA: "روبیکا",
    Provider.EITAA: "ایتا",
    Provider.WEB: "وب",
}


def merge_confirm(preview) -> Screen:
    """The messenger already has an account; the web account that asked to link it is named, and the person agrees."""
    who = f"«{preview.keep_username}»" if preview.keep_username else f"«{preview.keep_name}»"
    books = f"{preview.absorb_books:,}"
    text = rtl(
        "🔗 این پیام‌رسان از قبل یک حساب کسب‌بوک دارد.\n\n"
        f"می‌خواهی همهٔ چیزهایش ({books} دفتر و عضویت) با حساب وب {who} یکی شود؟\n\n"
        "بعد از ادغام همه‌چیز در همان حساب وب است و از همین ربات هم به آن می‌رسی. "
        "برگشت ندارد.\n\n"
        "اگر خودت این لینک را از پنل نساخته‌ای، «انصراف» را بزن."
    )
    return text, [
        [Button("✅ بله، یکی کن", data="mg:yes")],
        cancel_row("mg:no"),
    ]


def merge_done(display_name: str) -> Screen:
    return rtl(f"✅ حساب‌ها یکی شد؛ حالا همهٔ دفترهای {display_name} این‌جاست."), [home_row()]


def merge_declined() -> Screen:
    return rtl("انصراف دادی؛ چیزی عوض نشد."), [home_row()]


def not_linked(code: str) -> Screen:
    """Shown when this messenger account is not attached to any KasbBook account."""
    text = rtl(
        "این حساب هنوز به KasbBook وصل نیست.\n\n"
        "دو راه داری:\n\n"
        "1. اگر حساب داری، در پنل وب وارد شو و این کد را وارد کن:\n"
        f"    {code}\n\n"
        "2. اگر نداری، همین‌جا یک حساب تازه بساز.\n\n"
        "کد تا 15 دقیقه معتبر است."
    )
    return text, [
        [Button("🆕 ساخت حساب تازه", data="acc:create")],
        [Button("🔄 کد جدید", data="acc:newcode")],
    ]


# -------------------------------------------------------- linked identities
def account_created(display_name: str) -> Screen:
    """A brand-new account is reachable from this messenger and nowhere else.

    Saying so now is much cheaper than explaining it to someone who has lost
    their Telegram account and their books with it.
    """
    return rtl(
        f"✅ حسابت ساخته شد، {display_name}.\n\n"
        "فعلاً فقط از همین پیام‌رسان به آن می‌رسی. اگر این حساب را از دست بدهی، "
        "دفترهایت هم می‌روند.\n\n"
        "یک ایمیل یا شماره اضافه کن تا حسابت راه برگشت داشته باشد."
    ), [
        [Button("📧 افزودن ایمیل یا شماره", data="acc:contact")],
        [Button("بعداً", data="nav:home")],
    ]


def account_panel(user, identities: Iterable[Identity], current: Provider) -> Screen:
    """Everything about the account itself, rather than about its books."""
    rows = list(identities)
    lines = [f"👤 {user.display_name}", ""]

    lines.append(f"📧 ایمیل: {user.email or 'ندارد'}")
    lines.append(f"📱 شماره: {user.phone or 'ندارد'}")
    lines.append(f"🔑 رمز: {'دارد' if user.password_hash else 'ندارد'}")
    lines.append(f"🕐 منطقهٔ زمانی: {user.timezone}")

    lines += ["", "🔗 پیام‌رسان‌های متصل:"]
    for identity in rows:
        label = PROVIDER_LABELS.get(identity.provider, identity.provider.value)
        who = identity.external_username or identity.external_id
        here = " ← همین‌جا" if identity.provider is current else ""
        lines.append(f"  • {label}: {who}{here}")

    if not user.email and not user.phone:
        lines += [
            "",
            "⚠️ این حساب راه برگشت ندارد. اگر پیام‌رسانت را از دست بدهی، "
            "دفترهایت هم می‌روند.",
        ]
    elif not user.password_hash:
        lines += ["", "برای ورود از وب یا API، یک رمز تعیین کن."]

    return rtl("\n".join(lines)), [
        [Button("✏️ نام", data="acc:name"),
         Button("🕐 منطقهٔ زمانی", data="acc:tz")],
        [Button("📧 ایمیل", data="acc:email"),
         Button("📱 شماره", data="acc:phone")],
        [Button("🔑 " + ("تغییر رمز" if user.password_hash else "تعیین رمز"),
                data="acc:pw")],
        [Button("🖥 نشست‌های فعال", data="acc:sessions"),
         Button("🔌 API", data="acc:api")],
        [Button("♻️ ریست داده‌ها", data="acc:reset"),
         Button("🗑 حذف حساب", data="acc:close")],
        [Button("🔐 ورود به حساب دیگر", data="acc:login")],
        [Button("👥 دعوت‌های تیمی", data="iv:inbox")],
        # Home really is this screen's parent: it hangs off the main menu.
        back_row("nav:home"),
    ]


def _reading(docs_url: str, guide_url: str) -> List[List[Button]]:
    """The two places to read, side by side, and neither if there is nowhere.

    They answer different questions. The reference lists the endpoints and is
    what somebody writing a script needs open; the guide is what explains why
    money crosses as a string and why a period is Jalali — the things that turn
    a working request into a correct one. Linking only the reference left the
    second question with no answer reachable from inside the bot.

    An unset URL produces no button rather than a dead one.
    """
    row = []
    if docs_url:
        row.append(Button("📄 مرجع API", url=f"{docs_url.rstrip('/')}/docs"))
    if guide_url:
        row.append(Button("📗 راهنما", url=guide_url))
    return [row] if row else []


def api_panel(keys, docs_url: str = "", guide_url: str = "") -> Screen:
    """Where a person gets a credential for something that is not a person.

    An API key is issued once and stored as a digest, so this screen can never
    show an existing one — only its first few characters, which is enough to
    recognise it in a list. That is the whole reason a leaked database is worth
    nothing, and it is worth saying on the screen rather than leaving somebody
    hunting for a key that cannot be displayed.
    """
    rows = list(keys)
    lines = ["🔌 دسترسی API", ""]

    if not rows:
        lines.append(
            "با یک کلید API می‌توانی از بیرون — اسکریپت، صفحهٔ گسترده، هر برنامه‌ای — "
            "درآمد و هزینه ثبت کنی و گزارش بگیری.\n\n"
            "کلید هنوز نساخته‌ای."
        )
    else:
        lines.append("کلیدهای فعال:")
        for key in rows:
            used = "استفاده‌شده" if key.last_used_at else "هنوز استفاده نشده"
            lines.append(f"  • {key.prefix}…  ({used})")
        lines += [
            "",
            "کلید فقط یک بار، همان لحظهٔ ساخت، نشان داده می‌شود و بعد از آن فقط "
            "همین چند نویسهٔ اول باقی می‌ماند — چون خودش ذخیره نمی‌شود، فقط اثر "
            "انگشتش. اگر گمش کردی، کلید تازه بساز؛ برگرداندن قدیمی ممکن نیست.",
        ]

    buttons: List[List[Button]] = _reading(docs_url, guide_url)
    buttons.append([
        Button("🔄 کلید تازه" if rows else "🔑 ساخت کلید", data="acc:apinew")
    ])
    buttons.append(back_row("acc:panel"))
    return rtl("\n".join(lines)), buttons


def api_key_created(
    key: str, replaced: bool, docs_url: str = "", guide_url: str = ""
) -> Screen:
    """The only screen that ever contains the key itself.

    The key goes in `hidden`, not in the body, so a provider that can conceal
    text does — somebody may be reading this over a shoulder or sharing a
    screen. Providers that cannot still show it, because a key nobody can see
    is worse than one that is merely not hidden.
    """
    lines = ["🔑 کلید API"]
    if replaced:
        lines.append("کلید قبلی از همین حالا کار نمی‌کند.")
    lines += [
        "",
        "این تنها باری است که کامل نشانش می‌دهیم. جای امنی نگهش دار.",
        "",
        "برای استفاده، در هر درخواست این هدر را بفرست:",
        "X-API-Key: <کلید>",
        "",
        "👇 برای دیدن، روی خط زیر بزن",
    ]

    buttons: List[List[Button]] = _reading(docs_url, guide_url)
    buttons.append(back_row("acc:api"))
    return rtl("\n".join(lines)), buttons


def ask_email() -> Screen:
    return rtl(
        "📧 ایمیلت را بنویس.\n\n"
        "با همین می‌توانی از وب وارد شوی، و اگر پیام‌رسانت را از دست دادی "
        "حسابت را برگردانی.\n\n"
        "مثلاً: ali@example.com"
    ), [cancel_row("acc:panel")]


def ask_phone() -> Screen:
    return rtl(
        "📱 شماره‌ات را بنویس.\n\nمثلاً: 09121234567"
    ), [cancel_row("acc:panel")]


def ask_current_password() -> Screen:
    return rtl(
        "🔑 اول رمز فعلی را بنویس.\n\n"
        "پیامت بلافاصله پاک می‌شود."
    ), [cancel_row("acc:panel")]


def ask_new_password(changing: bool) -> Screen:
    what = "رمز تازه" if changing else "رمزی که می‌خواهی"
    return rtl(
        f"🔑 {what} را بنویس.\n\n"
        "دست‌کم 8 نویسه.\n"
        "پیامت بلافاصله پاک می‌شود، ولی جای امنی نگهش دار."
    ), [cancel_row("acc:panel")]


def ask_display_name(current: str) -> Screen:
    return rtl(f"✏️ نام تازه چه باشد؟\n\nالان: {current}"), [cancel_row("acc:panel")]


def ask_timezone(current: str) -> Screen:
    return rtl(
        f"🕐 منطقهٔ زمانی\n\nالان: {current}\n\n"
        "این ساعتی را تعیین می‌کند که خلاصهٔ روزانه به دستت می‌رسد."
    ), [
        # Tehran keeps a row of its own: it is the answer for almost everyone
        # here, and a row to itself is the widest tap target on the screen.
        [Button("تهران", data="acc:tzset:Asia/Tehran")],
        *rows_of([
            Button("دبی", data="acc:tzset:Asia/Dubai"),
            Button("استانبول", data="acc:tzset:Europe/Istanbul"),
            Button("لندن", data="acc:tzset:Europe/London"),
            Button("برلین", data="acc:tzset:Europe/Berlin"),
            Button("تورنتو", data="acc:tzset:America/Toronto"),
        ]),
        back_row("acc:panel"),
    ]


def session_list(sessions) -> Screen:
    """Where this account is signed in, so a surprise can be noticed."""

    rows = list(sessions)
    if not rows:
        return rtl(
            "🖥 هیچ نشست فعالی نداری.\n\n"
            "نشست وقتی ساخته می‌شود که از وب یا API وارد شوی."
        ), [back_row("acc:panel")]

    lines = ["🖥 نشست‌های فعال:", ""]
    for row in rows[:10]:
        where = row.ip_address or "نامشخص"
        agent = (row.user_agent or "")[:40] or "نامشخص"
        lines.append(f"• {jalali.to_text(row.created_at.date())} — {where}\n  {agent}")

    lines += ["", "اگر چیزی این‌جا را نمی‌شناسی، همه را خارج کن و رمزت را عوض کن."]
    return rtl("\n".join(lines)), [
        [Button("🚪 خروج از همهٔ نشست‌ها", data="acc:signout")],
        back_row("acc:panel"),
    ]


CLOSE_WORD = "حذف"


def confirm_close(preview) -> Screen:
    """Say exactly what will be destroyed before asking anyone to agree to it.

    "Are you sure?" is a useless question when the person cannot see what they
    are agreeing to.
    """
    if preview.blocked:
        return rtl(
            "🚫 هنوز نمی‌شود\n\n"
            "این دفترها عضو دیگری دارند و مال تو تنها نیستند:\n"
            + "\n".join(f"  • {name}" for name in preview.books_to_hand_over)
            + "\n\nاول هرکدام را به یکی از اعضایش واگذار کن، بعد دوباره بیا."
        ), [back_row("acc:panel")]

    lines = ["⚠️ حذف حساب", ""]
    if preview.books_to_delete:
        lines.append("این دفترها با همهٔ تراکنش‌هایشان پاک می‌شوند:")
        lines += [f"  • {name}" for name in preview.books_to_delete]
        lines.append("")
    if preview.other_books_left:
        lines.append(
            f"از {preview.other_books_left} دفتر دیگر بیرون می‌آیی، ولی آن دفترها "
            "می‌مانند."
        )
        lines.append("")
    lines += [
        "ایمیل، شماره، رمز و پیام‌رسان‌های متصلت پاک می‌شوند و دیگر نمی‌توانی "
        "وارد شوی.",
        "",
        "اگر در دفتر کسِ دیگری تراکنشی ثبت کرده باشی، آن تراکنش می‌ماند — "
        "چون پول واقعاً جابه‌جا شده — ولی دیگر نام تو را ندارد.",
        "",
        "این کار برگشت ندارد.",
    ]
    return rtl("\n".join(lines)), [
        [Button("🗑 می‌دانم، حذف کن", data="acc:closeok")],
        cancel_row("acc:panel"),
    ]


def ask_close_word() -> Screen:
    return rtl(
        f"برای تأیید نهایی کلمهٔ «{CLOSE_WORD}» را بنویس.\n\n"
        "هر چیز دیگری بنویسی، انصراف حساب می‌شود."
    ), [cancel_row("acc:panel")]


def account_closed(removed: bool) -> Screen:
    """The last screen this account ever sees."""
    if removed:
        text = (
            "حسابت پاک شد.\n\n"
            "چیزی از تو نمانده. اگر روزی برگردی، از صفر شروع می‌کنی."
        )
    else:
        text = (
            "حسابت بسته شد.\n\n"
            "همهٔ اطلاعات شخصی‌ات پاک شد. تراکنش‌هایی که در دفتر دیگران ثبت "
            "کرده بودی مانده‌اند، چون آن پول واقعاً جابه‌جا شده — ولی دیگر به "
            "تو وصل نیستند."
        )
    return rtl("👋 " + text), [[Button("شروع دوباره", data="acc:create")]]


RESET_WORD = "ریست"


def confirm_reset(preview) -> Screen:
    """Name every book and what becomes of it before asking anyone to agree."""
    lines = ["♻️ ریست داده‌ها", ""]
    if preview.books_to_delete:
        lines.append("این دفترها با همهٔ تراکنش‌هایشان پاک می‌شوند:")
        lines += [f"  • {name}" for name in preview.books_to_delete]
        lines.append("")
    if preview.books_to_pass_on:
        lines.append("این دفترها عضو دیگری هم دارند؛ برای او می‌مانند و مالکشان عوض می‌شود:")
        lines += [f"  • {name} ← {to}" for name, to in preview.books_to_pass_on]
        lines.append("")
    if preview.books_to_leave:
        lines.append("از این دفترها فقط خودت بیرون می‌آیی:")
        lines += [f"  • {name}" for name in preview.books_to_leave]
        lines.append("")
    lines += [
        "حساب‌های بانکی‌ات هم پاک می‌شوند. آنچه در دفترهای مشترک ثبت کرده‌ای همان‌جا می‌ماند.",
        "",
        "خود حساب می‌ماند: نام، راه ورود و پیام‌رسان‌ها. بعدش یک دفتر شخصی خالی داری.",
        "",
        "این کار برگشت ندارد.",
    ]
    return rtl("\n".join(lines)), [
        [Button("♻️ می‌دانم، ریست کن", data="acc:resetok")],
        cancel_row("acc:panel"),
    ]


def ask_reset_word() -> Screen:
    return rtl(
        f"برای تأیید نهایی کلمهٔ «{RESET_WORD}» را بنویس.\n\n"
        "هر چیز دیگری بنویسی، انصراف حساب می‌شود."
    ), [cancel_row("acc:panel")]


def account_reset() -> Screen:
    return rtl(
        "✅ همه‌چیز از صفر شروع شد.\n\nیک دفتر شخصی خالی داری و راه ورودت همان است."
    ), [home_row()]


def identity_list(identities: Iterable[Identity], current: Provider) -> Screen:
    rows = list(identities)

    if not rows:
        # A title above a lone back button says nothing, and a title ending in a
        # colon that introduces nothing says less. Attaching one happens on the
        # web, so point there — and say what it buys, since the answer to "why
        # bother" is that an account reachable one way can be lost that way.
        return rtl(
            "🔗 حساب‌های متصل\n\n"
            "با وصل‌کردن یک پیام‌رسان، از آن هم به همین حساب و همین دفترها "
            "می‌رسی و راه برگشت حسابت بیشتر می‌شود.\n\n"
            "هنوز هیچ‌کدام وصل نیست؛ از پنل وب یکی را وصل کن."
        ), [back_row("nav:home")]

    lines = ["🔗 حساب‌های متصل:", ""]
    for identity in rows:
        label = PROVIDER_LABELS.get(identity.provider, identity.provider.value)
        who = identity.external_username or identity.external_id
        here = " ← همین‌جا" if identity.provider is current else ""
        lines.append(f"• {label}: {who}{here}")

    missing = [p for p in PROVIDER_LABELS if p is not Provider.WEB and
               p not in {i.provider for i in rows}]
    if missing:
        lines += ["", "وصل‌نشده: " + "، ".join(PROVIDER_LABELS[p] for p in missing)]

    lines += ["", "برای وصل‌کردن یک پیام‌رسان دیگر، از پنل وب اقدام کن."]
    return rtl("\n".join(lines)), [back_row("nav:home")]


def ask_login_destination() -> Screen:
    return rtl("ایمیل یا شمارهٔ حساب مقصد را بفرست.\n"
               "کد به پیام‌رسان از قبل متصلِ حساب مقصد در همین نرم‌افزار ارسال می‌شود.\n"
               "دفترهای دو حساب ادغام نمی‌شوند.\n\n"
               "مثلاً: ali@example.com یا 09121234567"), [cancel_row("acc:panel")]


def ask_login_code() -> Screen:
    # The code is ten characters from an alphabet with no I, L, O, 0 or 1 in
    # it, so the example shows that shape rather than a row of digits.
    return rtl("اگر حساب مقصد در همین پیام‌رسان متصل باشد، کد ورود برایش ارسال می‌شود.\n"
               "کد را اینجا بفرست؛ اعتبار آن 5 دقیقه است.\n\n"
               "مثلاً: K7P2MXR9TD"), [cancel_row("acc:panel")]


def login_proof(code) -> Screen:
    return rtl(f"🔐 کد ورود به حساب کسب‌بوک: {code}\nاعتبار: 5 دقیقه.\n"
               "فقط در ربات رسمی یا API رسمی کسب‌بوک وارد کن. اگر درخواست نداده‌ای، این پیام را نادیده بگیر."), []


def password_reset_proof(code) -> Screen:
    return rtl(f"🔑 کد تغییر رمز حساب کسب‌بوک: {code}\nاعتبار: 10 تا 20 دقیقه.\n"
               "این کد را فقط در پنل وب کسب‌بوک وارد کن. اگر درخواست نداده‌ای، نادیده‌اش بگیر."), []


def web_login_prompt(token: str, ip: str, agent: str) -> Screen:
    """Asked before a browser is let in: the person decides, not the link."""
    where = f"\nآی‌پی: {ip}" if ip else ""
    device = f"\nدستگاه: {agent[:60]}" if agent else ""
    return rtl(
        "🌐 درخواست ورود به پنل وب کسب‌بوک\n"
        f"{where}{device}\n\n"
        "اگر خودت همین الان وارد سایت شدی، تأیید کن. اگر کسی این لینک را برایت "
        "فرستاده، «من نبودم» را بزن."
    ), [
        [Button("✅ تأیید ورود", data=f"wl:ok:{token}")],
        [Button("🚫 من نبودم", data=f"wl:no:{token}", style="danger")],
    ]


def web_login_done() -> Screen:
    return rtl("✅ وارد شدی. به مرورگر برگرد؛ پنل خودش باز می‌شود."), []


def web_login_refused() -> Screen:
    return rtl("🚫 ورود رد شد و ثبت شد. اگر کسی این لینک را فرستاده، او را جدی نگیر."), []
