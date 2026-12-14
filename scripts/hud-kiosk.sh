#!/bin/bash
# Opens the Jarvis HUD full screen. Started from the desktop autostart.
URL=http://127.0.0.1:8765/
for _ in $(seq 1 90); do curl -s -o /dev/null --max-time 2 "$URL" && break; sleep 2; done
BROWSER=$(command -v chromium || command -v chromium-browser)
exec "$BROWSER" --app="$URL" --class=jarvis-hud --user-data-dir="$HOME/.config/jarvis-hud" \
    --noerrdialogs --disable-infobars --no-first-run --disable-session-crashed-bubble \
    --disable-features=Translate,MediaRouter --deny-permission-prompts \
    --password-store=basic --start-fullscreen
