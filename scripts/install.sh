#!/bin/bash
# Step 3: install Jarvis as a locked-down service.
#   sudo bash /opt/jarvis/scripts/install.sh
#
# This is the only step that uses the internet: it downloads the Python
# packages, the speech models, Ollama and the language model. After this,
# Jarvis itself runs with no network access at all.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo bash $0"; exit 1; }

DIR=/opt/jarvis
HERE=$(cd "$(dirname "$0")/.." && pwd)
if [ "$HERE" != "$DIR" ]; then
    echo "Jarvis must live in $DIR (it is in $HERE)."
    echo "Clone it there:  sudo git clone <your repo url> $DIR"
    exit 1
fi
MODEL=$(grep -E '^model *= *"[^"]+:' "$DIR/config.example.toml" | head -1 | sed -E 's/.*"(.*)".*/\1/')
[ -f "$DIR/config.toml" ] && MODEL=$(grep -E '^model *= *"[^"]+:' "$DIR/config.toml" | head -1 | sed -E 's/.*"(.*)".*/\1/' || echo "$MODEL")
MODEL=${MODEL:-qwen2.5:1.5b}
DESKTOP_USER=${SUDO_USER:-$(logname 2>/dev/null || echo pi)}

step() { echo; echo "==> $*"; }

CARD=$(awk -F'[][]' '/googlevoi/ {gsub(/ /, "", $2); print $2; exit}' /proc/asound/cards)
[ -n "$CARD" ] || { echo "I2S card not found. Run scripts/setup-audio.sh and reboot first."; exit 1; }

step "System packages"
apt-get update -qq
apt-get install -y -qq python3-venv python3-dev libportaudio2 alsa-utils curl unzip >/dev/null

step "Service account 'jarvis' (the only account allowed to use the microphone)"
id jarvis >/dev/null 2>&1 || useradd --system --home-dir /var/lib/jarvis --shell /usr/sbin/nologin jarvis
usermod -aG audio jarvis
mkdir -p /var/lib/jarvis && chown jarvis:jarvis /var/lib/jarvis

step "Audio routing (card: $CARD)"
[ -f /etc/asound.conf ] && [ ! -f /etc/asound.conf.jarvis-backup ] && cp /etc/asound.conf /etc/asound.conf.jarvis-backup
sed "s/__CARD__/$CARD/g" "$DIR/system/asound.conf.template" > /etc/asound.conf

step "Lock the microphone to the jarvis account"
sed "s/__CARD__/$CARD/g" "$DIR/system/72-jarvis-mic.rules.template" > /etc/udev/rules.d/72-jarvis-mic.rules
udevadm control --reload
udevadm trigger --subsystem-match=sound

step "Hide the I2S card from the desktop (browsers can't see the mic)"
if command -v wireplumber >/dev/null; then
    WP=$(wireplumber --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -1)
    WP=${WP:-0.5}
    if [ "${WP%%.*}" -eq 0 ] && [ "${WP#*.}" -lt 5 ]; then
        mkdir -p /etc/wireplumber/main.lua.d
        cp "$DIR/system/wireplumber-0.4-hide-i2s.lua" /etc/wireplumber/main.lua.d/51-jarvis-hide-i2s.lua
    else
        mkdir -p /etc/wireplumber/wireplumber.conf.d
        cp "$DIR/system/wireplumber-0.5-hide-i2s.conf" /etc/wireplumber/wireplumber.conf.d/51-jarvis-hide-i2s.conf
    fi
    echo "WirePlumber $WP rule installed (takes effect after reboot)"
else
    echo "WirePlumber not found; skipping"
fi

step "Python environment"
[ -d "$DIR/venv" ] || python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q -r "$DIR/requirements.txt"

step "Speech models (downloaded once, used offline)"
M="$DIR/models"; mkdir -p "$M/piper" "$M/faster-whisper-base.en"
if [ ! -d "$M/vosk-model-small-en-us-0.15" ]; then
    curl -fL# -o /tmp/vosk.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
    unzip -q /tmp/vosk.zip -d "$M" && rm /tmp/vosk.zip
fi
HF=https://huggingface.co
for f in config.json model.bin tokenizer.json vocabulary.txt; do
    [ -s "$M/faster-whisper-base.en/$f" ] || curl -fL# -o "$M/faster-whisper-base.en/$f" \
        "$HF/Systran/faster-whisper-base.en/resolve/main/$f"
done
for v in alan northern_english_male; do
    for ext in onnx onnx.json; do
        f="$M/piper/en_GB-$v-medium.$ext"
        [ -s "$f" ] || curl -fL# -o "$f" "$HF/rhasspy/piper-voices/resolve/main/en/en_GB/$v/medium/en_GB-$v-medium.$ext"
    done
done

step "Ollama (local language model server, bound to this Pi only)"
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
mkdir -p /etc/systemd/system/ollama.service.d
cp "$DIR/system/ollama-localhost.conf" /etc/systemd/system/ollama.service.d/10-jarvis-localhost.conf
systemctl daemon-reload
systemctl enable --now ollama >/dev/null
systemctl restart ollama
for i in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:11434/ && break; sleep 1; done
ollama pull "$MODEL"

step "Config"
[ -f "$DIR/config.toml" ] || cp "$DIR/config.example.toml" "$DIR/config.toml"
chown -R root:root "$DIR"
chmod -R a+rX "$DIR"

step "Command line helper: 'jarvis'"
cat > /usr/local/bin/jarvis <<EOF
#!/bin/sh
# Runs Jarvis tools as the jarvis account (the only one allowed to use the mic).
cd $DIR && exec sudo -u jarvis $DIR/venv/bin/python -m jarvis "\$@"
EOF
chmod 755 /usr/local/bin/jarvis

step "Service"
cp "$DIR/system/jarvis.service" /etc/systemd/system/jarvis.service
systemctl daemon-reload
systemctl enable jarvis >/dev/null

echo
echo "Installed. Next:"
echo "  1. sudo nano $DIR/config.toml      (alarm time, title, voice)"
echo "  2. sudo reboot                      (applies the microphone lock)"
echo "  3. jarvis --check && jarvis --test-mic && jarvis --say 'Good evening, sir.'"
echo "  4. bash $DIR/scripts/setup-hud.sh   (as $DESKTOP_USER, not sudo)"
echo "  5. sudo bash $DIR/scripts/privacy-check.sh"
