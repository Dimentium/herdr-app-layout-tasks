#!/bin/sh
# The providers that Pi used in the last 24 hours on this computer, with the time of the last answer:
# { "anthropic": "2026-12-27T14:57:38.421Z" }, one or more lines. Herdr sees only that an agent is Pi; the
# files of its sessions name the provider of each answer. Reads nothing else from them. Needs jq.
PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin"
[ -d "$HOME/.pi/agent/sessions" ] || exit 0

# The last line of a file can be half written: `fromjson?` passes over it.
find "$HOME/.pi/agent/sessions" -name '*.jsonl' -mtime -1 -exec jq -Rnc '
    (now - 86400 | todate) as $after
    | reduce (inputs | fromjson? | select(.type == "message" and .message.provider != null and .timestamp > $after)) as $m
        ({}; .[$m.message.provider] |= ([., $m.timestamp] | max))
' {} +
