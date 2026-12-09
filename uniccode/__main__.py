"""Ishga tushirish: python -m uniccode"""
import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo
from aiohttp import web

from uniccode import dept
from uniccode.access import Access
from uniccode.ai import AI
from uniccode.bot import build_dispatcher, onec_sync_forever
from uniccode.config import unic_settings as cfg
from uniccode.db import init_db, make_engine, make_sessionmaker
from uniccode.events import DBLogHandler
from uniccode.miniapp import MiniApp
from uniccode.notify import Notifier
from uniccode.panel import Panel
from uniccode.sheets_sync import SheetSync

log = logging.getLogger("uniccode")


async def every(seconds: float, fn, name: str, first_delay: float = 5) -> None:
    await asyncio.sleep(first_delay)
    while True:
        try:
            await fn()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("%s xatosi: %s", name, e)
        await asyncio.sleep(seconds)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not cfg.UNIC_BOT_TOKEN:
        raise SystemExit("UNIC_BOT_TOKEN .env da berilmagan")
    engine = make_engine(cfg.database_url)
    await init_db(engine)
    sm = make_sessionmaker(engine)

    loghandler = DBLogHandler(sm)
    logging.getLogger("uniccode").addHandler(loghandler)
    logging.getLogger("aiogram").addHandler(loghandler)
    tasks = [loghandler.start()]

    access = Access(sm, cfg)
    await access.refresh()
    ai = AI(cfg)
    sync = SheetSync(sm, cfg) if cfg.gsheet_enabled else None
    bot = Bot(cfg.UNIC_BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    async def send(chat_id: int, text: str) -> None:
        await bot.send_message(chat_id, text, parse_mode=None, disable_web_page_preview=True)

    async def send_app(chat_id: int, text: str, url: str | None = None) -> None:
        """Mini App xabarlari (vipusk partiyasi): url bo'lsa - shu partiyani ochadigan tugma bilan."""
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="📱 Mini Appda ochish", web_app=WebAppInfo(url=url))]]) if url else None
        await bot.send_message(chat_id, text, parse_mode=None, reply_markup=kb)

    notifier = Notifier(sm, cfg, access, ai, send)
    miniapp = MiniApp(sm, cfg, access, send_app)
    panel = Panel(sm, cfg, access, ai, notifier, miniapp) if cfg.PANEL_ENABLED else None
    dp = build_dispatcher(sm, cfg, sync, access, panel)

    async def assign_missing():
        async with sm() as s:
            await dept.assign(s, cfg, only_missing=True)

    tasks += [
        asyncio.create_task(notifier.run_forever()),
        asyncio.create_task(every(60, access.refresh, "Foydalanuvchilar ro'yxati")),
        asyncio.create_task(every(120, assign_missing, "Bo'lim aniqlash", first_delay=20)),
    ]
    if sync:
        tasks.append(asyncio.create_task(sync.run_forever()))
    if cfg.onec_enabled:
        tasks.append(asyncio.create_task(onec_sync_forever(sm, cfg)))
    runner = None
    if panel:
        runner = web.AppRunner(panel.app(), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", cfg.PANEL_PORT).start()
        log.info("Admin panel: %s (port %s)", cfg.PANEL_URL or "PANEL_URL yo'q", cfg.PANEL_PORT)
    log.info("AI yordamchi: %s", f"yoqilgan - {ai.label}" if ai.enabled else "o'chiq (GEMINI_API_KEY yo'q)")
    if cfg.MINIAPP_URL.startswith("https://"):
        try:   # chat pastidagi menyu tugmasi Mini Appni ochadi (/skaner yozmasdan)
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Skaner", web_app=WebAppInfo(
                url=cfg.MINIAPP_URL)))
            log.info("Mini App: %s", cfg.MINIAPP_URL)
        except Exception as e:
            log.warning("Mini App menyu tugmasi o'rnatilmadi: %s", e)
    try:
        await dp.start_polling(bot)
    finally:
        for t in tasks:
            t.cancel()
        if runner:
            await runner.cleanup()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
