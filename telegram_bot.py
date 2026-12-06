import json
import os
import re
import time
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


# --------------------------- НАСТРОЙКИ ---------------------------
# При запуске через Docker значения берутся из .env через Compose.
# При запуске напрямую заполните вторые аргументы os.getenv.

BOT_TOKEN = os.getenv("BOT_TOKEN", "")  # Токен, который выдал @BotFather.

# Заполните одно из двух полей. Второе оставьте пустым.
LINK_URL = os.getenv("LINK_URL", "")  # Например, "https://example.com/download".
FILE_PATH = os.getenv("FILE_PATH", "")  # Например, "guide.pdf" рядом со скриптом.

# Оставьте CHANNEL_ID пустым, чтобы кнопка выдачи появилась без проверки подписки.
# Для проверки подписки укажите "@channel_name" или числовой ID, например -1001234567890.
# Добавьте бота в администраторы канала.
CHANNEL_ID = os.getenv("CHANNEL_ID", "")
CHANNEL_URL = os.getenv("CHANNEL_URL", "")  # Для @channel_name можно оставить пустой.

# -----------------------------------------------------------------

CHECK_SUBSCRIPTION = "check_subscription"
CLAIM_CHECKLIST = "claim_checklist"
GREETING = "привет! здесь можно забрать наш чек-лист крутого резюме 💌"
CHECKLIST_CAPTION = (
    "лови чек-лист 🤍 внутри 15 пунктов, по которым можно пройтись перед следующим откликом\n\n"
    "а мы помогаем специалистам сделать поиск работы ПРОЩЕ. "
    "Соберем сайт-портфолио из одного сообщения/гс\n\n"
    '<a href="https://proshe.work/">наш сайт</a> · '
    '<a href="https://proshe.work/#rec5934332201">отзывы о ПРОЩЕ</a>'
)
MAX_FILE_SIZE = 50 * 1024 * 1024
MEMBER_STATUSES = {"creator", "administrator", "member"}


class TelegramError(Exception):
    def __init__(self, message, code=0, retry_after=0):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def telegram(method, params=None, *, body=None, content_type="application/json", timeout=60):
    if body is None:
        body = json.dumps(params or {}).encode("utf-8")
    request = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN.strip()}/{method}",
        data=body,
        headers={"Content-Type": content_type},
    )
    try:
        try:
            with urlopen(request, timeout=timeout) as response:
                result = json.load(response)
        except HTTPError as error:
            with error:
                try:
                    result = json.load(error)
                except ValueError:
                    raise TelegramError(f"{method}: HTTP {error.code}", error.code) from None
    except (URLError, OSError, ValueError):
        raise TelegramError(f"{method}: сбой сети или некорректный ответ Telegram") from None

    if not isinstance(result, dict):
        raise TelegramError(f"{method}: некорректный ответ Telegram")
    if not result.get("ok"):
        raise TelegramError(
            f"{method}: {result.get('description', 'ошибка Telegram')}",
            result.get("error_code", 0),
            result.get("parameters", {}).get("retry_after", 0),
        )
    return result["result"]


def read_settings():
    if not re.fullmatch(r"\d+:[\w-]+", BOT_TOKEN.strip(), flags=re.ASCII):
        raise ValueError("Укажите токен из @BotFather в BOT_TOKEN.")
    link = LINK_URL.strip()
    file_name = FILE_PATH.strip()
    if bool(link) == bool(file_name):
        raise ValueError("Заполните одно из полей LINK_URL или FILE_PATH.")

    file_path = None
    if file_name:
        file_path = Path(__file__).resolve().parent / Path(file_name).expanduser()
        if not file_path.is_file():
            raise ValueError(f"Файл не найден: {file_path}")
        if file_path.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("Укажите файл до 50 МБ или используйте LINK_URL.")

    channel_id = str(CHANNEL_ID).strip()
    channel_url = CHANNEL_URL.strip()
    if channel_id.startswith("@") and not channel_url:
        channel_url = f"https://t.me/{channel_id[1:]}"
    if channel_id and not channel_url:
        raise ValueError("Укажите пригласительную ссылку канала в CHANNEL_URL.")
    for label, url in (("LINK_URL", link), ("CHANNEL_URL", channel_url)):
        if url:
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError(f"Укажите полную ссылку с https:// или http:// в {label}.")
    if channel_id.lstrip("-").isdigit():
        channel_id = int(channel_id)
    return link, file_path, channel_id, channel_url


def send_message(chat_id, text, **options):
    telegram("sendMessage", {"chat_id": chat_id, "text": text, **options})


def answer_callback(callback_id, **options):
    telegram("answerCallbackQuery", {"callback_query_id": callback_id, **options})


def show_checklist_prompt(chat_id, subscribed, channel_url, *, message_id=None):
    text = GREETING
    if subscribed is False:
        text += "\n\nподпишись на канал ПРОЩЕ и нажми «Проверить подписку»"
        keyboard = [
            [{"text": "Канал ПРОЩЕ", "url": channel_url}],
            [{"text": "Проверить подписку", "callback_data": CHECK_SUBSCRIPTION}],
        ]
    else:
        if subscribed:
            text += "\n\nПодписка нашлась"
        keyboard = [[{"text": "Забрать чек-лист", "callback_data": CLAIM_CHECKLIST}]]

    reply_markup = {"inline_keyboard": keyboard}
    if message_id is None:
        send_message(chat_id, text, reply_markup=reply_markup)
        return

    try:
        telegram("editMessageText", {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "reply_markup": reply_markup,
        })
    except TelegramError as error:
        if error.code != 400 or "message is not modified" not in str(error).lower():
            raise


def send_material(chat_id, link, file_path):
    if file_path is None:
        send_message(
            chat_id,
            f"{CHECKLIST_CAPTION}\n\n{escape(link)}",
            parse_mode="HTML",
            link_preview_options={"is_disabled": True},
        )
        return

    with file_path.open("rb") as file:
        contents = file.read(MAX_FILE_SIZE + 1)
    if len(contents) > MAX_FILE_SIZE:
        raise OSError("Файл превышает лимит в 50 МБ.")

    boundary = uuid4().hex
    filename = file_path.name.translate(str.maketrans({
        '"': "%22", "\r": "%0D", "\n": "%0A", "\\": "%5C",
    }))
    fields = {"chat_id": chat_id, "caption": CHECKLIST_CAPTION, "parse_mode": "HTML"}
    header = "".join(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n"
        for name, value in fields.items()
    )
    header += (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="document"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    )
    body = b"".join((header.encode("utf-8"), contents, f"\r\n--{boundary}--\r\n".encode("ascii")))
    telegram("sendDocument", body=body, content_type=f"multipart/form-data; boundary={boundary}", timeout=120)


def handle_update(update, link, file_path, channel_id, channel_url):
    callback = update.get("callback_query")
    action = None
    if callback:
        action = callback.get("data")
        if action not in {CHECK_SUBSCRIPTION, CLAIM_CHECKLIST}:
            answer_callback(callback["id"])
            return
        message = callback.get("message", {})
    else:
        message = update.get("message", {})
        command = message.get("text", "").split(maxsplit=1)
        if not command or command[0].partition("@")[0] != "/start":
            return

    chat = message.get("chat", {})
    if chat.get("type") != "private":
        return

    chat_id = chat["id"]
    user = callback["from"] if callback else message["from"]
    callback_id = callback["id"] if callback else None
    try:
        subscribed = None
        if channel_id:
            member = telegram("getChatMember", {"chat_id": channel_id, "user_id": user["id"]})
            subscribed = member["status"] in MEMBER_STATUSES or member.get("is_member", False)

        if not callback:
            show_checklist_prompt(chat_id, subscribed, channel_url)
            return
        if action == CHECK_SUBSCRIPTION and subscribed is False:
            answer_callback(callback_id, text="Подписка пока не найдена")
            return

        answer_callback(callback_id)
        callback_id = None
        if action == CLAIM_CHECKLIST and subscribed is not False:
            send_material(chat_id, link, file_path)
        else:
            show_checklist_prompt(chat_id, subscribed, channel_url, message_id=message["message_id"])
    except (OSError, TelegramError) as error:
        print(f"Ошибка обработки запроса: {error}", flush=True)
        error_text = "Сейчас не удалось обработать запрос. Попробуй ещё раз через /start."
        if callback_id is not None:
            answer_callback(callback_id, text=error_text)
        else:
            send_message(chat_id, error_text)


def main():
    link, file_path, channel_id, channel_url = read_settings()
    bot = telegram("getMe")
    if channel_id:
        member = telegram("getChatMember", {"chat_id": channel_id, "user_id": bot["id"]})
        if member["status"] not in {"administrator", "creator"}:
            raise ValueError("Добавьте бота в администраторы канала из CHANNEL_ID.")
    print(f"Бот @{bot['username']} запущен. Для остановки нажмите Ctrl+C.", flush=True)

    offset = 0
    while True:
        try:
            updates = telegram("getUpdates", {
                "offset": offset,
                "timeout": 30,
                "allowed_updates": ["message", "callback_query"],
            })
        except TelegramError as error:
            if error.code == 409:
                raise ValueError(
                    "Telegram не даёт получать сообщения. "
                    "Проверьте, запущена ли другая копия бота или настроен webhook."
                ) from None
            if error.code == 401:
                raise
            print(f"{error}. Повторяю подключение.", flush=True)
            time.sleep(max(3, error.retry_after))
            continue

        for update in updates:
            offset = update["update_id"] + 1
            try:
                handle_update(update, link, file_path, channel_id, channel_url)
            except TelegramError as error:
                print(f"Ошибка обработки запроса: {error}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Бот остановлен.")
    except (ValueError, OSError, TelegramError) as error:
        raise SystemExit(f"Ошибка: {error}") from None
