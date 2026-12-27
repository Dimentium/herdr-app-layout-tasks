#!/bin/sh
# Usage script for the status block: the balance of a DeepSeek account.
#
# The API key is the one of Pi (~/.pi/agent/auth.json). It goes to curl on its standard input, so it is
# not in the process list, and it is never printed. Needs curl and jq.
# The endpoint is public: https://api-docs.deepseek.com/api/get-user-balance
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
command -v curl >/dev/null 2>&1 || fail "curl not found"

key=$(jq -r '.deepseek.key // empty' "$HOME/.pi/agent/auth.json" 2>/dev/null)
[ -n "$key" ] || fail "no DeepSeek key in ~/.pi/agent/auth.json"

response=$(
    printf 'header = "Authorization: Bearer %s"\n' "$key" \
        | curl -sS -m 20 -K - -w '\n%{http_code}' https://api.deepseek.com/user/balance 2>/dev/null
) || fail "DeepSeek balance request failed"

status=$(printf '%s\n' "$response" | tail -n 1)
[ "$status" = 200 ] || fail "DeepSeek balance request returned HTTP $status"

printf '%s\n' "$response" | sed '$d' | jq -c '
    { meters: [.balance_infos[] | { left: (.total_balance | tonumber * 100 | round), exponent: 2, unit: .currency }] }
    | select(.meters != [])
' | grep . || fail "no balance in the answer of DeepSeek"
