# one-autodeploy

Telegram bot for automated VM deployment on OpenNebula.

## Features

- **List Templates** — browse available VM templates with specs
- **Deploy VM** — interactive flow with quick-deploy (template defaults) or custom resources (CPU, RAM, disk, password, count)
- **List VMs** — paginated VM list with state indicators
- **VM Actions** — start, reboot, power off (delete is intentionally disabled)
- **VM Info** — check specs and IP of any VM

## Setup

### 1. Create a Telegram Bot

Talk to [@BotFather](https://t.me/BotFather), create a new bot, and copy the token.

### 2. Configure

```bash
cp .env.example .env
```

Edit `.env` with your values:

| Variable | Description |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from BotFather |
| `ONE_XMLRPC` | OpenNebula XML-RPC endpoint (e.g. `http://10.0.0.1:2633/RPC2`) |
| `ONE_USERNAME` | OpenNebula username |
| `ONE_PASSWORD` | OpenNebula password |
| `ALLOWED_USERS` | *(optional)* comma-separated Telegram user IDs to restrict access |

### 3. Install & Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Bot Commands

| Command | Description |
|---|---|
| `/start` | Welcome message & command list |
| `/templates` | List available VM templates |
| `/deploy` | Start VM deployment wizard |
| `/vms` | List VMs with action buttons |
| `/vminfo <id>` | Show VM details |
| `/cancel` | Cancel current operation |

## Deploy Flow

```
/deploy
  → Select template
  → Choose: Quick Deploy (defaults) or Custom
  → Enter VM name (or auto-generate)
  → [Custom] Set CPU, RAM, disk size
  → Set password (or skip)
  → Choose how many VMs
  → Confirm & deploy
```

After deployment, the bot returns VM IDs and names. Use `/vminfo <id>` to check the IP once the VM is running.

## Architecture

| File | Purpose |
|---|---|
| `main.py` | Entry point, bot setup |
| `config.py` | Environment variable loader |
| `one_client.py` | OpenNebula XML-RPC wrapper |
| `handlers.py` | All Telegram bot handlers |
