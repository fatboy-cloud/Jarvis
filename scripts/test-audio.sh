#!/bin/bash
# Step 2 (after reboot): prove the mic and speaker work before installing anything.
#   bash scripts/test-audio.sh
set -uo pipefail
CARD=$(awk -F'[][]' '/googlevoi/ {gsub(/ /, "", $2); print $2; exit}' /proc/asound/cards)
if [ -z "$CARD" ]; then
    echo "The I2S card isn't showing up. Cards found:"; cat /proc/asound/cards
    echo "Check the wiring and that scripts/setup-audio.sh ran, then reboot."
    exit 1
fi
echo "Found I2S card: $CARD"

DEV="hw:$CARD,0"
# Once install.sh has run, the mic is locked to the jarvis account, so test through it.
RUN=""
if id jarvis >/dev/null 2>&1; then RUN="sudo -u jarvis"; DEV="default"; fi

# Before install.sh the desktop audio system may already hold the card; fall back to it.
if [ -z "$RUN" ] && ! speaker-test -D "$DEV" -c 2 -t sine -l 1 -p 50 >/dev/null 2>&1 </dev/null; then
    DEV="default"
fi

echo
echo "1) Speaker test: you should hear a voice saying 'Front left', 'Front right'."
$RUN speaker-test -D "$DEV" -c 2 -t wav -l 1 >/dev/null 2>&1 || echo "   speaker-test failed"

echo
echo "2) Microphone test: talk for 5 seconds..."
TMPD=$(mktemp -d); chmod 777 "$TMPD"; TMP="$TMPD/mic.wav"
$RUN arecord -D "$DEV" -c 2 -r 48000 -f S32_LE -d 5 "$TMP" 2>/dev/null || { echo "   arecord failed"; rm -rf "$TMPD"; exit 1; }
echo "   ...playing it back (it will be quiet; Jarvis boosts it in software)."
$RUN aplay -D "$DEV" "$TMP" >/dev/null 2>&1
rm -rf "$TMPD"
echo
echo "If you heard both, the hardware is good. Next: sudo bash scripts/install.sh"
