#!/bin/bash
set -euo pipefail

echo "[1/3] Installing Docker Engine + Docker Compose plugin on Ubuntu..."
sudo apt-get update
sudo apt-get install -y ca-certificates curl docker.io docker-compose-v2
sudo usermod -aG docker "$USER"

echo "[2/3] Ensuring Docker daemon is running..."
if command -v systemctl >/dev/null 2>&1 && systemctl list-units >/dev/null 2>&1; then
    sudo systemctl enable --now docker
else
    sudo service docker start
fi

echo "[3/3] Checking cloudflared..."
if ! command -v cloudflared >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/cloudflared" ]; then
    mkdir -p "$HOME/.local/bin"
    curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64" -o "$HOME/.local/bin/cloudflared"
    chmod +x "$HOME/.local/bin/cloudflared"
fi

echo "Install complete! Run with sudo (or reopen WSL terminal to use without sudo):"
echo "  cd $(cd "$(dirname "$0")/.." && pwd) && sudo docker compose up -d --build"
echo "  sudo docker compose logs -f cloudflared   # Xem link https://*.trycloudflare.com"
