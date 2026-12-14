#!/bin/bash
# Install or upgrade Jarvis as a locked-down service.
#   sudo bash /opt/jarvis/scripts/install.sh
#
# Downloads the Python packages and speech models (and Ollama, only if you use
# provider = "ollama"). Safe to re-run after pulling new code.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo bash $0"; exit 1; }

DIR=/opt/jarvis
HERE=$(cd "$(dirname "$0")/.." && pwd)
if [ "$HERE" != "$DIR" ]; then
    echo "Jarvis must live in $DIR (it is in $HERE)."
    echo "Clone it there:  sudo git clone <your repo url> $DIR"
    exit 1
fi
DESKTOP_USER=${SUDO_USER:-$(logname 2>/dev/null || echo pi)}

step() { echo; echo "==> $*"; }
# Read a setting (config.toml over config.example.toml), e.g. cfg llm.provider
cfg() {
    python3 - "$1" "$DIR" <<'EOF'
import sys, tomllib, pathlib
key, d = sys.argv[1], pathlib.Path(sys.argv[2])
c = tomllib.loads((d / "config.example.toml").read_text())
user = d / "config.toml"
if user.exists():
    for sec, vals in tomllib.loads(user.read_text()).items():
        if isinstance(vals, dict):
            c.setdefault(sec, {}).update(vals)
sec, name = key.split(".")
print(c.get(sec, {}).get(name, ""))
EOF
}

CARD=$(awk -F'[][]' '/googlevoi/ {gsub(/ /, "", $2); print $2; exit}' /proc/asound/cards)
[ -n "$CARD" ] || { echo "I2S card not found. Run scripts/setup-audio.sh and reboot first."; exit 1; }

step "Config"
[ -f "$DIR/config.toml" ] || cp "$DIR/config.example.toml" "$DIR/config.toml"
if grep -q 'models/faster-whisper-base.en' "$DIR/config.toml"; then
    sed -i 's#models/faster-whisper-base.en#models/faster-distil-whisper-small.en#' "$DIR/config.toml"
    echo "Upgraded speech recognition to distil-small.en in config.toml"
fi
PROVIDER=$(cfg llm.provider); TTS_ENGINE=$(cfg tts.engine); STT_MODEL=$(cfg stt.model)
echo "AI: $PROVIDER   voice: $TTS_ENGINE   speech recognition: $STT_MODEL"

step "System packages"
apt-get update -qq
apt-get install -y -qq python3-venv python3-dev libportaudio2 alsa-utils curl unzip acl >/dev/null

step "Service accounts"
# jarvis: hears the microphone, has no internet
id jarvis >/dev/null 2>&1 || useradd --system --home-dir /var/lib/jarvis --shell /usr/sbin/nologin jarvis
usermod -aG audio jarvis
mkdir -p /var/lib/jarvis && chown jarvis:jarvis /var/lib/jarvis
# jarvis-bridge: has internet, can't touch audio, holds the API key
id jarvis-bridge >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin jarvis-bridge
install -d -m 0750 -o root -g jarvis-bridge /etc/jarvis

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
M="$DIR/models"; mkdir -p "$M/piper"
if [ ! -d "$M/vosk-model-small-en-us-0.15" ]; then
    curl -fL# -o /tmp/vosk.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
    unzip -q /tmp/vosk.zip -d "$M" && rm /tmp/vosk.zip
fi
HF=https://huggingface.co
WHISPER=$(basename "$STT_MODEL")       # e.g. faster-distil-whisper-small.en -> Systran/<name>
mkdir -p "$M/$WHISPER"
for f in config.json model.bin tokenizer.json; do
    [ -s "$M/$WHISPER/$f" ] || curl -fL# -o "$M/$WHISPER/$f" "$HF/Systran/$WHISPER/resolve/main/$f"
done
for f in preprocessor_config.json vocabulary.json vocabulary.txt; do   # not every model has all of these
    [ -s "$M/$WHISPER/$f" ] || curl -fsL -o "$M/$WHISPER/$f" "$HF/Systran/$WHISPER/resolve/main/$f" \
        || rm -f "$M/$WHISPER/$f"
done
# Piper: the offline voice (main voice for engine = "piper", fallback for "grok")
for v in alan northern_english_male; do
    for ext in onnx onnx.json; do
        f="$M/piper/en_GB-$v-medium.$ext"
        [ -s "$f" ] || curl -fL# -o "$f" "$HF/rhasspy/piper-voices/resolve/main/en/en_GB/$v/medium/en_GB-$v-medium.$ext"
    done
done

if [ "$PROVIDER" = "ollama" ]; then
    step "Ollama (local language model server, bound to this Pi only)"
    MODEL=$(cfg llm.model)
    command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
    mkdir -p /etc/systemd/system/ollama.service.d
    cp "$DIR/system/ollama-localhost.conf" /etc/systemd/system/ollama.service.d/10-jarvis-localhost.conf
    systemctl daemon-reload
    systemctl enable --now ollama >/dev/null
    systemctl restart ollama
    for _ in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:11434/ && break; sleep 1; done
    ollama pull "$MODEL"
elif systemctl is-enabled ollama >/dev/null 2>&1; then
    echo
    echo "Note: Ollama is still installed but Jarvis now uses Grok. To free its memory:"
    echo "  sudo systemctl disable --now ollama"
fi

step "Permissions"
chown -R root:root "$DIR"
chmod -R a+rX "$DIR"

step "Command line helpers: 'jarvis' and 'jarvis-set-key'"
cat > /usr/local/bin/jarvis <<EOF
#!/bin/sh
# Runs Jarvis tools as the jarvis account (the only one allowed to use the mic).
cd $DIR && exec sudo -u jarvis $DIR/venv/bin/python -m jarvis "\$@"
EOF
chmod 755 /usr/local/bin/jarvis
install -m 0755 "$DIR/scripts/set-grok-key.sh" /usr/local/sbin/jarvis-set-key

step "Services"
cp "$DIR/system/jarvis.service" /etc/systemd/system/jarvis.service
cp "$DIR/system/jarvis-bridge.service" /etc/systemd/system/jarvis-bridge.service
systemctl daemon-reload
systemctl enable jarvis >/dev/null
if [ "$PROVIDER" = "grok" ] || [ "$TTS_ENGINE" = "grok" ]; then
    systemctl enable --now jarvis-bridge >/dev/null
    systemctl restart jarvis-bridge
else
    systemctl disable --now jarvis-bridge >/dev/null 2>&1 || true
fi
systemctl restart jarvis || true

echo
echo "Installed. Next:"
if [ "$PROVIDER" = "grok" ] || [ "$TTS_ENGINE" = "grok" ]; then
    [ -s /etc/jarvis/xai.key ] || echo "  *  sudo jarvis-set-key             (paste your xAI API key)"
fi
echo "  1. sudo nano $DIR/config.toml      (alarm time, title, voice)"
echo "  2. sudo reboot                      (first install only: applies the microphone lock)"
echo "  3. jarvis --check && jarvis --say 'Good evening, sir.'"
echo "  4. bash $DIR/scripts/setup-hud.sh   (first install only, as $DESKTOP_USER, not sudo)"
echo "  5. sudo bash $DIR/scripts/privacy-check.sh"
