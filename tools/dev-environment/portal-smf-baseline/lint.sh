#!/bin/sh
set -eu

python3 -B -E -c '
import runpy
import sys
from pathlib import Path

try:
    runpy.run_path(sys.argv[1])["verify_lint_source"](Path("/opt/project-dev/source"), *sys.argv[2:])
except (OSError, ValueError):
    sys.exit("Staged lint source could not be verified against the selected committed tree.")
' "$(dirname "$0")/baseline.py" "$1" "$2"
shift 2

lint() {
    root=$1
    shift
    count=$(find "$root" "$@" -type f -name '*.php' -print | wc -l)
    printf '%s PHP files in %s scope\n' "$count" "$LINT_SCOPE"
    find "$root" "$@" -type f -name '*.php' -exec /bin/sh -c '
        status=0
        for file do
            if ! php -l "$file" >/dev/null 2>&1; then
                printf "PHP lint failed (%s): %s\n" "$LINT_SCOPE" "$file" >&2
                status=1
            fi
        done
        exit "$status"
    ' lint {} +
}

php -r 'printf("PHP %s (%s)\n", PHP_VERSION, PHP_SAPI); exit(PHP_VERSION === "7.4.33" ? 0 : 1);'
if [ "${1:-}" = controls ]; then
    fixture=$(mktemp -d)
    trap 'rm -rf -- "$fixture"' EXIT
    export LINT_SCOPE=control
    printf '<?php echo 1;\n' > "$fixture/good.php"
    lint "$fixture"
    printf '<?php echo ( ;\n' > "$fixture/bad.php"
    if lint "$fixture"; then exit 1; fi
    printf '%s\n' 'Valid syntax accepted and invalid syntax rejected.'
    exit 0
fi

cd /opt/project-dev/source
status=0
printf '%s\n' 'Runtime scope excludes archived/, smf-themes/ and tools/.'
export LINT_SCOPE=runtime
if lint . \( -path './archived' -o -path './smf-themes' -o -path './tools' \) -prune -o; then
    printf '%s\n' 'Runtime syntax passed.'
else
    status=1
fi
printf '%s\n' 'Tooling scope includes all tracked PHP under tools/.'
export LINT_SCOPE=tools
if lint ./tools; then
    printf '%s\n' 'Tooling syntax passed.'
else
    status=1
fi
exit "$status"
