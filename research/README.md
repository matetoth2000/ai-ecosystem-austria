# Research workflows

Run these modules from the checkout root with the documented project environment active. Production stage commands are in the [batch runbook](../docs/run_one_batch.md).

| Directory | Preserved work |
|---|---|
| `lexical_page_scoring/` | Historical Markdown-backed page scorer, knowledge bases and LLM review. |
| `page_annotation_and_retrieval/` | Annotation samples, prompts, locked retrieval and page-model studies. |
| `retention_validation/` | Historical URL retention validation and diagnostic reports. |
| `company_model_studies/` | Company calibration, cohort construction, model comparison, tuning, cleanup and bundle migration. |
| `profile_validation/` | Earlier profiling prompts, token-count experiments, overlap review, validation Batch manifests and holdout reports. |

## Production bundle migration

From the checkout root, activate the constrained Mac Python environment and run the following command once. Both the original private selected bundle and its frozen overlap dataset must be present.

```bash
PYTHONHASHSEED=0 python -m research.company_model_studies.migrate_selected_model
```

The tool checks the original completion marker and each named file before deserialization. It maps four serialized class names to inference classes in `ai_ecosystem.company_scoring.model` and writes a new directory at `data/interim/production_models/cleaned_grounded_combined/`. It verifies the frozen overlap inventory, reloads the result and refuses an existing output. For a second verification use `--destination` with a new directory. A fixed Python hash seed makes the fitted sets serialize reproducibly in the documented environment.

| Artifact | Verified SHA-256 |
|---|---|
| Original selected `model.joblib` | `a4ffdbd82b373f94df3f167799dc9f4da00d4f00dd137697633580c0629fbe43` |
| Migrated selected `model.joblib` | `42a2f7507fbb15c5c38f2c21712b95879b1646d2e801bd1af89dc486701cc176` |
| Frozen overlap dataset manifest | `b5d2bec43dc57b87a28b88fdeaddf822ecba69d6bfc561809966c974e87e8e83` |

The private `migration.json` records the file digests and class mapping. `manifest.json` retains the original training provenance, feature order and aliases. The scorer loads the four context tables from the dataset path in the fitted bundle and verifies their checksums.

## Historical source identities

Use tag `mac-pipeline-verified-20261127` (commit `5ff36b104a3fdcaf6df606810eab24321a5f8bc1`) for the verified Mac pipeline and its original dual-model command. Load original joblib files in a **separate Python process** with that revision's `src/` first on its import path. They refer to the former `ai_ecosystem.calibration` classes. Preserve both originals under `data/interim/calibration/company_model_experiments/company_ai_relevance_cleanup_v3/frozen/` for the private 649-company comparison on Linux.

The company study runners hash named siblings and filename globs. Their implementations remain together under `company_model_studies/`. The saved identities give the following checks against this checkout.

| Study | Evidence and reproduction source |
|---|---|
| Cleanup v3 | All 14 source digests match, including the independent verification snapshot. The relocated runner reproduces the saved identity with `python -m research.company_model_studies.run_company_model_cleanup --validate-only`. |
| Comparison v1 | Four of five current source digests match. The run's private `source_snapshot/` contains the exact five files, including its earlier `run_company_model_experiments.py`. |
| Tuning v2 | Eight of ten current digests match. Use the private ten-file `source_snapshot/` for its earlier `company_tuning_metrics.py` and `run_company_model_tuning.py`. |
| Company dataset v1 | Five of six current digests match. The manifest identifies an earlier `company_modeling_sources.py`. An exact Git revision or matching source snapshot for that loader has yet to be established. Use the frozen tables for inference. |

Use the snapshots as an overlay in a separate historical checkout when reproducing those fits. Keep the saved manifests and hash checks in place. The compatibility links under `config/` preserve paths recorded by the company study sources, the calibration notebook, page-model configurations and the lexical knowledge-base configuration. Versioned prompts live with their study, except for the deployed v4 prompt and schema shared with profiling.

To verify the saved independent validation Batch offline from the current checkout:

```bash
python -m research.profile_validation.run_ai_profile_validation_batch \
  --run-dir data/interim/calibration/ai_profile_validation_batch_v2_final dry-run
```
