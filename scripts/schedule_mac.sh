#!/bin/sh
# Run `alore collect` twice a day on this Mac with launchd (built into macOS).
#   scripts/schedule_mac.sh install     # 08:00 and 18:00 daily
#   scripts/schedule_mac.sh uninstall
#   scripts/schedule_mac.sh status
#   scripts/schedule_mac.sh run         # run once now, the same way the schedule does
# If the Mac is asleep at a scheduled time, launchd runs the job once when it wakes.
# Logs: output/logs/collect.log
set -eu

LABEL="com.alore.collect"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UV="$(command -v uv || true)"
LOG_DIR="$REPO/output/logs"

case "${1:-}" in
install)
    [ -n "$UV" ] || { echo "uv not found"; exit 1; }
    mkdir -p "$LOG_DIR" "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$UV</string><string>run</string><string>--project</string><string>$REPO</string>
        <string>alore</string><string>collect</string>
    </array>
    <key>WorkingDirectory</key><string>$REPO</string>
    <key>EnvironmentVariables</key>
    <dict><key>PATH</key><string>$(dirname "$UV"):/usr/local/bin:/usr/bin:/bin</string></dict>
    <key>StartCalendarInterval</key>
    <array>
        <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict>
        <dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>0</integer></dict>
    </array>
    <key>StandardOutPath</key><string>$LOG_DIR/collect.log</string>
    <key>StandardErrorPath</key><string>$LOG_DIR/collect.log</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Installed: alore collect runs at 08:00 and 18:00. Log: $LOG_DIR/collect.log"
    ;;
uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed the schedule."
    ;;
status)
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
        echo "Scheduled (08:00 and 18:00)."
        launchctl print "gui/$(id -u)/$LABEL" | grep -E "state|last exit code|runs" || true
    else
        echo "Not scheduled."
    fi
    ;;
run)
    launchctl kickstart "gui/$(id -u)/$LABEL" && echo "Started. Follow it with: tail -f $LOG_DIR/collect.log"
    ;;
*)
    sed -n '2,8p' "$0"; exit 1
    ;;
esac
