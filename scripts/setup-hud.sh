#!/bin/bash
# Step 4: show the HUD on the projector. Run as your desktop user (NOT sudo).
#   bash /opt/jarvis/scripts/setup-hud.sh [output]
# output defaults to HDMI-A-2 (the Pi 5's second micro-HDMI port).
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user, without sudo."; exit 1; }
OUTPUT=${1:-HDMI-A-2}
DIR=/opt/jarvis

if ! pgrep -x labwc >/dev/null && [ ! -d "$HOME/.config/labwc" ]; then
    echo "This desktop isn't using labwc. Add this to your desktop's autostart instead:"
    echo "  $DIR/scripts/hud-kiosk.sh"
    echo "and drag the window to the projector, or ask for help with your compositor."
    exit 1
fi

mkdir -p "$HOME/.config/labwc"
AUTO="$HOME/.config/labwc/autostart"
touch "$AUTO"
grep -q hud-kiosk.sh "$AUTO" || echo "$DIR/scripts/hud-kiosk.sh &" >> "$AUTO"
echo "Autostart: $AUTO"

RC="$HOME/.config/labwc/rc.xml"
python3 - "$RC" "$OUTPUT" <<'EOF'
import sys, pathlib, re
rc, output = pathlib.Path(sys.argv[1]), sys.argv[2]
rules = f"""
    <!-- jarvis-hud: projector window -->
    <windowRule identifier="jarvis-hud" serverDecoration="no">
      <action name="MoveToOutput" output="{output}"/>
      <action name="ToggleFullscreen"/>
    </windowRule>
    <windowRule title="JARVIS HUD*" serverDecoration="no">
      <action name="MoveToOutput" output="{output}"/>
    </windowRule>
"""
text = rc.read_text() if rc.exists() else '<?xml version="1.0"?>\n<labwc_config>\n</labwc_config>\n'
if "jarvis-hud" in text:
    text = re.sub(r'output="[^"]*"', f'output="{output}"', text) if "MoveToOutput" in text else text
elif "</windowRules>" in text:
    text = text.replace("</windowRules>", rules + "  </windowRules>", 1)
else:
    text = text.replace("</labwc_config>", f"  <windowRules>{rules}  </windowRules>\n</labwc_config>", 1)
rc.write_text(text)
print(f"Window rule: {rc} -> {output}")
EOF

labwc --reconfigure 2>/dev/null || true
echo
echo "Starting the HUD now. If it opens on the wrong screen, list outputs with"
echo "'wlr-randr' and re-run:  bash $0 <output name>"
nohup "$DIR/scripts/hud-kiosk.sh" >/dev/null 2>&1 &
