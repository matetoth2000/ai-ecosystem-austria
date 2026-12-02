# Research workflows

Run these modules from the checkout root with the project environment active.
The [repository map](../README.md#repository-map-and-preservation-boundaries)
lists the study directories and example commands. Historical logs use the module
names in effect when each study ran.

## Why some study code stays under src

The paths below are under `src/ai_ecosystem/calibration/` unless otherwise
indicated. Both frozen company bundles and the saved study manifests refer to
this implementation.

| Files | Consumer |
|---|---|
| `build_company_modeling_dataset.py`, `company_modeling_{common,features,groups,preprocessing,sources}.py` | The dataset builder hashes itself and every sibling matching `company_modeling_*.py`. Company inference uses the common functions, evidence loader, feature builder and leakage groups. The frozen text transformer inherits `FoldPreprocessor`. |
| `company_experiment_features.py`, `company_experiment_metrics.py`, `run_company_model_experiments.py` | The comparison records the `company_experiment_*.py` glob and the runner by name. Both frozen bundles load `ExperimentText` and `NumericBlock` from the features module. |
| `run_company_model_tuning.py`, `company_tuning_{contract,features,metrics}.py`, `attribution_features.py` | The tuning identity names and hashes these siblings. Inference also calls `valid_checkpoint` and `expanded_lexical`. Feature construction uses attribution tokens and headings. |
| `run_company_model_cleanup.py`, `company_cleanup_{contract,features,reporting}.py` | The cleanup identity includes all four source files. Both bundles load `FrozenCompanyScorer` from the features module. The selected bundle also loads `CleanGrounded`. |
| `grounding.py` | The modeling source loader and `notebooks/06_company_calibration_analysis.ipynb` import `ground_lexical_signal`. |
| `acquisition_pool_sampling.py`, `build_acquisition_pool.py`, `fresh_trial_registration.py` | The registration CLI serves both historical pools and the current trial. The trial uses `register_fresh_trial`, `make_frame` and the pool writer functions. |
| `score_company_sample.py`, `company_evidence_selection.py` | The operational scorer resolves legacy company membership with `select_companies`. Profile packaging and the historical evidence builder share `calibration_page_sort_key`. The profiling CLI uses the scorer's `sample_company_ids`. |
| `company_ai_profile_{contract,packages,tokens}.py` | `run_company_profile_batch.py` uses the request contract, package ordering, deduplication and token allocation. Pilot preparation uses the same helpers with older contract versions. |
| `company_ai_profile_costs.py`, `company_ai_profile_responses.py` | Production preparation estimates Batch cost, reporting prices recorded usage, and ingestion parses and validates responses. The pilot and validation studies call the same implementations. |
| `company_profile_batch_files.py`, `company_profile_batch_engine.py`, `run_company_profile_batch.py` | The production and study CLIs share immutable file packing, submission locking, reconciliation and ingestion. The engine dispatches validation by saved workflow and understands the finalized validation run's original manifest and split results. |
| `prompts/company_ai_profile_v{1,2,3,4}.{txt,schema.json}` | `company_ai_profile_contract.prompt_and_schema` resolves files beside the contract module. Production uses v4. Pilot configurations select the earlier versions. |
| `prompts/company_ai_calibration_v1.txt`, `prompts/page_annotation_v1.txt` | The relocated company calibration and page annotation loaders construct these exact paths from the checkout root. |
| `../validation/config.py` | The shared Batch engine loads the API key here. The retention studies also load their validation configuration here. |

The `calibration/` and `validation/` initializers identify the import packages.
Keep saved inputs, bundles, source snapshots and study outputs at their recorded
paths. Source identities belong to the revision that produced each artifact.
