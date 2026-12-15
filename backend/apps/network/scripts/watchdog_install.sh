#!/bin/bash
# NetPilot outage watchdog — runs on the RADIUS server (a different company from the website's host, so it keeps
# working when the website's host has trouble). Every minute it checks:
#   1. NetPilot's full health page (database, web front end, background jobs that handle payments and expiries)
#   2. the sign-in page customers and staff open
#   3. this server's RADIUS service (Wi-Fi and PPPoE logins); a stopped one is restarted straight away
# Something broken 2 minutes in a row → a phone notification (ntfy app), repeated every 30 minutes until fixed, then
# a "back up" message. A short "still watching" note every Monday morning shows the watchdog itself is alive.
#
# Install or update (as root on the RADIUS server):
#   curl -fsSL https://YOUR-NETPILOT/api/v1/network/radius-server/watchdog.sh | sudo bash -s -- https://YOUR-NETPILOT TOPIC [EMAIL]
# TOPIC: the private ntfy topic name your phone subscribes to. EMAIL (optional): alerts also go there.
set -euo pipefail
NETPILOT_URL="${1:?Usage: watchdog.sh https://YOUR-NETPILOT TOPIC [EMAIL]}"
TOPIC="${2:?Give the ntfy topic name}"
EMAIL="${3:-}"
NETPILOT_URL="${NETPILOT_URL%/}"
[ "$(id -u)" = 0 ] || { echo "Run as root (sudo)."; exit 1; }
case "$TOPIC" in *[!A-Za-z0-9_-]*) echo "The topic may only contain letters, digits, - and _"; exit 1;; esac
command -v curl >/dev/null || { apt-get update -q && apt-get install -y -q curl; }

umask 077
cat > /etc/netpilot-watchdog.conf <<EOF
NETPILOT_URL='$NETPILOT_URL'
TOPIC='$TOPIC'
EMAIL='$EMAIL'
NTFY='${NTFY:-https://ntfy.sh}'
EOF
mkdir -p /var/lib/netpilot-watchdog

cat > /usr/local/sbin/netpilot-watchdog <<'WD'
#!/bin/bash
# NetPilot outage watchdog (installed by watchdog.sh). Runs once a minute from netpilot-watchdog.timer.
set -uo pipefail
. /etc/netpilot-watchdog.conf
S=/var/lib/netpilot-watchdog
notify() {  # title, message, priority (urgent | default | low)
  local args=(-fsS --max-time 15 -H "Title: $1" -H "Priority: $3" -H "Tags: ${4:-warning}")
  [ -n "$EMAIL" ] && [ "$3" = urgent ] && args+=(-H "Email: $EMAIL")
  curl "${args[@]}" -d "$2" "$NTFY/$TOPIC" >/dev/null || logger -t netpilot-watchdog "could not send alert: $1"
}
problem=""
code=$(curl -s -o "$S/health.json" -w '%{http_code}' --max-time 25 "$NETPILOT_URL/health/?full=1") || code=000
if [ "$code" != 200 ]; then
  detail=$(tr -d '{}"' < "$S/health.json" 2>/dev/null | head -c 160)
  case "$code" in
    000) problem="The NetPilot website is not answering at all." ;;
    503) problem="NetPilot is up but part of it is broken ($detail)." ;;
    *)   problem="NetPilot's health check answered with error $code." ;;
  esac
else
  page=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 "$NETPILOT_URL/login") || page=000
  [ "$page" = 200 ] || problem="The NetPilot sign-in page is not loading (error $page)."
fi
if command -v freeradius >/dev/null && ! systemctl is-active --quiet freeradius; then
  systemctl restart freeradius 2>/dev/null; sleep 3
  if ! systemctl is-active --quiet freeradius; then
    problem="${problem:+$problem }Wi-Fi/PPPoE logins (RADIUS) are stopped on the RADIUS server and would not restart."
  else
    notify "RADIUS restarted" "The Wi-Fi/PPPoE login service had stopped on the RADIUS server and was restarted automatically." default
  fi
fi
fails=$(cat "$S/fails" 2>/dev/null || echo 0)
if [ -n "$problem" ]; then
  fails=$((fails + 1)); echo "$fails" > "$S/fails"
  logger -t netpilot-watchdog "problem ($fails min): $problem"
  if [ "$fails" -eq 2 ] || { [ "$fails" -gt 2 ] && [ $(((fails - 2) % 30)) -eq 0 ]; }; then
    notify "NetPilot problem" "$problem Not working for about $fails minutes. $NETPILOT_URL" urgent rotating_light
  fi
else
  if [ "$fails" -ge 2 ]; then
    notify "NetPilot back to normal" "Everything is working again (was down about $fails minutes)." default white_check_mark
  fi
  echo 0 > "$S/fails"
fi
# Monday 08:00 Nairobi time: show the watchdog itself is still running.
if [ "$(TZ=Africa/Nairobi date +%u%H%M)" = "10800" ]; then
  notify "NetPilot watchdog" "Still watching NetPilot every minute. All good right now: $([ -z "$problem" ] && echo yes || echo no)." low eyes
fi
WD
chmod 700 /usr/local/sbin/netpilot-watchdog

cat > /etc/systemd/system/netpilot-watchdog.service <<'EOF'
[Unit]
Description=NetPilot outage watchdog
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/netpilot-watchdog
EOF
cat > /etc/systemd/system/netpilot-watchdog.timer <<'EOF'
[Unit]
Description=Check NetPilot every minute
[Timer]
OnBootSec=60
OnUnitActiveSec=60
AccuracySec=5
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now netpilot-watchdog.timer
. /etc/netpilot-watchdog.conf
curl -fsS --max-time 15 -H "Title: NetPilot watchdog installed" -H "Tags: white_check_mark" \
  -d "You'll get a notification here if NetPilot or the RADIUS server stops working." "$NTFY/$TOPIC" >/dev/null \
  && echo "Done. A test notification was sent to topic $TOPIC." \
  || echo "Installed, but the test notification could not be sent (check this server's internet access)."
