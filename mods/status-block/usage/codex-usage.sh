#!/bin/sh
# Usage script for the status block: what is left of the windows of a Codex subscription.
#
# It asks Codex itself (`codex app-server`), so it reads no login, and Codex keeps its login valid. An
# account without such windows, such as one with an API key, gives an empty list. Needs codex and jq.
#
# Prints one JSON line (the contract of a usage script, see README) and exits 0. On an error it prints
# the reason to stderr and exits 1.
set -u
PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin"

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

command -v jq >/dev/null 2>&1 || fail "jq not found"
command -v codex >/dev/null 2>&1 || fail "codex not found"

out=$(mktemp) || fail "no temporary file"
trap 'rm -f "$out"' EXIT

# Codex stops when its input ends, so the input stays open until the answer is there (20 s at most).
{
    printf '%s\n' \
        '{"id":1,"method":"initialize","params":{"clientInfo":{"name":"herdr-status-block","version":"1"}}}' \
        '{"method":"initialized"}' \
        '{"id":2,"method":"account/rateLimits/read"}'
    i=0
    while [ "$i" -lt 100 ] && ! grep -q '"id":2' "$out"; do
        sleep 0.2
        i=$((i + 1))
    done
} | codex app-server >"$out" 2>/dev/null

answer=$(grep '"id":2' "$out") || fail "no answer from codex app-server"
reason=$(printf '%s\n' "$answer" | jq -r '.error.message // empty')
case "$reason" in
    "") ;;
    *"chatgpt authentication required"*) echo '{"meters":[]}'; exit 0 ;;
    *) fail "codex: $reason" ;;
esac

printf '%s\n' "$answer" | jq -c '
    { meters: [
        .result.rateLimits | .primary, .secondary
        | select(. != null and .usedPercent != null)
        | (.windowDurationMins // 0) as $min
        | { label: (if $min >= 1440 then "\($min / 1440 | floor)d" else "\($min / 60 | floor)h" end),
            left: (100 - .usedPercent), unit: "%" }
          + if .resetsAt then { period: { start: (.resetsAt - $min * 60 | todate), end: (.resetsAt | todate) } } else {} end
    ] }
' || fail "the answer of codex app-server is not known"
