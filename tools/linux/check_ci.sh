#!/bin/sh
# Stage just the public fixture tests. ProtectHome hides the Actions checkout.
set -eu
venv=$(realpath "$1")
cache=$(realpath "$2")
repo=$(cd "$(dirname "$0")/../.." && pwd)
python_lib=$("$venv/bin/python" -I -c 'import sys; print(sys.base_prefix + "/lib")')
stage=$(mktemp -d /var/tmp/ci-input-XXXXXX)
work=$(mktemp -d /var/tmp/ci-output-XXXXXX)
trap 'rm -rf "$stage" "$work"' EXIT
mkdir "$stage/tests"
for name in acquisition_domain_guard acquisition_performance acquisition_pool acquisition_schema \
    classification company_profile_batch extraction_schema fresh_trial_registration homepage_discovery html_fetcher \
    import_sample run_acquisition run_extraction; do
    cp "$repo/tests/test_$name.py" "$stage/tests/"
done
cp "$repo/tests/company_profile_fixtures.py" "$repo/tools/linux/test_frozen_scores.py" "$stage/tests/"
cp "$repo/tools/linux/ci_fixture.py" "$repo/tools/linux/verify_runtime.py" "$repo/tools/linux/frozen_scores.py" "$stage/"
sudo systemd-run --quiet --collect --wait --pipe -p User="$(id -un)" \
    -p NoNewPrivileges=yes -p PrivateNetwork=yes -p PrivateTmp=yes -p ProtectSystem=strict \
    -p ProtectHome=yes -p BindPaths="$work" -p BindReadOnlyPaths="$venv $stage $cache" \
    -p WorkingDirectory="$work" -E LD_LIBRARY_PATH="$python_lib" -E TMPDIR="$work" -E HOME="$work" -E TIKTOKEN_CACHE_DIR="$cache" \
    "$venv/bin/python" -IBu "$stage/ci_fixture.py" --tests "$stage/tests" --cache "$cache"
