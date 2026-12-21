#!/usr/bin/env bash
# deploy-moyoung-cc.sh — one-command deploy of the moyoung custom_component to a HA VM.
# (validate → snapshot → atomic whole-dir deploy → HA config-check).
#
#   ./deploy-moyoung-cc.sh            # validate → snapshot → deploy files → config-check  (SAFE: no restart)
#   ./deploy-moyoung-cc.sh --restart  # …then restart HA + verify it comes back (rollback if not)
#   ./deploy-moyoung-cc.sh --rollback # restore the most recent snapshot + restart
#
# Config: set MOYOUNG_VM (ssh target), MOYOUNG_HA_URL, and MOYOUNG_HA_TOKEN_CMD (a command that
# prints a long-lived access token) in the environment or in a gitignored ./.deploy.env.
#
# The integration only becomes active after a restart; the watch then auto-discovers via the
# Bluetooth matcher (a proxy must see it advertising 0xFEEA) and you add it from the prompt.
set -euo pipefail

[ -f "$(dirname "$0")/.deploy.env" ] && . "$(dirname "$0")/.deploy.env"
VM="${MOYOUNG_VM:?set MOYOUNG_VM (e.g. user@ha-host) in env or .deploy.env}"
HA_URL="${MOYOUNG_HA_URL:?set MOYOUNG_HA_URL (e.g. https://ha.example:8123) in env or .deploy.env}"
TOKEN_CMD="${MOYOUNG_HA_TOKEN_CMD:?set MOYOUNG_HA_TOKEN_CMD (command printing a HA long-lived token)}"
SRC="$(cd "$(dirname "$0")/custom_components/moyoung" && pwd)"
DST="/config/custom_components/moyoung"
BAKDIR="${MOYOUNG_BAKDIR:-.moyoung-cc-backups}"   # relative to the remote HOME
SSH="ssh -o ConnectTimeout=8 $VM"

say() { printf '\033[1;36m[deploy]\033[0m %s\n' "$*"; }
ok()  { printf '\033[1;32m  ✓\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m  ✗ %s\033[0m\n' "$*" >&2; exit 1; }

token() { eval "$TOKEN_CMD" 2>/dev/null || die "token command failed ($TOKEN_CMD)"; }
# auth_curl ARGS…: curl with the HA token as a config line on stdin, never in curl's argv (a process's argv
# is world-readable through /proc/<pid>/cmdline and ps); printf is a bash builtin, so no exec gets it as an
# argument either. That config line is safe only for a JWT (base64url and dots: no quote, backslash or
# newline), so anything else is refused. Flow 7c094198; test_token_not_in_argv.sh.
auth_curl() {
  local t; t="$(token)" || return 1
  case "$t" in ''|*[!A-Za-z0-9._-]*) echo "HA token is not JWT-shaped (base64url and dots); refusing" >&2; return 2 ;; esac
  printf 'header = "Authorization: Bearer %s"\n' "$t" | curl -K - "$@"
}
api() { local m="$1" p="$2"; shift 2
  auth_curl -fsS -m 20 -X "$m" "$HA_URL$p" -H "Content-Type: application/json" "$@"; }

rollback() {
  local latest
  latest="$($SSH "find $BAKDIR -maxdepth 1 -name 'moyoung-cc-*.tar' 2>/dev/null | sort -r | head -1")" || true
  [ -n "$latest" ] || die "no snapshot in $BAKDIR to roll back to"
  say "rolling back to $latest"
  $SSH "find $DST -mindepth 1 -not -path '*__pycache__*' -delete 2>/dev/null || true; tar -xf '$latest' -C /config/custom_components" \
    || die "restore failed"
  ok "files restored"; say "restarting HA"; api POST /api/services/homeassistant/restart >/dev/null || true
  ok "rollback restart issued"; exit 0
}
[ "${1:-}" = "--rollback" ] && rollback

# ---- 1. LOCAL VALIDATION (never ship broken code) --------------------------------------------
say "validating $SRC locally"
py=0 js=0
while IFS= read -r -d '' f; do python3 -m py_compile "$f" || die "syntax error: $f"; py=$((py+1)); done \
  < <(find "$SRC" -name '*.py' -not -path '*/__pycache__/*' -print0)
while IFS= read -r -d '' f; do python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$f" \
  || die "invalid JSON: $f"; js=$((js+1)); done < <(find "$SRC" -name '*.json' -print0)
ok "$py .py compiled, $js .json valid"

# ---- 2. SNAPSHOT the live VM copy ------------------------------------------------------------
TS="$(date +%Y%m%d-%H%M%S)"
say "snapshotting live VM copy → $BAKDIR/moyoung-cc-$TS.tar"
$SSH "mkdir -p $BAKDIR && { [ -d $DST ] && tar -cf $BAKDIR/moyoung-cc-$TS.tar --exclude='__pycache__' --exclude='*.pyc' -C /config/custom_components moyoung && echo saved || echo '(no existing copy — first deploy)'; }" \
  || die "snapshot failed (cannot write $BAKDIR?)"
$SSH "find $BAKDIR -maxdepth 1 -name 'moyoung-cc-*.tar' 2>/dev/null | sort -r | tail -n +8 | xargs -r rm -f" || true
ok "snapshot saved (last 7 kept)"

# ---- 3. ATOMIC WHOLE-DIR DEPLOY --------------------------------------------------------------
say "deploying package → $VM:$DST"
tar -cf - -C "$SRC/.." --exclude='__pycache__' --exclude='*.pyc' moyoung \
  | $SSH "mkdir -p $DST && find $DST -mindepth 1 -not -path '*__pycache__*' -delete 2>/dev/null || true; tar -xf - -C /config/custom_components" \
  || die "deploy transfer failed"
LH="$(sha256sum "$SRC/__init__.py" | cut -d' ' -f1)"
RH="$($SSH "sha256sum $DST/__init__.py | cut -d' ' -f1")"
[ "$LH" = "$RH" ] || die "post-deploy hash mismatch on __init__.py ($LH != $RH)"
ok "package deployed + verified (__init__.py hash matches)"

# ---- 4. HA CONFIG CHECK (gate before any restart) --------------------------------------------
say "HA config check"
if api POST /api/config/core/check_config | grep -q '"result": *"valid"'; then
  ok "HA config valid"
else
  die "HA config check did NOT return valid — NOT restarting. Investigate before --restart."
fi

if [ "${1:-}" != "--restart" ]; then
  say "SAFE deploy complete. Files are live on disk; the integration loads on the next HA restart."
  say "Activate now with:  $0 --restart   (restarts HA ~30-60s). Then add the watch from the"
  say "auto-discovery prompt (Settings → Devices), or Add Integration → MoYoung Watch."
  exit 0
fi

# ---- 5. GATED RESTART + come-back verify -----------------------------------------------------
say "restarting HA to activate"
auth_curl -sS -m 15 -X POST "$HA_URL/api/services/homeassistant/restart" >/dev/null 2>&1 || true
ok "restart command sent (a 504/connection-drop here is normal)"
say "waiting for HA to come back…"
back=0
for i in $(seq 1 40); do
  sleep 3
  if auth_curl -fsS -m 5 "$HA_URL/api/" >/dev/null 2>&1; then back=1; break; fi
done
[ "$back" = 1 ] || { printf '\033[1;31m  ✗ HA did not come back — rolling back\033[0m\n'; rollback; }
# sanity: the component files are present after restart
$SSH "test -f $DST/manifest.json" || { printf '\033[1;31m  ✗ moyoung files missing post-restart — rolling back\033[0m\n'; rollback; }
ok "HA back + moyoung component present"
say "DEPLOY COMPLETE ✓  — add the watch from the discovery prompt (needs a proxy in range)."
