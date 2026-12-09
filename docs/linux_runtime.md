# Linux production runtime

The 6.2a reference runtime uses Debian 12 (bookworm), AArch64 and distro CPython 3.11.2. The wheel contains the six production stages, SQLite schema, two configuration templates, v4 prompt and JSON response schema. It contains no private inputs. The Linux environment is recorded in [the installed constraints](../constraints/linux-debian12-arm64-py311.txt). Build tooling used pip 25.3, setuptools 80.9.0 and wheel 0.45.1.

## Build and install

Run these commands in a clean Debian arm64 build environment with `python3-venv` installed. Start at the checkout root. The build only needs `pyproject.toml`, `src/ai_ecosystem/`, `config/config.yaml` and `config/company_profiling.yaml`. The output is a Python wheel. Its numerical dependencies include platform-specific binaries installed separately.

```bash
repo=$PWD
python3 -m venv /var/tmp/runtime-build
build=/var/tmp/runtime-build/bin/python
"$build" -m pip install pip==25.3 setuptools==80.9.0 wheel==0.45.1
SOURCE_DATE_EPOCH=1770000000 "$build" -m pip wheel --no-build-isolation --no-deps -w "$repo/dist" "$repo"
python3 -m venv /var/tmp/runtime-env
v=/var/tmp/runtime-env/bin/python
"$v" -m pip install pip==25.3 setuptools==80.9.0
"$v" -m pip install --only-binary=:all: -c "$repo/constraints/linux-debian12-arm64-py311.txt" \
  "$repo/dist/ai_ecosystem_austria-0.1.0-py3-none-any.whl[pipeline]"
"$v" -m pip check
```

The verified wheel SHA-256 is `07708e80e6a79e913c3fb6b4665d199bf21f7ac289884110ac28848f2891ee2e`. The first build used the Mac pins as installation constraints and recorded the actual Linux closure after installation. Downloading dependencies requires network access. The acceptance run works offline.

## Data root and private inputs

From outside the checkout, set `AI_ECOSYSTEM_ROOT` to an absolute, writable data directory. Copy the installed templates there before invoking the [six production commands](run_one_batch.md).

```bash
export AI_ECOSYSTEM_ROOT=$(mktemp -d)
mkdir "$AI_ECOSYSTEM_ROOT/config" "$AI_ECOSYSTEM_ROOT/db"
cp /var/tmp/runtime-env/share/ai-ecosystem/config/*.yaml "$AI_ECOSYSTEM_ROOT/config/"
```

The default working database is `db/ai_ecosystem.sqlite` under that root. For a registered batch, supply its working database. Ordinary discovery, acquisition and extraction write under the data root. For verification, use a disposable database. Keep the following private inputs outside the wheel, and expose the model, context, policy, evidence and tokenizer to replay through read-only mounts.

| Relative location | Contents |
|---|---|
| `data/interim/production_models/cleaned_grounded_combined/` | Complete migrated bundle. Compare the model SHA-256 with `migration.json` and the [recorded migration checksum](../research/README.md#production-bundle-migration). |
| `data/interim/calibration/company_modeling_datasets/company_ai_relevance_v1/` | Manifest, config snapshot and companies, company_websites, pages and contents Parquet files. The trial registration fixture also uses websites.parquet. |
| `data/interim/calibration/company_score_analysis/independent_validation_holdout_v1/policy_freeze.json` | Exact frozen selection policy. |
| `data/extracted/` | The text and metadata referenced by the trial database. |
| `TIKTOKEN_CACHE_DIR` | Persistent directory containing the verified o200k_base cache entry. |

## Repeat the offline checks

On the Mac, with the research database quiescent, export to a **new private directory**. Use authorized local storage. The export includes company records, evidence and saved provider responses. It opens the source SQLite file in immutable read-only mode. The exported SQLite projection is for this scoring replay only.

```bash
python3 -B tools/linux/export_mac_trial.py /path/to/private/trial
```

Use a clean disposable Linux guest. Make the exported directory available at `/mnt/reference/trial` read-only. Copy `check_installed.sh`, `verify_runtime.py` and `frozen_scores.py` from `tools/linux/` to `/mnt/checks`. The user running the verifier needs read permission on the reference files. Leave the research checkout, credentials and original frozen bundles outside the guest.

```bash
cd /
sh /mnt/checks/check_installed.sh /var/tmp/runtime-env /mnt/reference/trial
```

The launcher uses systemd to create a private network namespace, protect the filesystem, and bind the input and installed environment read-only. It prints the disposable output location. The verifier checks the six installed modules by name, supplies mocked website and Batch replies, then replays the saved 100-company scores and raw responses. It compares all retained CSV fields in order, selection and complete request bytes. The verifier reports the count and size of accepted score differences. A difference greater than 2⁻⁵¹, a changed cutoff decision, a ranking or tie change, or a mismatch in exact fields or requests gives a nonzero exit.

## 6.2a results, 2026-12-04

The installed Debian wheel passed all six help checks and a six-stage fixture with 100 registered companies. One mocked website produced one extraction and one profile request. Ingestion marked a deliberately missing reply unresolved. The repeat wheel build matched byte for byte and `pip check` passed. No live website or provider requests were made during acceptance.

The saved Mac replay matched row order, IDs, states, reasons and predictive-content flags across all 100 companies. Of 63 processable companies, 61 scores matched exactly. All 37 unscored positions matched. The original 6.2a exact-score check returned exit code 1 after the other comparisons finished. The 6.2c rerun passed under the approved numerical bound.

| Trial score | Absolute difference | Cutoff outcome on both systems |
|---|---:|---|
| A | 4.440892098500626e-16 | Below |
| B | 2.220446049250313e-16 | Selected |

Both systems selected the same five company IDs. The complete JSONL matched SHA-256 `3e206f48fa7347f6942b9f8663707dee64ac5606ee0efba1c560cdecb76747bd`. Ingesting the five saved responses yielded two KEEP, three EXCLUDE and zero unresolved.

| Relocation check | Observed behavior |
|---|---|
| Copy preparation and mock submission state, move the original run aside, resume with the original Linux evidence root | Resume succeeded. |
| Resume the copy from a different data root pointing to identical evidence bytes | Resume rejected the source identity mismatch. Evidence path strings contribute to the preparation hash. |
| Remove evidence access, then dry-run, check mocked status, ingest, and regenerate reports from the copy | All succeeded. JSON, CSV and Markdown matched the first Linux reports byte for byte. The JSON retained the original prepared Batch-file path. |
| Compare Linux reports to the saved Mac reports | Markdown matched byte for byte. The company results include the two score differences. The JSON preparation records the Linux Batch-file location. |

The 6.2a checks ran on local Debian ARM64. Live AWS execution remains in 6.3.

The [6.2b numerical comparison and CI results](linux_numerical_parity.md) identify where the two score differences arise and record the approved regression limits and the closeout checks.
