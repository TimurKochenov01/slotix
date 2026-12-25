import asyncio
import os
import logging
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.client.session.aiohttp import AiohttpSession
load_dotenv()
logging.basicConfig(level=logging.INFO)
dp = Dispatcher()

@dp.message(CommandStart())
async def start(message: Message):
    url = os.getenv('MINI_APP_URL', '')
    if not url.startswith('https://'):
        await message.answer('Slotix — онлайн-запись.\nМини-приложение пока настраивается.')
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Открыть Slotix', web_app=WebAppInfo(url=url))]])
    await message.answer('Добро пожаловать в Slotix!', reply_markup=keyboard)

@dp.message(F.text, F.chat.type == 'private')
async def ai_message(message: Message):
    from asgiref.sync import sync_to_async
    def run():
        from core.models import Business
        from core.ai_assistant import ask
        qs=Business.objects.filter(owner__username=f'tg_{message.from_user.id}',setup_completed=True)
        businesses=list(qs[:2])
        if not businesses: return 'Сначала создайте CRM через /start.'
        if len(businesses)>1: return 'У вас несколько CRM. Откройте нужную CRM и используйте чат Slotix AI внутри неё.'
        from django.core.cache import cache
        b=businesses[0]
        key=f'ai-telegram-history:{b.owner_id}:{b.pk}'
        history=cache.get(key,[])
        reply=ask(b,message.text,history)
        cache.set(key,(history+[{'role':'user','text':message.text},{'role':'assistant','text':reply}])[-20:],3600)
        return reply
    await message.answer((await sync_to_async(run)())[:4000])

async def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
    import django
    django.setup()
    session = AiohttpSession(proxy=os.getenv('BOT_PROXY') or None)
    async with Bot(token=os.environ['BOT_TOKEN'], session=session) as bot:
        await dp.start_polling(bot)
if __name__ == '__main__':
    asyncio.run(main())
