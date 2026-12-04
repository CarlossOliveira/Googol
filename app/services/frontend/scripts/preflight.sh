#!/bin/sh
# Check a running Web server before a demonstration: health, a search through the Gateways, the statistics page and
# the integrations. Prints one line per check and fails if a required one fails.
# Usage:  sh scripts/preflight.sh host:port [https]     (default scheme http; https uses curl -k for a test certificate)
if [ -z "$1" ]; then
    echo "usage: sh scripts/preflight.sh host:port [https]" >&2
    exit 2
fi
base="${2:-http}://$1"
failed=0

check() { # name, expected status, path
    status=$(curl -sk -m 20 -o /dev/null -w "%{http_code}" "$base$3")
    if [ "$status" = "$2" ]; then
        echo "OK    $1"
    else
        echo "FAIL  $1 (got $status, wanted $2)"
        failed=1
    fi
}

check "server answers (/healthz)" 200 /healthz
check "page: index" 200 /
check "page: search" 200 /search
check "page: statistics" 200 /stats
check "search reaches a Barrel (/api/search)" 200 "/api/search?q=teste"

github=$(curl -sk -m 10 "$base/api/github/session")
case "$github" in
    *'"enabled":true'*) echo "OK    GitHub integration is on" ;;
    *) echo "WARN  GitHub integration is off (GITHUB_CLIENT_ID/SECRET empty)" ;;
esac
ai=$(curl -sk -m 30 "$base/api/analysis?q=teste")
case "$ai" in
    *'"enabled":false'*) echo "WARN  AI analysis is off (AI_ENABLED=false)" ;;
    *'"text"'*) echo "OK    AI analysis answers" ;;
    *) echo "WARN  AI analysis did not answer: $ai" ;;
esac

if [ "$failed" -eq 0 ]; then
    echo "READY"
else
    echo "NOT READY"
fi
exit "$failed"
