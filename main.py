import logging
import warnings

from telegram import BotCommand
from telegram.error import TimedOut, NetworkError
from telegram.ext import ApplicationBuilder

from config import TELEGRAM_TOKEN, get_allowed_users
from handlers import register_handlers

logging.basicConfig(
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)

warnings.filterwarnings("ignore", message=".*per_message.*", category=UserWarning)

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
    try:
        await app.bot.set_my_commands(COMMANDS)
        logger.info("Bot commands registered. Bot is ready.")
    except (TimedOut, NetworkError) as e:
        logger.warning("Failed to register bot commands: %s (will work anyway)", e)


def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN is not set. Check your .env file.")

    if not get_allowed_users():
        raise SystemExit(
            "ALLOWED_USERS is not set. Add the Telegram user IDs allowed to use "
            "the bot (comma-separated) to your .env file."
        )

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .connect_timeout(30)
        .read_timeout(30)
        .write_timeout(30)
        .post_init(post_init)
        .build()
    )

    register_handlers(app)

    logger.info("Starting bot...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
