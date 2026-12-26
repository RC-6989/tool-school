#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
school() { python3 -m tool_school --work "${TOOL_SCHOOL_WORK:-runs/demo}" "$@"; }
school import services
school generate --seed 42
school review samples/approvals.json
school split --seed 42
school check
school evaluate --fixture
school report --fixture
school report --fixture --html
printf '\nOpen %s/fixture-heldout.html in your browser.\n' "${TOOL_SCHOOL_WORK:-runs/demo}"
