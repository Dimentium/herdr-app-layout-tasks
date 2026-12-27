#!/bin/sh
# Usage script for the status block: the limits of a Claude account. A subscription has what is left of
# its windows of 5 hours and 7 days, an account with a budget has the spend of the month against it.
#
#   claude-usage.sh [KEYCHAIN_SERVICE]
#
# KEYCHAIN_SERVICE is the name of the Keychain record that holds the login of Claude Code, for a second
# account; $CLAUDE_KEYCHAIN_SERVICE is the same. Without a name the script takes the first login that is
# still valid: the record "Claude Code-credentials" (macOS), ~/.claude/.credentials.json (Linux), the
# login of Pi in ~/.pi/agent/auth.json.
#
# The script asks the endpoint that Claude Code uses for its own usage screen. It is not a public API
# and it can change or stop at any time; the block then shows "no data". The script never renews a
# login: that would log the agent out. The token goes to curl on its standard input, so it is not in
# the process list, and it is never printed. Needs curl and jq.
#
# Prints one JSON line (the contract of a usage script, see README) and exits 0. On an error it prints
# the reason to stderr and exits 1.
set -u

service="${1:-${CLAUDE_KEYCHAIN_SERVICE:-}}"
url="${CLAUDE_USAGE_URL:-https://api.anthropic.com/api/oauth/usage}"
security_bin="${CLAUDE_USAGE_SECURITY:-/usr/bin/security}"
PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin"

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

command -v jq >/dev/null 2>&1 || fail "jq not found"
command -v curl >/dev/null 2>&1 || fail "curl not found"

keychain() { "$security_bin" find-generic-password -s "$1" -w 2>/dev/null; }

# The token of a login that is still valid, from the JSON on stdin. $1: the login, $2: its token, $3: its
# end in ms.
valid() { jq -r "$1 | select(.$2 != null and (.$3 // 1e15) / 1000 > now) | .$2" 2>/dev/null; }
of_claude() { valid .claudeAiOauth accessToken expiresAt; }

if [ -n "$service" ]; then
    credentials=$(keychain "$service") || fail "Claude Code credentials not found in the Keychain (record: $service)"
    token=$(printf '%s' "$credentials" | of_claude)
else
    token=$(keychain "Claude Code-credentials" | of_claude)
    [ -n "$token" ] || token=$(cat "$HOME/.claude/.credentials.json" 2>/dev/null | of_claude)
    [ -n "$token" ] || token=$(cat "$HOME/.pi/agent/auth.json" 2>/dev/null | valid .anthropic access expires)
fi
[ -n "$token" ] || fail "no valid login of Claude: start Claude Code to renew it"

response=$(
    printf 'header = "Authorization: Bearer %s"\n' "$token" \
        | curl -sS -m 20 -K - -H 'anthropic-beta: oauth-2025-04-20' -w '\n%{http_code}' "$url" 2>/dev/null
) || fail "Claude usage request failed"

status=$(printf '%s\n' "$response" | tail -n 1)
case "$status" in
    200) ;;
    401) fail "Claude token expired: start Claude Code to renew it" ;;
    *) fail "Claude usage request returned HTTP $status" ;;
esac

# The month is the calendar month in UTC. A window without `resets_at` has not begun.
printf '%s\n' "$response" | sed '$d' | jq -c '
    def window($label; $seconds):
        select(.utilization != null)
        | { label: $label, left: (100 - .utilization), unit: "%" }
          + if .resets_at then
                (.resets_at | sub("\\.[0-9]+"; "") | sub("\\+00:00$"; "Z") | fromdate) as $end
                | { period: { start: ($end - $seconds | todate), end: ($end | todate) } }
            else {} end;
    (now | gmtime) as $t
    | ([$t[0], $t[1], 1, 0, 0, 0, 0, 0] | mktime) as $start
    | (if $t[1] == 11 then [$t[0] + 1, 0, 1, 0, 0, 0, 0, 0] else [$t[0], $t[1] + 1, 1, 0, 0, 0, 0, 0] end | mktime) as $end
    | (.spend // {}) as $spend
    | (.extra_usage // {}) as $extra
    | {
        used: ($spend.used.amount_minor // $extra.used_credits),
        limit: ($spend.limit.amount_minor // $extra.monthly_limit),
        exponent: ($spend.used.exponent // $extra.decimal_places // 2),
        unit: ($spend.used.currency // $extra.currency // "USD"),
        period: { start: ($start | todate), end: ($end | todate) }
      } as $budget
    | { meters: [
        ($budget | select(.used != null and .limit != null and .limit > 0)),
        (.five_hour // {} | window("5h"; 18000)),
        (.seven_day // {} | window("7d"; 604800))
      ] }
    | select(.meters != [])
' | grep . || fail "no limit in the answer of the Claude usage service"
