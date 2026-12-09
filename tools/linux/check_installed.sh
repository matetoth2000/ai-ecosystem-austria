#!/bin/sh
# Run in a disposable Linux guest with only the wheel, verifier and private input mount.
set -eu
if [ "$#" -ne 2 ]; then
    echo "usage: $0 /absolute/path/to/venv /absolute/path/to/private-trial" >&2
    exit 2
fi
venv=$(realpath "$1")
reference=$(realpath "$2")
verifier=$(realpath "$(dirname "$0")/verify_runtime.py")
work=$(mktemp -d /var/tmp/ai-runtime-XXXXXX)
printf 'Disposable outputs: %s\n' "$work"
sudo systemd-run --wait --pipe --collect --quiet \
    -p User="$(id -un)" -p NoNewPrivileges=yes -p PrivateNetwork=yes -p ProtectSystem=strict \
    -p ProtectHome=yes -p PrivateTmp=yes -p BindPaths="$work" \
    -p BindReadOnlyPaths="$reference $venv $verifier" -p WorkingDirectory="$work" \
    -E TMPDIR="$work" -E HOME="$work" -E MPLCONFIGDIR="$work/mpl" \
    "$venv/bin/python" -IBu "$verifier" --reference "$reference" --work "$work/output"
