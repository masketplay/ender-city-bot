import asyncio
import os
import aiohttp
from aiohttp import web
from bs4 import BeautifulSoup
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from openai import OpenAI

SITE_URLS = [
    "https://emergencyhamburgendercity.tilda.ws/",
    "https://sites.google.com/view/pravila-ender-city-eh/full-page-embed",
     "https://sites.google.com/view/emergencyhamburgrpportal/full-page-embed",
]

BOT_TOKEN = os.getenv("BOT_TOKEN")
AI_API_KEY = os.getenv("AI_API_KEY")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

ai_client = OpenAI(
    api_key=AI_API_KEY,
    base_url="https://api.groq.com/openai/v1",
)
MODEL_NAME = "llama-3.3-70b-versatile"

SITE_KNOWLEDGE = ""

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

@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await message.answer(
        "Привет! Я ИИ-помощник сервера Эндер Сити. "
        "Спроси меня о правилах, регистрации на сайте, главном информационном сайте или самой игре."
    )

@dp.message()
async def answer_question(message: types.Message):
    if not message.text:
        return

    await message.chat.do("typing")

    system_prompt = (
        "Ты — дружелюбный помощник игрового сервера «Эндер Сити». "
        "Отвечай игрокам просто, коротко, понятно и без сложных терминов. "
        "В первую очередь используй информацию с нашего сайта ниже. "
        "Если на сайте ответа нет, но вопрос касается самой игры — ответь по общим знаниям об игре. "
        "Если вопрос вообще не про сервер и не про игру — вежливо скажи, что помогаешь только по серверу.\n\n"
        f"ИНФОРМАЦИЯ С САЙТА:\n{SITE_KNOWLEDGE}"
    )

    try:
        response = ai_client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message.text},
            ],
        )
        await message.answer(response.choices[0].message.content)
    except Exception as e:
        print(f"Ошибка ИИ: {e}")
        await message.answer("Извини, сейчас немного завис. Попробуй спросить чуть позже!")

async def handle_health(request):
    return web.Response(text="Bot is running!")

async def main():
    await load_website_data()
    app = web.Application()
    app.router.add_get("/", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
