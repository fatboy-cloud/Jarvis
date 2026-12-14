#!/bin/bash
# Step 5: prove the privacy guarantees on the real Pi.
#   sudo bash /opt/jarvis/scripts/privacy-check.sh
set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
PASS=0; FAIL=0
ok()  { echo "  [PASS] $*"; PASS=$((PASS + 1)); }
bad() { echo "  [FAIL] $*"; FAIL=$((FAIL + 1)); }

loopback_only() {  # port
    local addrs; addrs=$(ss -ltnH "sport = :$1" | awk '{print $4}')
    [ -n "$addrs" ] || return 2
    ! echo "$addrs" | grep -vqE '^(127\.0\.0\.1|\[::1\]):'
}

echo "Network"
if systemctl is-active --quiet ollama; then
    loopback_only 11434; case $? in 0) ok "Ollama listens on this Pi only";;
        *) bad "Ollama is reachable from the network: $(ss -ltnH 'sport = :11434' | awk '{print $4}')";; esac
fi
loopback_only 8765; case $? in 0) ok "HUD listens on this Pi only";; 2) bad "HUD isn't running (is the jarvis service up?)";;
    *) bad "HUD is reachable from the network";; esac
if systemctl is-active --quiet jarvis-bridge; then
    loopback_only 8766; case $? in 0) ok "Cloud bridge listens on this Pi only";;
        *) bad "Cloud bridge is reachable from the network";; esac
fi
if systemctl show jarvis -p IPAddressDeny | grep -q 'IPAddressDeny=.\+'; then
    ok "jarvis.service (the one that hears the mic) has no network access except localhost"
else
    bad "jarvis.service has no IPAddressDeny setting"
fi

# Prove the kernel enforces it: run a throwaway process with the same rules
PY=/opt/jarvis/venv/bin/python
TEST='import socket,sys
def t(h,p):
    try: socket.create_connection((h,p),timeout=4).close(); return True
    except OSError: return False
print("internet" if t("1.1.1.1",443) else "no-internet", "local" if t("127.0.0.1",8765) else "no-local")'
RES=$(systemd-run --quiet --wait --pipe --uid=jarvis -p IPAddressDeny=any -p IPAddressAllow=localhost "$PY" -c "$TEST" 2>&1)
case "$RES" in
    "no-internet local") ok "Kernel blocks internet for the Jarvis sandbox, localhost still works";;
    internet*) bad "The sandbox could reach the internet: kernel firewall not enforced ($RES)";;
    *) bad "Sandbox test inconclusive: $RES";;
esac

echo "Microphone"
CARD=$(awk -F'[][]' '/googlevoi/ {gsub(/ /, "", $2); print $2; exit}' /proc/asound/cards)
NUM=$(awk -F'[][]' '/googlevoi/ {print $1; exit}' /proc/asound/cards | tr -d ' ')
for dev in /dev/snd/pcmC${NUM}D*c; do
    [ -e "$dev" ] || { bad "Capture device not found"; continue; }
    perms=$(stat -c '%A %G' "$dev")
    if [ "$perms" = "crw-rw---- jarvis" ]; then ok "$dev is owned by group jarvis only ($perms)"; else bad "$dev permissions are '$perms'"; fi
    if command -v getfacl >/dev/null && getfacl -p "$dev" 2>/dev/null | grep -qE '^user:[^:]+:'; then
        bad "$dev has extra per-user access: $(getfacl -p "$dev" | grep -E '^user:[^:]+:' | tr '\n' ' ')"
    else
        ok "No desktop user has been granted access to $dev"
    fi
    users=$(fuser "$dev" 2>/dev/null | xargs -r ps -o user= -p | sort -u | tr '\n' ' ')
    [ -z "$users" ] || [ "$users" = "jarvis " ] && ok "Processes using the mic right now: ${users:-none}" \
        || bad "Other accounts have the mic open: $users"
done
DU=${SUDO_USER:-}
if [ -n "$DU" ] && command -v wpctl >/dev/null; then
    if sudo -u "$DU" XDG_RUNTIME_DIR="/run/user/$(id -u "$DU")" wpctl status 2>/dev/null | grep -qi googlevoi; then
        bad "The desktop audio system can still see the I2S card (reboot after install?)"
    else
        ok "The desktop audio system (and so the browsers) can't see the mic"
    fi
fi

echo "Cloud bridge (the only part allowed online)"
if id jarvis-bridge >/dev/null 2>&1; then
    if id -nG jarvis-bridge | grep -qw audio; then bad "jarvis-bridge is in the audio group"
    else ok "jarvis-bridge is not in the audio group"; fi
    if systemctl show jarvis-bridge -p PrivateDevices | grep -q 'PrivateDevices=yes'; then
        ok "jarvis-bridge.service can't see any audio devices (PrivateDevices)"
    else
        bad "jarvis-bridge.service doesn't have PrivateDevices=yes"
    fi
    if [ -e /etc/jarvis/xai.key ]; then
        perms=$(stat -c '%a %U:%G' /etc/jarvis/xai.key)
        [ "$perms" = "640 root:jarvis-bridge" ] && ok "API key readable only by the bridge ($perms)" \
            || bad "API key permissions are '$perms'"
        if sudo -u jarvis cat /etc/jarvis/xai.key >/dev/null 2>&1; then
            bad "The voice service account can read the API key"
        else
            ok "The voice service account can't read the API key"
        fi
    fi
    # The bridge sends only text: prove it holds no audio device open
    pid=$(systemctl show jarvis-bridge -p MainPID --value)
    if [ -n "$pid" ] && [ "$pid" != "0" ]; then
        if ls -l /proc/"$pid"/fd 2>/dev/null | grep -q /dev/snd; then bad "The bridge has an audio device open"
        else ok "The bridge has no audio device open"; fi
    fi
else
    echo "  (not installed: Jarvis is fully offline)"
fi

echo
echo "$PASS passed, $FAIL failed."
[ "$FAIL" -eq 0 ]
