#!/usr/bin/env bash
# Re-run the timestamp tests under UTC, Pacific and Nepal local
# timezones. parseApiTimestampUtc must give identical UTC labels
# in all three; a regression to browser-local parsing of naive
# timestamps (the old +8h PST shift) fails the Pacific run.
# Usage: scripts/test-timezones.sh [path-to-flutter]
set -euo pipefail
FLUTTER="${1:-flutter}"
cd "$(dirname "$0")/../mobile"
for tz in UTC America/Los_Angeles Asia/Kathmandu; do
  echo "== TZ=$tz =="
  TZ="$tz" "$FLUTTER" test test/json_helpers_test.dart
done
