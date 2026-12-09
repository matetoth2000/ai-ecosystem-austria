# Linux numerical parity and CI — 6.2b

On 8 December 2026 the Debian arm64 replay reproduced the two 6.2a score differences. Both come from floating-point feature normalization. The five selected companies and complete request JSONL matched the verified Mac trial. The original exact comparison returned exit 1 on the two scores. The accepted limits below apply to the frozen verification commands.

## Where the scores first diverge

The 100-company comparison used the same immutable Mac export on both systems. Ordered membership, evidence and its file digests matched after removing the temporary root prefix from the evidence-hash keys. The sorted text and title documents, states, reasons, predictive eligibility and all 285 raw lexical columns matched.

Of 76 raw numeric columns, only `availability_log_pages` differed. Six companies had two or thirteen usable pages. The two platforms' `math.log1p` results differed by one binary64 step, at most 4.44e-16. Neither of the two companies with a changed **score** was among those six.

For the two score changes, the first observed divergence was the **first per-page sparse L2 normalization** in `FrozenText.transform`. The unnormalized body and title TF-IDF matrices had identical values, indices and row pointers. For each page, we traversed the stored row in order, computed its squared norm two ways, took its square root, and divided the identical weights by it:

- `s = fma(w, w, s)` reproduced every Mac normalized value.
- `s = s + (w * w)`, with two separately rounded binary64 operations, reproduced every Linux normalized value.

| Trial score | First normalization, different body / title entries | Absolute score difference | Cutoff outcome on both |
|---|---:|---:|---|
| A | 492 / 33 | 4.440892098500626e-16 | Below |
| B | 3,313 / 26 | 2.220446049250313e-16 | Selected |

These arithmetic reconstructions identify the rounding behavior without attributing it to a particular compiler instruction. Across all 63 processable trial rows the final sparse matrix had shape 63 × 96,322 and identical indices and pointers. Of 181,710 stored values, 45,760 differed, over 56 rows, by at most 2.22e-16. Coefficients and intercepts matched exactly. Recomputing `X @ coef + intercept` on the Mac separately with each platform's matrix reproduced all 63 scores of that platform exactly. The final decision function introduced no further observed difference.

## Private 649-company comparison

Both original trusted scorers loaded from their original bundles using the source from `mac-pipeline-verified-20261127`. Each platform independently prepared all 649 IDs, body/title documents, numeric features, lexical features and states. They matched exactly. A fresh process loaded the migrated selected bundle and reused that platform's prepared inputs.

| Model, Mac versus Linux | Exact / different numeric scores | Max absolute difference | Median absolute difference, all scored / differing only | Minimum distance to selected-model cutoff |
|---|---:|---:|---:|---:|
| Original reference logistic | 442 / 34 | 1.7763568394002505e-15 | 0 / 4.440892098500626e-16 | 0.0510321335645095 |
| Original selected | 422 / 54 | 8.881784197001252e-16 | 0 / 1.6653345369377348e-16 | 0.025122363059890795 |
| Migrated selected | 422 / 54 | 8.881784197001252e-16 | 0 / 1.6653345369377348e-16 | 0.025122363059890795 |

- Each comparison preserved all **173 unscored positions** and all 476 scored positions. Across all pairs of scored companies, the direction of every comparison and all 127 tied pairs were identical for each model. No prediction crossed the zero decision boundary.
- The selected model put the same 145 companies at or above the frozen cutoff on each system. The reference model has no deployment cutoff. Its distance in the table is a numerical comparison only.
- Original versus migrated on the **same platform** was exact for all 476 scores and all 173 missing positions on both Mac and Linux.
- For both historical models, fitted coefficients, intercepts and transformed sparse index structures matched exactly. Each transformed matrix had 602,719 differing entries, maximum absolute difference 2.00e-15. Replaying the final sparse product and intercept on the Mac reproduced all 476 scores from each platform's matrix for each model.

### Numerical environment

| | Mac control | Linux control |
|---|---|---|
| OS, CPU, Python | macOS 15.0 arm64, CPython 3.11.14, Clang 17 | Debian 12 AArch64, glibc 2.36, CPython 3.11.2, GCC 12.2 |
| NumPy / SciPy / scikit-learn | 2.4.6 / 1.17.1 / 1.9.0 | Same three versions |
| BLAS | NumPy and SciPy linked to Apple Accelerate. Their build metadata reports the library version as unknown. | NumPy OpenBLAS 0.3.31.188.0 and SciPy OpenBLAS 0.3.30, pthreads, neoversen1, three threads each |
| Thread settings in traced production processes | LLVM libomp reported eight threads. OPENBLAS_NUM_THREADS=3 was set. | libgomp reported three threads. OPENBLAS_NUM_THREADS was unset. |

OMP_NUM_THREADS and MKL_NUM_THREADS were unset in both processes. The normalization experiment above used the actual sparse inputs and does not rely on the BLAS library names to explain the difference.

### Approved acceptance rule

Keep exact, same-platform model migration checks. For cross-platform regression on **these frozen fixtures**, use an inclusive absolute-error bound with zero relative tolerance. The smallest bounds covering the observed values are 2⁻⁵¹ for the 100-company selected replay, 2⁻⁵⁰ for the 649-company selected scorer and 2⁻⁴⁹ for the 649-company reference scorer. Record counts and maxima even when a bound passes. Treat any larger difference as a regression requiring investigation.

Require exact ordered IDs, states, reasons, eligibility, unscored positions, ranking and ties, cutoff selections and request contents. A selection flip fails even within the numerical bound. Apply the existing full-precision `score >= cutoff` rule on each platform. A future company within the observed error of the cutoff could receive different decisions. For such a disagreement, preserve the full-precision results and adjudicate against the reference run. These measured bounds give no population-wide error guarantee. The production scorer continues to use the original fitted model and full-precision cutoff.

## Linux replay, relocation and CI

The independent 100-company replay matched 61 of 63 numeric scores and all 37 unscored positions. The closest Linux score to the cutoff was 0.10945466280135954 away. The five requests matched the Mac JSONL byte for byte (SHA-256 `3e206f48fa7347f6942b9f8663707dee64ac5606ee0efba1c560cdecb76747bd`). Five saved responses produced two KEEP, three EXCLUDE and zero unresolved.

A copied preparation resumed with the original Linux evidence root. Resume rejected identical files at a different root because absolute text paths contribute to the source identity. With evidence access removed, offline dry-run and reporting, mocked status and ingestion from saved responses all worked from the copy. The three Linux reports were byte-identical across the move. The JSON retained the original Batch-file path. Compared with Mac, the JSON also differed on the two scores, the CSV differed only on those scores, and the Markdown matched.

The [GitHub Actions workflow](../.github/workflows/linux-runtime.yml) specifies Ubuntu 24.04 ARM64 and Python 3.11. It builds and installs the wheel in separate environments and prepares the checksum-verified public tokenizer before the offline phase. The sparse checkout excludes research. The tests run as an unprivileged user outside the checkout with a private network namespace, disposable storage, and read-only installed inputs. The tiny logistic model, hashed context tables, development identities, websites and Batch responses are synthetic. CI uses no private cohort or model. Production Batch safeguard tests use the shared mock provider independently of research tests.

The build, clean install, 123 public tests and six-stage smoke test passed locally on Debian ARM64. The full isolated Mac suite passed 377 tests with zero skips. The hosted Ubuntu runner still needs its first execution after the workflow is published. Both Linux targets use ARM64. Ubuntu runner libraries and Python patch versions can differ from the pinned Debian reference.

## Repeating the private cohort check

Use private read-only inputs and disposable outputs under the same OS-level isolation as the [Linux runtime verification](linux_runtime.md). Run each command below in a fresh process. Supply the trusted tag's `src/`, the private `company_ai_relevance_v1` dataset, the original cleanup `frozen/` directory and the migrated `cleaned_grounded_combined/` directory. The intermediate joblib file contains private evidence. Keep it inside the disposable workspace and load only the file generated by the preceding command.

```bash
python tools/linux/frozen_cohort.py historic --tag-src "$TAG_SRC" --dataset "$DATASET" \
  --original "$ORIGINAL_FROZEN" --output "$OUTPUT"
python tools/linux/frozen_cohort.py migrated --model "$MIGRATED_MODEL" --output "$OUTPUT"
```

Compare the two sets of score CSVs locally:

```bash
python tools/linux/frozen_cohort.py compare --mac "$MAC_OUTPUT" --linux "$LINUX_OUTPUT"
```
