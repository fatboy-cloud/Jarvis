#!/bin/bash
# Store your xAI API key where only the cloud bridge can read it.
#   sudo jarvis-set-key        (installed by install.sh)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo jarvis-set-key"; exit 1; }
id jarvis-bridge >/dev/null 2>&1 || { echo "Run scripts/install.sh first."; exit 1; }

echo "Create a key at https://console.x.ai (API Keys), then paste it here."
read -rsp "xAI API key: " KEY; echo
KEY=$(echo "$KEY" | tr -d '[:space:]')
[ -n "$KEY" ] || { echo "No key entered; nothing changed."; exit 1; }

install -d -m 0750 -o root -g jarvis-bridge /etc/jarvis
umask 027
printf '%s\n' "$KEY" > /etc/jarvis/xai.key
chown root:jarvis-bridge /etc/jarvis/xai.key
chmod 0640 /etc/jarvis/xai.key
systemctl restart jarvis-bridge 2>/dev/null || true
echo "Saved to /etc/jarvis/xai.key (readable only by the bridge). Check with: jarvis --check"
