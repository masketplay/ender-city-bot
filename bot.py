import asyncio
import json
import os
import time
import aiohttp
from aiohttp import web
from bs4 import BeautifulSoup
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from openai import OpenAI

SITE_URLS = [
    "https://emergencyhamburgendercity.tilda.ws/",
    "https://sites.google.com/view/pravila-ender-city-eh/full-page-embed",
    "https://sites.google.com/view/emergencyhamburgrpportal/full-page-embed",
]

MAIN_CHAT_URL = "https://t.me/L_ender_emergency_hamburg_chat"
SUPPORT_URL = "https://t.me/ender_city_help"
SERVER_CODE = "rvf5n5h3"

# Пароли читаются из переменных окружения Render или используются значения по умолчанию
# В HTML мини-приложения пароли НЕ передаются — проверка идет только на сервере!
MINIAPP_LOGIN_PASSCODE = os.getenv("MINIAPP_LOGIN_PASSCODE", "68426842")
MINIAPP_SETTINGS_PASSCODE = os.getenv("MINIAPP_SETTINGS_PASSCODE", "6842mask")

DATA_FILE = "bot_data.json"
WEBAPP_PATH = "/miniapp"
MONTH_SECONDS = 30 * 24 * 3600
WEEK_SECONDS = 7 * 24 * 3600

BOT_TOKEN = os.getenv("BOT_TOKEN")
AI_API_KEY = os.getenv("AI_API_KEY")
PUBLIC_BASE_URL = (
    os.getenv("RENDER_EXTERNAL_URL")
    or os.getenv("PUBLIC_URL")
    or "https://ender-city-bot.onrender.com"
)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

ai_client = OpenAI(
    api_key=AI_API_KEY,
    base_url="https://openrouter.ai/api/v1",
)
MODEL_NAME = "openrouter/free"

SITE_KNOWLEDGE = ""

DEFAULT_FIELDS = [
    {
        "id": "passport_id",
        "label": "Код игрового паспорта",
        "placeholder": "EH-2026-972606",
        "required": True,
    },
    {
        "id": "game_name",
        "label": "Игровое имя игрока",
        "placeholder": "Например: Alex_Miller",
        "required": True,
    },
    {
        "id": "target_handle",
        "label": "Тег или ID игрока (@username)",
        "placeholder": "@username",
        "required": False,
    },
]

DEFAULT_SETTINGS = {
    "title": "Портал регистрации и паспорта",
    "subtitle": "Только для администраторов группы «Эндер Сити»",
    "bg_color": "#0b1020",
    "card_color": "#121a33",
    "accent_color": "#3b82f6",
    "fields": DEFAULT_FIELDS,
}


def load_store() -> dict:
    default_data = {
        "profiles": {},
        "violations": {},
        "restrictions": {},
        "settings": DEFAULT_SETTINGS.copy(),
    }
    if not os.path.exists(DATA_FILE):
        return default_data
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in default_data.items():
            if k not in data:
                data[k] = v
        if "fields" not in data["settings"] or not isinstance(data["settings"]["fields"], list):
            data["settings"]["fields"] = DEFAULT_FIELDS.copy()
        return data
    except Exception as e:
        print(f"Ошибка загрузки {DATA_FILE}: {e}")
        return default_data


def save_store(data: dict) -> None:
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения {DATA_FILE}: {e}")


STORE = load_store()


async def is_group_admin(chat_id: int, user_id: int | None) -> bool:
    if user_id is None:
        return False
    try:
        member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
        return member.status in ("administrator", "creator")
    except Exception as e:
        print(f"Ошибка проверки админа в {chat_id}: {e}")
        return False


def format_handle(user: types.User | None, fallback_id: str | None = None) -> str:
    if user and user.username:
        return f"@{user.username}"
    if user and user.full_name:
        return user.full_name
    return f"id:{fallback_id}" if fallback_id else "@unknown"


def get_active_restriction(user_key: str) -> int | None:
    now = int(time.time())
    until = STORE.get("restrictions", {}).get(str(user_key))
    if until and int(until) > now:
        return int(until)
    if until:
        STORE["restrictions"].pop(str(user_key), None)
        save_store(STORE)
    return None


def set_week_restriction(user_key: str) -> int:
    until = int(time.time()) + WEEK_SECONDS
    STORE.setdefault("restrictions", {})[str(user_key)] = until
    save_store(STORE)
    return until


def recent_violations_count(user_key: str) -> int:
    cutoff = int(time.time()) - MONTH_SECONDS
    items = STORE.get("violations", {}).get(str(user_key), [])
    valid = [x for x in items if int(x.get("ts", 0)) >= cutoff]
    STORE.setdefault("violations", {})[str(user_key)] = valid
    return len(valid)


def add_violation(user_key: str, handle: str, code: str, message_text: str) -> tuple[int, int | None]:
    now = int(time.time())
    items = STORE.setdefault("violations", {}).setdefault(str(user_key), [])
    items.append({
        "ts": now,
        "handle": handle,
        "code": code,
        "message": message_text,
    })
    count = recent_violations_count(user_key)
    restricted_until = None
    if count >= 10:
        restricted_until = set_week_restriction(user_key)
    save_store(STORE)
    return count, restricted_until


def get_webapp_url() -> str:
    base = PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{WEBAPP_PATH}"


def get_main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="Старт"),
                KeyboardButton(text="Перезагрузить"),
            ],
            [
                KeyboardButton(text="Написать в поддержку"),
                KeyboardButton(text="Перейти в главный чат"),
            ],
            [
                KeyboardButton(
                    text="Мини-приложение (только админам)",
                    web_app=WebAppInfo(url=get_webapp_url()),
                ),
            ],
        ],
        resize_keyboard=True,
    )


def get_group_miniapp_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔒 Открыть мини-приложение (только для админов группы)",
                    web_app=WebAppInfo(url=get_webapp_url()),
                )
            ]
        ]
    )


def get_private_quick_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=f"Код сервера: {SERVER_CODE}", callback_data="quick_server_code"),
                InlineKeyboardButton(text="Правила сервера", callback_data="quick_rules"),
            ],
            [
                InlineKeyboardButton(text="Регистрация на портале", callback_data="quick_portal"),
                InlineKeyboardButton(text="Помощь по игре", callback_data="quick_gameplay"),
            ],
            [
                InlineKeyboardButton(text="Главный чат", url=MAIN_CHAT_URL),
                InlineKeyboardButton(text="Поддержка", url=SUPPORT_URL),
            ],
        ]
    )


async def load_website_data():
    global SITE_KNOWLEDGE
    texts = []
    async with aiohttp.ClientSession() as session:
        for url in SITE_URLS:
            try:
                async with session.get(url, timeout=15) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        soup = BeautifulSoup(html, "html.parser")
                        for tag in soup(["script", "style", "nav", "footer"]):
                            tag.decompose()
                        clean_text = " ".join(soup.get_text().split())
                        texts.append(f"--- Страница {url} ---\n{clean_text[:12000]}")
            except Exception as e:
                print(f"Не удалось прочитать {url}: {e}")
    SITE_KNOWLEDGE = "\n\n".join(texts)
    print("Данные с сайта загружены!")


async def ask_ai(prompt_text: str) -> str:
    system_prompt = (
        "Ты — дружелюбный помощник и собеседник игрового сервера «Эндер Сити» по игре Emergency Hamburg. "
        "С тобой можно просто общаться как с другом: на «привет» отвечай приветом, на «как дела» — отвечай дружелюбно и поддерживай разговор. "
        "Если задают вопрос о сервере или правилах — отвечай просто, коротко, понятно и без сложных терминов. "
        f"Код сервера: {SERVER_CODE}. "
        "В первую очередь используй информацию с нашего сайта ниже. "
        "Если на сайте ответа нет, но вопрос касается самой игры Emergency Hamburg — ответь по общим знаниям об игре.\n\n"
        f"ИНФОРМАЦИЯ С САЙТА:\n{SITE_KNOWLEDGE}"
    )
    response = ai_client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt_text},
        ],
    )
    return response.choices[0].message.content


def find_profile_by_query(query: str) -> tuple[str | None, dict | None]:
    q = query.strip().lstrip("@").lower()
    if not q:
        return None, None
    profiles = STORE.get("profiles", {})
    if q in profiles:
        return q, profiles[q]
    for uid, prof in profiles.items():
        fields = prof.get("fields", {})
        if str(prof.get("passport_id", "")).lower() == q or str(fields.get("passport_id", "")).lower() == q:
            return uid, prof
        if str(prof.get("username", "")).lstrip("@").lower() == q or str(fields.get("target_handle", "")).lstrip("@").lower() == q:
            return uid, prof
        if str(prof.get("game_name", "")).lower() == q or str(fields.get("game_name", "")).lower() == q:
            return uid, prof
    return None, None


@dp.message(Command("miniapp"))
async def cmd_miniapp(message: types.Message):
    if message.chat.type in ("group", "supergroup"):
        if not await is_group_admin(message.chat.id, message.from_user.id if message.from_user else None):
            await message.answer("Мини-приложение доступно только для админов группы.")
            return
        await message.answer(
            "Панель администратора «Эндер Сити»:",
            reply_markup=get_group_miniapp_keyboard(),
        )
        return
    await message.answer(
        "Мини-приложение (доступно только для админов группы по паролю):",
        reply_markup=get_group_miniapp_keyboard(),
    )


@dp.message(Command("info"))
async def cmd_info(message: types.Message):
    if not message.from_user:
        return
    if message.chat.type in ("group", "supergroup"):
        if not await is_group_admin(message.chat.id, message.from_user.id):
            await message.answer("Команда /info доступна только админам группы.")
            return

    query = ""
    if message.text:
        parts = message.text.strip().split(maxsplit=1)
        if len(parts) > 1:
            query = parts[1].strip()

    if not query and message.reply_to_message and message.reply_to_message.from_user:
        query = str(message.reply_to_message.from_user.id)

    if not query and message.chat.type == "private":
        query = str(message.from_user.id)

    uid, prof = find_profile_by_query(query)
    if not prof:
        await message.answer("Запись не найдена. Укажите паспорт (EH-2026-972606), @username, ID или ответьте на сообщение игрока.")
        return

    v_count = recent_violations_count(uid)
    until = get_active_restriction(uid)
    status_text = "Ограничение на 7 дней" if until else "Активен"

    lines = []
    fields_def = STORE.get("settings", {}).get("fields", DEFAULT_FIELDS)
    saved_fields = prof.get("fields", {})
    if saved_fields:
        for fd in fields_def:
            fid = fd["id"]
            if fid in saved_fields:
                lines.append(f"{fd['label']}: {saved_fields[fid]}")
    else:
        lines.append(f"Игровой ник: {prof.get('game_name', '-')}")
        lines.append(f"Паспорт: {prof.get('passport_id', '-')}")
        lines.append(f"Пользователь: {prof.get('username', '-')}")

    lines.append(f"Нарушений за месяц: {v_count}/10")
    lines.append(f"Статус: {status_text}")
    await message.answer("\n".join(lines))


@dp.message(CommandStart())
@dp.message(F.text.in_(["Старт", "Перезагрузить"]))
async def cmd_start(message: types.Message):
    is_reload = bool(message.text and message.text.strip() == "Перезагрузить")
    if is_reload:
        await load_website_data()
    text = (
        "Привет! Я ИИ-помощник сервера «Эндер Сити» по Emergency Hamburg.\n"
        f"Код сервера: {SERVER_CODE}\n"
        "Со мной можно просто пообщаться как с другом или спросить о правилах, регистрации и игре."
    )
    if is_reload:
        text = "Данные обновлены.\n" + text

    if message.chat.type in ("group", "supergroup"):
        await message.answer(text, reply_markup=get_group_miniapp_keyboard())
        return

    await message.answer(text, reply_markup=get_private_quick_keyboard())
    await message.answer("Меню управления:", reply_markup=get_main_menu_keyboard())


@dp.message(F.text == "Написать в поддержку")
async def btn_support(message: types.Message):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Открыть поддержку", url=SUPPORT_URL)]]
    )
    await message.answer("Связь с поддержкой сервера «Эндер Сити»:", reply_markup=kb)


@dp.message(F.text == "Перейти в главный чат")
async def btn_main_chat(message: types.Message):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Перейти в главный чат", url=MAIN_CHAT_URL)]]
    )
    await message.answer("Главный чат сервера «Эндер Сити»:", reply_markup=kb)


@dp.callback_query(F.data.startswith("quick_"))
async def handle_quick_callbacks(callback: types.CallbackQuery):
    if not callback.message:
        return
    action = callback.data
    if action == "quick_server_code":
        await callback.message.answer(f"Код сервера «Эндер Сити»: {SERVER_CODE}")
    elif action == "quick_rules":
        await process_ai_question(callback.message, "Расскажи кратко основные правила сервера Эндер Сити.")
    elif action == "quick_portal":
        await process_ai_question(callback.message, "Как пройти регистрацию на портале сервера Эндер Сити?")
    elif action == "quick_gameplay":
        await process_ai_question(callback.message, "Дай краткие советы новичкам по игре Emergency Hamburg.")
    await callback.answer()


async def process_ai_question(message: types.Message, question: str):
    await message.chat.do("typing")
    try:
        answer = await ask_ai(question)
        await message.answer(answer)
    except Exception as e:
        print(f"Ошибка ИИ: {e}")
        await message.answer("Извини, сейчас немного завис. Попробуй спросить чуть позже!")


@dp.message()
async def answer_question(message: types.Message):
    if not message.text or not message.from_user:
        return

    text = message.text.strip()
    sender_key = str(message.from_user.id)
    if get_active_restriction(sender_key):
        if message.chat.type == "private":
            await message.answer("У вас действует ограничение на 7 дней за нарушения.")
        return

    if message.chat.type in ("group", "supergroup"):
        if text == "18!":
            if not await is_group_admin(message.chat.id, message.from_user.id):
                await message.answer("Команду 18! могут использовать только админы группы.")
                return
            if not message.reply_to_message:
                await message.answer("Ответьте командой 18! на сообщение нарушителя.")
                return
            target_user = message.reply_to_message.from_user
            target_key = str(target_user.id) if target_user else "unknown"
            target_handle = format_handle(target_user, target_key)
            violated_msg = message.reply_to_message.text or message.reply_to_message.caption or "[медиа/сообщение]"
            count, restricted_until = add_violation(target_key, target_handle, "18!", violated_msg)
            log_line = f"пользователь {target_handle} нарушил код 18! — «{violated_msg}» (нарушений за месяц: {count}/10)"
            if restricted_until:
                log_line += "\nНазначено ограничение на 7 дней."
            await message.answer(log_line)
            return

        if text.lower().startswith("ban!"):
            if not await is_group_admin(message.chat.id, message.from_user.id):
                await message.answer("Команду ban! могут использовать только админы группы.")
                return
            target_user = message.reply_to_message.from_user if message.reply_to_message else None
            if not target_user:
                await message.answer("Ответьте командой ban! на сообщение участника.")
                return
            try:
                await bot.ban_chat_member(chat_id=message.chat.id, user_id=target_user.id)
                await message.answer(
                    f"Участник {format_handle(target_user, str(target_user.id))} исключён. "
                    "Возврат возможен только с разрешения администратора."
                )
            except Exception as e:
                print(f"Ошибка ban!: {e}")
                await message.answer("Не удалось исключить участника. Проверьте права бота в группе.")
            return

        bot_info = await bot.get_me()
        mention = f"@{bot_info.username.lower()}" if bot_info.username else ""
        is_mentioned = bool(mention and mention in text.lower())
        is_reply_to_bot = bool(
            message.reply_to_message
            and message.reply_to_message.from_user
            and message.reply_to_message.from_user.id == bot_info.id
        )
        if not (is_mentioned or is_reply_to_bot):
            return

        clean_q = text.replace(f"@{bot_info.username}", "").strip() if bot_info.username else text
        await process_ai_question(message, clean_q or text)
        return

    await process_ai_question(message, text)


# --- API для мини-приложения (все пароли проверяются только на сервере!) ---

async def api_miniapp_config(request: web.Request):
    return web.json_response({"settings": STORE.get("settings", DEFAULT_SETTINGS)})


async def api_miniapp_auth(request: web.Request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    passcode = str(data.get("passcode", "")).strip()
    if passcode != MINIAPP_LOGIN_PASSCODE:
        return web.json_response({"ok": False, "error": "Неверный пароль. Доступ только для админов группы."}, status=403)
    return web.json_response({"ok": True, "settings": STORE.get("settings", DEFAULT_SETTINGS)})


async def api_miniapp_settings_auth(request: web.Request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
    passcode = str(data.get("passcode", "")).strip()
    if passcode != MINIAPP_SETTINGS_PASSCODE:
        return web.json_response({"ok": False, "error": "Неверный пароль настроек."}, status=403)
    return web.json_response({"ok": True, "settings": STORE.get("settings", DEFAULT_SETTINGS)})


async def api_miniapp_save_profile(request: web.Request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)

    if str(data.get("passcode", "")).strip() != MINIAPP_LOGIN_PASSCODE:
        return web.json_response({"ok": False, "error": "Неверный пароль доступа."}, status=403)

    fields_data = data.get("fields", {})
    if not isinstance(fields_data, dict):
        return web.json_response({"ok": False, "error": "Ошибка полей формы."}, status=400)

    target_handle = str(fields_data.get("target_handle", "")).strip()
    passport_id = str(fields_data.get("passport_id", "")).strip()
    game_name = str(fields_data.get("game_name", "")).strip()

    record_key = (
        target_handle.lstrip("@").lower()
        if target_handle
        else (passport_id.lower() if passport_id else f"rec_{int(time.time())}")
    )

    STORE.setdefault("profiles", {})[record_key] = {
        "passport_id": passport_id,
        "game_name": game_name,
        "username": target_handle or "-",
        "fields": {k: str(v).strip() for k, v in fields_data.items()},
        "updated_at": int(time.time()),
    }
    save_store(STORE)
    return web.json_response({"ok": True, "message": "Запись успешно сохранена!"})


async def api_miniapp_save_settings(request: web.Request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)

    if str(data.get("settings_passcode", "")).strip() != MINIAPP_SETTINGS_PASSCODE:
        return web.json_response({"ok": False, "error": "Неверный пароль настроек."}, status=403)

    new_settings = data.get("settings", {})
    if not isinstance(new_settings, dict):
        return web.json_response({"ok": False, "error": "Некорректные настройки."}, status=400)

    current = STORE.setdefault("settings", DEFAULT_SETTINGS.copy())
    for key in ("title", "subtitle", "bg_color", "card_color", "accent_color"):
        if key in new_settings and isinstance(new_settings[key], str):
            current[key] = new_settings[key].strip()

    if "fields" in new_settings and isinstance(new_settings["fields"], list):
        clean_fields = []
        for f in new_settings["fields"]:
            if not isinstance(f, dict):
                continue
            fid = str(f.get("id", "")).strip() or f"field_{int(time.time() * 1000)}"
            flabel = str(f.get("label", "")).strip()
            if not flabel:
                continue
            clean_fields.append({
                "id": fid,
                "label": flabel,
                "placeholder": str(f.get("placeholder", "")).strip(),
                "required": bool(f.get("required", False)),
            })
        if clean_fields:
            current["fields"] = clean_fields

    save_store(STORE)
    return web.json_response({"ok": True, "settings": current})


MINIAPP_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Эндер Сити — Мини-приложение</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    :root {
      --bg: #0b1020;
      --card: #121a33;
      --accent: #3b82f6;
      --text: #f8fafc;
      --muted: #94a3b8;
      --border: rgba(148, 163, 184, 0.24);
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; padding: 14px; background: var(--bg); color: var(--text); min-height: 100vh; }
    .topbar {
      display: flex; justify-content: space-between; align-items: center;
      margin-bottom: 12px; gap: 8px;
    }
    .topbar h1 { margin: 0; font-size: 18px; }
    .icon-btn {
      width: 36px; height: 36px; border-radius: 10px; border: 1px solid var(--border);
      background: var(--card); color: var(--text); font-size: 18px; cursor: pointer;
    }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; padding: 16px; margin-bottom: 12px;
    }
    .muted { color: var(--muted); font-size: 13px; margin: 0 0 12px; }
    label { display: block; font-size: 12px; color: var(--muted); margin: 10px 0 4px; }
    input[type="text"], input[type="password"] {
      width: 100%; padding: 10px 12px; border-radius: 10px;
      border: 1px solid var(--border); background: rgba(0,0,0,0.28);
      color: var(--text); font-size: 14px;
    }
    input[type="color"] {
      width: 100%; height: 38px; border: 1px solid var(--border);
      border-radius: 8px; background: transparent; cursor: pointer;
    }
    .btn {
      width: 100%; padding: 11px 14px; border: none; border-radius: 10px;
      background: var(--accent); color: #fff; font-size: 14px; font-weight: 600;
      cursor: pointer; margin-top: 12px;
    }
    .btn-secondary {
      background: rgba(148,163,184,0.18); border: 1px solid var(--border);
    }
    .btn-danger { background: #dc2626; margin-top: 6px; padding: 8px; font-size: 12px; }
    .err { color: #f87171; font-size: 12px; margin-top: 8px; min-height: 16px; }
    .ok { color: #4ade80; font-size: 12px; margin-top: 8px; min-height: 16px; }
    .hidden { display: none !important; }
    .field-row {
      border: 1px solid var(--border); border-radius: 10px; padding: 10px; margin-top: 8px;
    }
    .row-grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; }
  </style>
</head>
<body>
  <div class="topbar">
    <h1 id="appTitle">Портал регистрации</h1>
    <div style="display:flex; gap:6px;">
      <button class="icon-btn hidden" id="openSettingsBtn" title="Настройки">⚙️</button>
      <button class="icon-btn" id="closeAppBtn" title="Закрыть">✕</button>
    </div>
  </div>

  <!-- Экран входа -->
  <div class="card" id="loginScreen">
    <p class="muted" id="appSubtitle">Только для администраторов группы «Эндер Сити»</p>
    <label for="loginPass">Пароль для входа</label>
    <input id="loginPass" type="password" placeholder="Введите пароль" />
    <div class="err" id="loginErr"></div>
    <button class="btn" id="loginBtn">Войти</button>
  </div>

  <!-- Основная форма для админов -->
  <div class="card hidden" id="mainScreen">
    <p class="muted">Заполните поля для сохранения игрока (просмотр через /info):</p>
    <form id="profileForm">
      <div id="dynamicFields"></div>
      <div class="err" id="saveErr"></div>
      <div class="ok" id="saveOk"></div>
      <button class="btn" type="submit">Сохранить запись</button>
    </form>
  </div>

  <!-- Вход в настройки -->
  <div class="card hidden" id="settingsLoginScreen">
    <p class="muted">Введите пароль настроек мини-приложения:</p>
    <input id="settingsPass" type="password" placeholder="Пароль настроек" />
    <div class="err" id="settingsLoginErr"></div>
    <button class="btn" id="settingsLoginBtn">Открыть настройки</button>
    <button class="btn btn-secondary" id="backFromSettingsLoginBtn">Назад</button>
  </div>

  <!-- Панель настроек -->
  <div class="card hidden" id="settingsScreen">
    <label>Заголовок</label>
    <input id="setTitle" type="text" />
    <label>Подзаголовок</label>
    <input id="setSubtitle" type="text" />
    <div class="row-grid">
      <div>
        <label>Фон</label>
        <input id="setBg" type="color" />
      </div>
      <div>
        <label>Карточка</label>
        <input id="setCard" type="color" />
      </div>
      <div>
        <label>Кнопки</label>
        <input id="setAccent" type="color" />
      </div>
    </div>

    <label style="margin-top:14px;">Поля формы (можно изменять, удалять и добавлять):</label>
    <div id="settingsFieldsList"></div>
    <button class="btn btn-secondary" id="addFieldBtn" type="button">+ Добавить строку</button>

    <div class="err" id="settingsErr"></div>
    <div class="ok" id="settingsOk"></div>
    <button class="btn" id="saveSettingsBtn" type="button">Сохранить настройки</button>
    <button class="btn btn-secondary" id="backToMainBtn" type="button">Назад к форме</button>
  </div>

  <script>
    const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
    if (tg) { tg.ready(); tg.expand(); }

    let loginPasscode = "";
    let settingsPasscode = "";
    let currentSettings = null;

    function applyTheme(s) {
      if (!s) return;
      document.documentElement.style.setProperty("--bg", s.bg_color || "#0b1020");
      document.documentElement.style.setProperty("--card", s.card_color || "#121a33");
      document.documentElement.style.setProperty("--accent", s.accent_color || "#3b82f6");
      document.getElementById("appTitle").textContent = s.title || "Портал регистрации";
      document.getElementById("appSubtitle").textContent = s.subtitle || "Только для администраторов группы";
    }

    function showOnly(id) {
      ["loginScreen", "mainScreen", "settingsLoginScreen", "settingsScreen"].forEach(x => {
        document.getElementById(x).classList.toggle("hidden", x !== id);
      });
    }

    function renderProfileFields() {
      const container = document.getElementById("dynamicFields");
      container.innerHTML = "";
      (currentSettings.fields || []).forEach(f => {
        const lbl = document.createElement("label");
        lbl.textContent = f.label + (f.required ? " *" : "");
        const inp = document.createElement("input");
        inp.type = "text";
        inp.name = f.id;
        inp.placeholder = f.placeholder || "";
        inp.required = !!f.required;
        container.appendChild(lbl);
        container.appendChild(inp);
      });
    }

    function renderSettingsFields() {
      const container = document.getElementById("settingsFieldsList");
      container.innerHTML = "";
      (currentSettings.fields || []).forEach((f, idx) => {
        const row = document.createElement("div");
        row.className = "field-row";
        row.innerHTML = `
          <label>Название поля</label>
          <input type="text" data-idx="${idx}" data-k="label" value="${(f.label || "").replace(/"/g, '&quot;')}" />
          <label>Подсказка (placeholder)</label>
          <input type="text" data-idx="${idx}" data-k="placeholder" value="${(f.placeholder || "").replace(/"/g, '&quot;')}" />
          <button class="btn btn-danger" type="button" data-del="${idx}">Удалить строку</button>
        `;
        container.appendChild(row);
      });
      container.querySelectorAll("input[data-idx]").forEach(inp => {
        inp.addEventListener("input", () => {
          const i = Number(inp.dataset.idx);
          currentSettings.fields[i][inp.dataset.k] = inp.value;
        });
      });
      container.querySelectorAll("button[data-del]").forEach(btn => {
        btn.addEventListener("click", () => {
          const i = Number(btn.dataset.del);
          currentSettings.fields.splice(i, 1);
          renderSettingsFields();
        });
      });
    }

    document.getElementById("closeAppBtn").addEventListener("click", () => {
      if (tg) tg.close();
      else window.close();
    });

    fetch("/api/miniapp/config").then(r => r.json()).then(d => {
      if (d.settings) {
        currentSettings = d.settings;
        applyTheme(currentSettings);
      }
    }).catch(() => {});

    document.getElementById("loginBtn").addEventListener("click", async () => {
      const pass = document.getElementById("loginPass").value.trim();
      const err = document.getElementById("loginErr");
      err.textContent = "";
      const res = await fetch("/api/miniapp/auth", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({passcode: pass})
      });
      const data = await res.json();
      if (!data.ok) { err.textContent = data.error || "Ошибка входа"; return; }
      loginPasscode = pass;
      currentSettings = data.settings;
      applyTheme(currentSettings);
      renderProfileFields();
      document.getElementById("openSettingsBtn").classList.remove("hidden");
      showOnly("mainScreen");
    });

    document.getElementById("profileForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const err = document.getElementById("saveErr");
      const ok = document.getElementById("saveOk");
      err.textContent = ""; ok.textContent = "";
      const fields = {};
      new FormData(e.target).forEach((v, k) => { fields[k] = v; });
      const res = await fetch("/api/miniapp/save_profile", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({passcode: loginPasscode, fields})
      });
      const data = await res.json();
      if (!data.ok) { err.textContent = data.error || "Ошибка сохранения"; return; }
      ok.textContent = data.message || "Сохранено!";
      e.target.reset();
    });

    document.getElementById("openSettingsBtn").addEventListener("click", () => {
      document.getElementById("settingsLoginErr").textContent = "";
      showOnly("settingsLoginScreen");
    });

    document.getElementById("backFromSettingsLoginBtn").addEventListener("click", () => showOnly("mainScreen"));
    document.getElementById("backToMainBtn").addEventListener("click", () => { renderProfileFields(); showOnly("mainScreen"); });

    document.getElementById("settingsLoginBtn").addEventListener("click", async () => {
      const pass = document.getElementById("settingsPass").value.trim();
      const err = document.getElementById("settingsLoginErr");
      err.textContent = "";
      const res = await fetch("/api/miniapp/settings_auth", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({passcode: pass})
      });
      const data = await res.json();
      if (!data.ok) { err.textContent = data.error || "Неверный пароль"; return; }
      settingsPasscode = pass;
      currentSettings = data.settings;
      document.getElementById("setTitle").value = currentSettings.title || "";
      document.getElementById("setSubtitle").value = currentSettings.subtitle || "";
      document.getElementById("setBg").value = currentSettings.bg_color || "#0b1020";
      document.getElementById("setCard").value = currentSettings.card_color || "#121a33";
      document.getElementById("setAccent").value = currentSettings.accent_color || "#3b82f6";
      renderSettingsFields();
      showOnly("settingsScreen");
    });

    document.getElementById("addFieldBtn").addEventListener("click", () => {
      currentSettings.fields.push({
        id: "field_" + Date.now(),
        label: "Новое поле",
        placeholder: "",
        required: false
      });
      renderSettingsFields();
    });

    document.getElementById("saveSettingsBtn").addEventListener("click", async () => {
      const err = document.getElementById("settingsErr");
      const ok = document.getElementById("settingsOk");
      err.textContent = ""; ok.textContent = "";
      currentSettings.title = document.getElementById("setTitle").value.trim();
      currentSettings.subtitle = document.getElementById("setSubtitle").value.trim();
      currentSettings.bg_color = document.getElementById("setBg").value;
      currentSettings.card_color = document.getElementById("setCard").value;
      currentSettings.accent_color = document.getElementById("setAccent").value;
      const res = await fetch("/api/miniapp/save_settings", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({settings_passcode: settingsPasscode, settings: currentSettings})
      });
      const data = await res.json();
      if (!data.ok) { err.textContent = data.error || "Ошибка сохранения настроек"; return; }
      currentSettings = data.settings;
      applyTheme(currentSettings);
      renderProfileFields();
      ok.textContent = "Настройки сохранены!";
    });
  </script>
</body>
</html>
"""


async def handle_health(request):
    return web.Response(text="Bot is running!")


async def handle_miniapp(request):
    return web.Response(text=MINIAPP_HTML, content_type="text/html")


async def main():
    await load_website_data()
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Админ-панель", web_app=WebAppInfo(url=get_webapp_url()))
        )
    except Exception as e:
        print(f"Не удалось установить кнопку меню: {e}")

    app = web.Application()
    app.router.add_get("/", handle_health)
    app.router.add_get(WEBAPP_PATH, handle_miniapp)
    app.router.add_get("/api/miniapp/config", api_miniapp_config)
    app.router.add_post("/api/miniapp/auth", api_miniapp_auth)
    app.router.add_post("/api/miniapp/settings_auth", api_miniapp_settings_auth)
    app.router.add_post("/api/miniapp/save_profile", api_miniapp_save_profile)
    app.router.add_post("/api/miniapp/save_settings", api_miniapp_save_settings)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
