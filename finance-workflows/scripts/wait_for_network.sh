#!/usr/bin/env bash
# Block until the Claude API is reachable. Every launchd driver calls this
# first: a run started offline produces nothing, and its Telegram failure alert
# can't be delivered either, so the miss goes unnoticed.
#
# Gives up when the local date changes — a report is named after the day it
# runs, and a job still waiting would make launchd skip the next scheduled run.
set -euo pipefail

URL="${FW_NET_CHECK_URL:-https://api.anthropic.com/}"
INTERVAL="${FW_NET_CHECK_INTERVAL:-60}"
start_day="$(date +%F)"
waiting=0

# Any HTTP answer counts (no -f): this tests the route, not the endpoint.
until curl -s -o /dev/null -m 10 "$URL"; do
    if (( ! waiting )); then
        echo "[wait-network] $(date '+%F %T') offline — retrying every ${INTERVAL}s until $start_day ends"
        waiting=1
    fi
    sleep "$INTERVAL"
    if [[ "$(date +%F)" != "$start_day" ]]; then
        echo "[wait-network] still offline and $start_day is over — giving up (沒有網路，需要補跑)" >&2
        exit 6
    fi
done

if (( waiting )); then
    echo "[wait-network] $(date '+%F %T') back online"
fi
