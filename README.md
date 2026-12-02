# one-autodeploy

Telegram bot for automated VM deployment on OpenNebula.

## Features

- **List Templates** — browse available VM templates with specs, click to deploy
- **Deploy VM** — interactive flow with quick-deploy (template defaults) or custom resources (CPU, RAM, disk, password, count)
- **List VMs** — paginated VM list with state indicators and VM IDs
- **VM Actions** — start, reboot, power off (delete is intentionally disabled)
- **VM Info** — check specs and IP of any VM
- **Health Check** — ping VM to verify connectivity
- **SSH Exec** — run commands on VM via SSH directly from Telegram

## Quick Start

### 1. Create a Telegram Bot

Talk to [@BotFather](https://t.me/BotFather), create a new bot, and copy the token.

### 2. Configure

```bash
cp .env.example .env
nano .env
```

| Variable | Description |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from BotFather |
| `ONE_XMLRPC` | OpenNebula XML-RPC endpoint (e.g. `http://10.0.0.1:2633/RPC2`) |
| `ONE_USERNAME` | OpenNebula username |
| `ONE_PASSWORD` | OpenNebula password |
| `ALLOWED_USERS` | **required** comma-separated Telegram user IDs allowed to use the bot. The bot refuses to start if this is empty (get your ID from [@userinfobot](https://t.me/userinfobot)) |
| `SSH_USER` | *(optional)* SSH user for `/exec`, default: `root` |
| `SSH_KEY_PATH` | *(optional)* path to SSH private key |
| `SSH_TIMEOUT` | *(optional)* SSH timeout in seconds, default: `15` |

### 3. Run (development)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Production Deployment

### systemd (recommended)

```bash
# One-line install
sudo bash deploy/install.sh

# Edit credentials
sudo nano /opt/onad/.env

# Start
sudo systemctl start onad
```

Manage the service:

```bash
sudo systemctl status onad          # status
sudo systemctl restart onad         # restart
sudo journalctl -u onad -f          # live logs
sudo journalctl -u onad --since today  # today's logs
```

### supervisord (alternative)

```bash
sudo cp deploy/onad.supervisor.conf /etc/supervisor/conf.d/onad.conf
sudo mkdir -p /var/log/onad
sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl start onad
```

## Bot Commands

| Command | Description |
|---|---|
| `/start` | Welcome message & quick actions |
| `/help` | Full command list with descriptions |
| `/templates` | List templates (click to deploy) |
| `/deploy` | VM deployment wizard |
| `/vms` | List VMs with action buttons |
| `/vminfo <id>` | VM detail & specs |
| `/ping <id>` | Health check (ping) |
| `/exec <id> <cmd>` | Run SSH command on VM |
| `/cancel` | Cancel current operation |

## Deploy Flow

```
/deploy (or click template from /templates)
  → Select template
  → Quick Deploy (defaults) or Custom
  → VM name (or auto-generate)
  → [Custom] CPU, RAM, disk
  → Password (or skip)
  → Number of VMs
  → Confirm & deploy
  → Click result to view VM detail & IP
```

## Architecture

```
one-autodeploy/
├── main.py           # Entry point, bot setup
├── config.py         # Environment variable loader
├── one_client.py     # OpenNebula XML-RPC wrapper
├── handlers.py       # All Telegram bot handlers
├── requirements.txt
├── .env.example
└── deploy/
    ├── install.sh              # Automated installer
    ├── onad.service            # systemd unit file
    └── onad.supervisor.conf    # supervisord config
```
