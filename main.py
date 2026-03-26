import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from functools import lru_cache
from typing import Any


BOT_TOKEN = os.getenv(
    "BOT_TOKEN",
    "8594013620:AAEsOm4PwEXePy0YE_W5FF5vjWErEuV-HHM",
)
API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"
SITE_BASE = "https://www.test-uz.ru"
GRADE_URL = f"{SITE_BASE}/sor_uz.php?klass=8"
USER_AGENT = "Mozilla/5.0 (compatible; BSB-CHSB-Bot/1.0)"


def telegram_api(method: str, payload: dict[str, Any] | None = None) -> Any:
    data = None
    headers = {"User-Agent": USER_AGENT}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        f"{API_BASE}/{method}",
        data=data,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {result}")
    return result["result"]


def fetch_html(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
        content_type = response.headers.get_content_charset()

    encoding = content_type or detect_encoding(raw) or "utf-8"
    return raw.decode(encoding, errors="replace")


def detect_encoding(raw: bytes) -> str | None:
    head = raw[:500].decode("ascii", errors="ignore")
    match = re.search(r"charset=([a-zA-Z0-9_-]+)", head, re.IGNORECASE)
    return match.group(1) if match else None


@lru_cache(maxsize=1)
def get_subjects() -> list[dict[str, str]]:
    page = fetch_html(GRADE_URL)
    pattern = re.compile(
        r"<td><a href=['\"](?P<href>sor_uz\.php\?cat=\d+)['\"]><strong>(?P<title>.*?)</strong></a></td>",
        re.IGNORECASE | re.DOTALL,
    )
    subjects = []
    for match in pattern.finditer(page):
        title = clean_text(match.group("title"))
        href = match.group("href")
        cat = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)["cat"][0]
        subjects.append(
            {
                "cat": cat,
                "title": title,
                "url": urllib.parse.urljoin(SITE_BASE, href),
            }
        )
    return subjects


@lru_cache(maxsize=64)
def get_controls(cat: str) -> tuple[str, list[dict[str, str]]]:
    url = f"{SITE_BASE}/sor_uz.php?cat={urllib.parse.quote(cat)}"
    page = fetch_html(url)
    heading_match = re.search(r"<h1>(.*?)</h1>", page, re.IGNORECASE | re.DOTALL)
    heading = clean_text(heading_match.group(1)) if heading_match else "8-sinf BSB"

    row_pattern = re.compile(
        r"<tr>\s*<th scope=\"row\">\d+</th>\s*"
        r"<th scope=\"row\">(?P<year>.*?)</th>\s*"
        r"<td><a href=['\"](?P<href>sor_uz\.php\?control=\d+)['\"]>(?P<title>.*?)</a>"
        r"(?P<badge>.*?)</td>",
        re.IGNORECASE | re.DOTALL,
    )

    items = []
    for match in row_pattern.finditer(page):
        year = clean_text(match.group("year"))
        title = clean_text(match.group("title"))
        badge = clean_text(re.sub(r"<.*?>", " ", match.group("badge")))
        items.append(
            {
                "year": year,
                "title": title,
                "badge": badge,
                "url": urllib.parse.urljoin(SITE_BASE, match.group("href")),
            }
        )
    return heading, items


def clean_text(value: str) -> str:
    no_tags = re.sub(r"<.*?>", " ", value)
    normalized = html.unescape(no_tags)
    return re.sub(r"\s+", " ", normalized).strip()


def build_subject_keyboard() -> dict[str, list[list[dict[str, str]]]]:
    buttons = []
    row = []
    for subject in get_subjects():
        row.append(
            {
                "text": subject["title"],
                "callback_data": f"subject:{subject['cat']}",
            }
        )
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([{"text": "Saytni ochish", "url": GRADE_URL}])
    return {"inline_keyboard": buttons}


def build_controls_message(cat: str) -> str:
    heading, items = get_controls(cat)
    if not items:
        return (
            f"<b>{html.escape(heading)}</b>\n\n"
            "Bu fan uchun hozircha ro'yxat topilmadi.\n"
            f"<a href=\"{SITE_BASE}/sor_uz.php?cat={cat}\">Sahifani ochish</a>"
        )

    lines = [f"<b>{html.escape(heading)}</b>", ""]
    for index, item in enumerate(items[:25], start=1):
        extra = f" ({item['year']})" if item["year"] else ""
        if item["badge"]:
            extra += f" - {item['badge']}"
        lines.append(
            f"{index}. <a href=\"{item['url']}\">{html.escape(item['title'])}</a>{html.escape(extra)}"
        )

    if len(items) > 25:
        lines.extend(
            [
                "",
                f"Yana {len(items) - 25} ta variant bor.",
                f"<a href=\"{SITE_BASE}/sor_uz.php?cat={cat}\">To'liq ro'yxatni ochish</a>",
            ]
        )

    return "\n".join(lines)


def send_welcome(chat_id: int, first_name: str | None = None) -> None:
    name = f", {html.escape(first_name)}" if first_name else ""
    text = (
        f"Salom{name}!\n\n"
        "Bu bot `test-uz.ru` dagi 8-sinf BSB fanlarini ko'rsatadi.\n"
        "Kerakli fan ustiga bosing, bot sizga nazoratlar ro'yxatini yuboradi."
    )
    telegram_api(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "reply_markup": build_subject_keyboard(),
        },
    )


def handle_message(message: dict[str, Any]) -> None:
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip().lower()

    if text in {"/start", "/help", "/fanlar", "fanlar", "/bsb"}:
        send_welcome(chat_id, message.get("from", {}).get("first_name"))
        return

    telegram_api(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": "Fanlar ro'yxatini ko'rish uchun /start yoki /fanlar yuboring.",
            "reply_markup": build_subject_keyboard(),
        },
    )


def handle_callback(callback_query: dict[str, Any]) -> None:
    callback_id = callback_query["id"]
    data = callback_query.get("data", "")
    message = callback_query.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")

    telegram_api("answerCallbackQuery", {"callback_query_id": callback_id})

    if not data.startswith("subject:") or chat_id is None or message_id is None:
        return

    cat = data.split(":", 1)[1]
    text = build_controls_message(cat)
    telegram_api(
        "editMessageText",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {
                "inline_keyboard": [
                    [{"text": "Boshqa fanlar", "callback_data": "back:subjects"}],
                    [{"text": "Asl sahifa", "url": f"{SITE_BASE}/sor_uz.php?cat={cat}"}],
                ]
            },
        },
    )


def handle_back_callback(callback_query: dict[str, Any]) -> None:
    callback_id = callback_query["id"]
    message = callback_query.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    telegram_api("answerCallbackQuery", {"callback_query_id": callback_id})

    if chat_id is None or message_id is None:
        return

    telegram_api(
        "editMessageText",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": (
                "8-sinf BSB fanlari ro'yxati.\n"
                "Kerakli fan ustiga bosing, bot nazoratlar ro'yxatini chiqaradi."
            ),
            "reply_markup": build_subject_keyboard(),
        },
    )


def process_update(update: dict[str, Any]) -> None:
    if "message" in update:
        handle_message(update["message"])
        return

    callback_query = update.get("callback_query")
    if not callback_query:
        return

    data = callback_query.get("data", "")
    if data == "back:subjects":
        handle_back_callback(callback_query)
    elif data.startswith("subject:"):
        handle_callback(callback_query)


def run_bot() -> None:
    offset = None
    print("Bot ishga tushdi. To'xtatish uchun Ctrl+C bosing.")
    while True:
        payload: dict[str, Any] = {"timeout": 30}
        if offset is not None:
            payload["offset"] = offset

        try:
            updates = telegram_api("getUpdates", payload)
            for update in updates:
                offset = update["update_id"] + 1
                process_update(update)
        except KeyboardInterrupt:
            print("Bot to'xtatildi.")
            break
        except Exception as error:
            print(f"Xatolik: {error}")
            time.sleep(5)


if __name__ == "__main__":
    run_bot()
