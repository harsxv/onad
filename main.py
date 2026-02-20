import logging

from telegram import BotCommand
from telegram.ext import ApplicationBuilder

from config import TELEGRAM_TOKEN
from handlers import register_handlers

logging.basicConfig(
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

COMMANDS = [
    BotCommand("start", "Welcome & command list"),
    BotCommand("help", "Daftar perintah lengkap"),
    BotCommand("templates", "List available VM templates"),
    BotCommand("deploy", "Deploy a new VM"),
    BotCommand("vms", "List your VMs"),
    BotCommand("vminfo", "VM details — /vminfo <id>"),
    BotCommand("ping", "Health check VM — /ping <id>"),
    BotCommand("exec", "SSH command — /exec <id> <cmd>"),
    BotCommand("cancel", "Cancel current operation"),
]


async def post_init(app):
    await app.bot.set_my_commands(COMMANDS)
    logger.info("Bot commands registered. Bot is ready.")


def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN is not set. Check your .env file.")

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .post_init(post_init)
        .build()
    )

    register_handlers(app)

    logger.info("Starting bot...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
