#!/bin/zsh
# GoodAid dashboard daily refresh — run by launchd at 04:45 every morning.
# Pulls fresh data from Redshift (needs VPN), then pushes to GitHub so the
# Streamlit Cloud app redeploys with the new numbers.
# Log: dashboard/refresh.log

set -e
DIR="/Users/suman/Documents/rohan/ga1/dashboard"
LOG="$DIR/refresh.log"
cd "$DIR"

echo "===== refresh started $(date '+%F %T') =====" >> "$LOG"

if ./.venv/bin/python snapshot.py >> "$LOG" 2>&1; then
    git add data/ >> "$LOG" 2>&1
    if ! git diff --cached --quiet; then
        git commit -q -m "Auto-refresh data $(date '+%F %H:%M')" >> "$LOG" 2>&1
        git push >> "$LOG" 2>&1
        echo "refresh OK — pushed $(date '+%F %T')" >> "$LOG"
    else
        echo "no data changes to commit $(date '+%F %T')" >> "$LOG"
    fi
else
    echo "SNAPSHOT FAILED $(date '+%F %T') — dashboard keeps yesterday's data. " \
         "Most likely cause: VPN not connected / laptop asleep." >> "$LOG"
    exit 1
fi
