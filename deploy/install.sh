#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/onad"
APP_USER="onad"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "▸ Installing OpenNebula Auto Deploy Bot"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Create system user
if ! id "$APP_USER" &>/dev/null; then
    echo "  Creating user $APP_USER..."
    sudo useradd -r -s /usr/sbin/nologin -m -d "$APP_DIR" "$APP_USER"
else
    echo "  User $APP_USER already exists"
fi

# Setup app directory
echo "  Copying files to $APP_DIR..."
sudo mkdir -p "$APP_DIR"
sudo cp "$REPO_DIR"/{main.py,config.py,one_client.py,handlers.py,requirements.txt} "$APP_DIR/"

# Setup venv
if [ ! -d "$APP_DIR/.venv" ]; then
    echo "  Creating virtualenv..."
    sudo -u "$APP_USER" python3 -m venv "$APP_DIR/.venv"
fi

echo "  Installing dependencies..."
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

# Setup .env
if [ ! -f "$APP_DIR/.env" ]; then
    echo "  Copying .env.example..."
    sudo cp "$REPO_DIR/.env.example" "$APP_DIR/.env"
    sudo chown "$APP_USER:$APP_USER" "$APP_DIR/.env"
    sudo chmod 600 "$APP_DIR/.env"
    echo ""
    echo "  ⚠  Edit /opt/onad/.env with your credentials before starting!"
    echo ""
else
    echo "  .env already exists, skipping"
fi

sudo chown -R "$APP_USER:$APP_USER" "$APP_DIR"

# Install systemd service
echo "  Installing systemd service..."
sudo cp "$REPO_DIR/deploy/onad.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable onad

echo ""
echo "✓ Installed successfully"
echo ""
echo "  Next steps:"
echo "    1. Edit config:      sudo nano /opt/onad/.env"
echo "    2. Start service:    sudo systemctl start onad"
echo "    3. Check status:     sudo systemctl status onad"
echo "    4. View logs:        sudo journalctl -u onad -f"
