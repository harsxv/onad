from __future__ import annotations

import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
ONE_XMLRPC = os.getenv("ONE_XMLRPC", "http://localhost:2633/RPC2")
ONE_USERNAME = os.getenv("ONE_USERNAME", "oneadmin")
ONE_PASSWORD = os.getenv("ONE_PASSWORD", "")
ALLOWED_USERS = os.getenv("ALLOWED_USERS", "")

SSH_USER = os.getenv("SSH_USER", "root")
SSH_KEY_PATH = os.getenv("SSH_KEY_PATH", "")

try:
    SSH_TIMEOUT = max(1, min(int(os.getenv("SSH_TIMEOUT", "15")), 120))
except ValueError:
    SSH_TIMEOUT = 15


def get_allowed_users() -> list[int]:
    if not ALLOWED_USERS:
        return []
    return [int(uid.strip()) for uid in ALLOWED_USERS.split(",") if uid.strip()]
