#!/bin/bash
# Step 1: enable the I2S mic + amp and turn off HDMI audio. Needs a reboot after.
#   sudo bash scripts/setup-audio.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo bash $0"; exit 1; }

CFG=/boot/firmware/config.txt
[ -f "$CFG" ] || CFG=/boot/config.txt
[ -f "$CFG" ] || { echo "Can't find config.txt"; exit 1; }

BACKUP="$CFG.jarvis-backup-$(date +%Y%m%d-%H%M%S)"
cp "$CFG" "$BACKUP"
echo "Backed up $CFG to $BACKUP"

# HDMI audio off: the projector and monitor never play Jarvis's voice
if grep -qE '^dtoverlay=vc4-kms-v3d' "$CFG" && ! grep -qE '^dtoverlay=vc4-kms-v3d.*noaudio' "$CFG"; then
    sed -i -E 's/^(dtoverlay=vc4-kms-v3d[^#[:space:]]*)/\1,noaudio/' "$CFG"
    echo "HDMI audio disabled"
fi

# Onboard analog/PWM audio off (the Pi 5 has none, harmless elsewhere)
sed -i -E 's/^dtparam=audio=on/dtparam=audio=off/' "$CFG"

if ! grep -q '# --- jarvis ---' "$CFG"; then
    cat >> "$CFG" <<'EOF'

# --- jarvis ---
[all]
dtparam=i2s=on
# INMP441 microphone + MAX98357A amplifier sharing the I2S bus
dtoverlay=googlevoicehat-soundcard
EOF
    echo "I2S sound card enabled"
fi

echo
echo "Done. Reboot now:  sudo reboot"
echo "Then check the card with:  bash scripts/test-audio.sh"
