#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
case "${1:-cinema}" in
  cinema) workspace=runs/demo; seed=42; predictions=samples/predictions.json ;;
  support) workspace=runs/support; seed=7; predictions=samples/support/predictions.json ;;
  *) echo "Usage: sh scripts/demo.sh [cinema|support]" >&2; exit 2 ;;
esac
workspace=${TOOL_SCHOOL_WORK:-$workspace}
school() { python3 -m tool_school --work "$workspace" "$@"; }

if [ "${1:-cinema}" = support ]; then
    school import services samples/support/services
else
    school import services
fi
school generate --seed 42
school review samples/approvals.json
if [ "${1:-cinema}" = support ]; then
    school review samples/support/approvals.json
fi
school split --seed "$seed"
school check
school evaluate --fixture --predictions "$predictions"
school report --fixture
school report --fixture --html
printf '\nOpen %s/fixture-heldout.html in your browser.\n' "$workspace"
