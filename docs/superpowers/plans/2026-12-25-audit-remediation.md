# Audit Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the ways in which taxbencher can give misleading benchmark conclusions, close the shell-injection path, and make the tests able to detect such errors.

**Architecture:** Input rules are enforced once, at initialisation. The gold standard and the predictions use one taxdump and one rank table (`bin/taxbencher_taxonomy.py`). Cross-sample pooling uses an explicit group name and ranks classifiers only on samples they share.

**Tech Stack:** Nextflow DSL2, nf-schema, nf-test, Python 3.11/3.12 (pandas, taxopy), CAMI OPAL 1.0.13, GitHub Actions.

**Spec:** `docs/reports/audit-2026-12.md` (finding IDs S, N, T and D refer to it)

## Global Constraints

- Nextflow >= 26.10.0; nf-core template 4.2.1; `nf-core pipelines lint` must stay at 0 failures.
- ASCII only in `.nf` and `.config` files. Modest scientific language in code comments and documentation.
- Tool versions stay fixed: taxpasta 0.7.0, taxopy 0.12.0, cami-opal 1.0.13. No new containers.
- `bin/validate_bioboxes.py` runs in the `python:3.11` image: standard library only.
- New samplesheet columns are optional; existing valid samplesheets keep working, except where Task 1 rejects them on purpose.
- Work on a branch from `dev`. Every behaviour change gets a line under `v1.6.0dev` in `CHANGELOG.md`.
- Update snapshots only after reading the difference, and give the reason in the commit message.

Commands used below:

- Unit tests: `pytest tests/python -q` (needs pandas, taxopy==0.12.0, scikit-learn, plotly, pytest)
- Module test: `nf-test test modules/local/<name> --profile +docker`
- Pipeline test: `nf-test test tests/<name>.nf.test --profile +docker`

On Apple Silicon, containers run under emulation at 1 to 6 minutes per test. The pipeline-level snapshots cannot match there, because MultiQC skips static plots under emulation; use CI for those tests.

## Order

| Phase               | Tasks | Content                                    | Can run in parallel                   |
| ------------------- | ----- | ------------------------------------------ | ------------------------------------- |
| A. Before a release | 1-5   | N1, S1-S4, N5-N7                           | 1 first; 2 before 3; 4 before 5       |
| B. Robustness       | 6-9   | S5-S9, S11, N2-N3, tests and CI            | 6 after 3; 7, 8 and 9 are independent |
| C. Use and release  | 10-12 | taxprofiler tables, documentation, tagging | 10 after 7; 11 after 10; 12 last      |

## Decisions to confirm at review

1. **Merged IDs in the gold standard (Task 3):** the plan stops with an error that gives the repair command. The alternative is silent translation, which is more convenient but changes the user's truth data.
2. **Unresolved taxa (Task 7):** the plan fails above 50 % unresolved abundance by default, adjustable by parameter.
3. **Tags (Task 12):** the plan tags 1.5.0 retrospectively at its release commit; 1.3.x and 1.4.0 are not tagged.

## Review Focus

- A gold standard ID that was deleted, not merged: the run should warn and name the ID, not stop (Task 3).
- A samplesheet where no sample is shared by all classifiers: a ranking is still written, marked as not comparable (Task 5).
- A `variant` given for only some rows of a classifier: those rows form their own group; the others keep the plain classifier name (Task 4).
- Lineage-column input without network access and without `--taxdump`: must keep working and not trigger a download (Task 3).
- A wide table where the requested column is absent: the error lists the available columns (Task 10).

---

## Phase A

### Task 1: Restrict and normalise the classifier field (N1, N5, N7)

**Files:**

- Modify: `assets/schema_input.json`, `subworkflows/local/utils_nfcore_taxbencher_pipeline/main.nf`, `workflows/taxbencher.nf`, `modules/local/taxpasta_standardise/main.nf`
- Create: `tests/input_validation.nf.test`, `assets/test_data/samplesheet_bad_classifier.csv`, `assets/test_data/samplesheet_bad_gtdb_raw.csv`

**Interfaces:**

- Produces: `def taxpastaProfiler(String classifier)` in the utils subworkflow, returning a taxpasta profiler name or `null`; `meta.profiler` on inputs that need standardisation. `meta.classifier` keeps the user's spelling.

- [ ] **Step 1: Write failing tests.** In `tests/input_validation.nf.test` (`nextflow_pipeline`, `config "../conf/test.config"`, `options "-stub"`), override `input` and assert:

```groovy
// "rejects shell characters in classifier": one row with classifier x$(id)
{ assert workflow.failed },
{ assert (workflow.stdout + workflow.stderr).join('\n').contains('Classifier') }
// "rejects GTDB with raw input": .kreport row with taxonomy_db GTDB
{ assert workflow.failed },
{ assert (workflow.stdout + workflow.stderr).join('\n').contains('lineage') }
```

- [ ] **Step 2: Run the tests and see both fail** because the workflow does not reject the input.
- [ ] **Step 3: Change the `classifier` pattern** to `^[A-Za-z0-9._-]+$` and state the allowed characters in `errorMessage`.
- [ ] **Step 4: Implement `taxpastaProfiler`.** Lower-case the name; a name starting with `metaphlan` becomes `metaphlan`; otherwise return the name if it is in `bracken centrifuge diamond ganon kaiju kmcp kraken2 krakenuniq megan6 metaphlan motus`, else `null`.
- [ ] **Step 5: Apply it in the `needs_standardisation` branch.** `null` gives an error naming the label and the supported profilers. `taxonomy_db == 'GTDB'` gives an error saying that GTDB needs taxpasta output with lineage columns. `TAXPASTA_STANDARDISE` uses `meta.profiler ?: meta.classifier`.
- [ ] **Step 6: Add a module test** `taxpasta standardise - profiler from meta` with `classifier: 'MetaPhlAn4', profiler: 'metaphlan'`, asserting success.
- [ ] **Step 7: Run the new pipeline test and the module tests; expect PASS.** Commit: `fix: restrict classifier names and check profiler support at start`

### Task 2: One rank table, including the current NCBI ranks (S2)

**Files:**

- Modify: `bin/taxbencher_taxonomy.py`, `bin/taxpasta_to_bioboxes.py`, `bin/fix_gold_standard.py`
- Test: `tests/python/test_taxonomy.py`

**Interfaces:**

- Produces, in `taxbencher_taxonomy`: `RANK_ALIASES`, `BELOW_SPECIES_RANKS`, `normalise_rank(rank: str) -> str`, `select_rank_nodes(lineage: Lineage, ranks: List[str]) -> Dict[str, Tuple[int, str]]`. Both scripts import them and drop their copies.

- [ ] **Step 1: Write failing tests**

```python
def test_acellular_root_is_the_superkingdom_of_viruses(taxonomy):
    lineage = taxonomy.Lineage([1, 10239, 2559587], ["no rank", "acellular root", "realm"], ["root", "Viruses", "Riboviria"])
    assert taxonomy.select_rank_nodes(lineage, ["superkingdom", "phylum"]) == {"superkingdom": (10239, "Viruses")}

def test_cellular_root_and_kingdom_are_not_superkingdom(taxonomy):
    assert taxonomy.normalise_rank("cellular root") == "cellular root"
    assert taxonomy.normalise_rank("kingdom") == "kingdom"

def test_converter_and_fixer_share_rank_rules(converter, fixer, taxonomy):
    assert converter.normalise_rank("acellular root") == fixer.normalise_rank("acellular root") == "superkingdom"
```

- [ ] **Step 2: Run them; expect FAIL** (`select_rank_nodes` missing).
- [ ] **Step 3: Move the shared definitions** and add `"acellular root": "superkingdom"`. The fixer keeps a small wrapper that resolves the taxid and returns `None` for unknown IDs.
- [ ] **Step 4: Add a conversion test** on a copy of the reduced taxdump extended with 10239 (`acellular root`) and one viral species: 50 E. coli and 50 viral reads give a superkingdom sum of 100 %.
- [ ] **Step 5: Run the unit tests; expect PASS.** `bin/regenerate_test_fixtures.sh` must leave `git diff` empty. Commit: `fix: map the NCBI acellular root to superkingdom for viruses`

### Task 3: One taxdump for gold standard and predictions (S1, N6)

**Files:**

- Modify: `bin/validate_bioboxes.py`, `bin/taxbencher_taxonomy.py`, `modules/local/prepare_taxdump/main.nf`, `modules/local/validate_gold_standard/main.nf`, both `meta.yml` files, `workflows/taxbencher.nf`
- Test: `tests/python/test_validate_and_fix.py`, tests of both modules

**Interfaces:**

- Produces: `validate_bioboxes(input_file, expected_samples=None, taxdump: Optional[Path] = None)` and CLI `--taxdump DIR`; `taxbencher_taxonomy.py download DEST`; `VALIDATE_GOLD_STANDARD(gold_standard, sample_ids, taxdump)`, where `taxdump` may be `[]`.

- [ ] **Step 1: Write failing tests**, reusing the `merged_taxonomy` fixture (move it and `OUTDATED_ECOLI` to `conftest.py`):

```python
def test_merged_gold_taxid_is_an_error_naming_the_current_id(validator, merged_taxonomy, tmp_path):
    ok, errors, _, _ = validator.validate_bioboxes(gold_with_taxid(tmp_path, 99999562), taxdump=merged_taxonomy)
    assert not ok
    assert any("99999562" in e and "562" in e and "fix_gold_standard.py" in e for e in errors)

def test_unknown_gold_taxid_is_a_warning(validator, merged_taxonomy, tmp_path):
    ok, _, warnings, _ = validator.validate_bioboxes(gold_with_taxid(tmp_path, 999999999), taxdump=merged_taxonomy)
    assert ok and any("999999999" in w for w in warnings)

def test_gold_is_not_checked_without_taxdump(validator, tmp_path):
    ok, *_ = validator.validate_bioboxes(gold_with_taxid(tmp_path, 99999562))
    assert ok
```

`gold_with_taxid(tmp_path, taxid)` writes one species row at 100 % with TAXPATH `2|1224|1236|91347|543|561|<taxid>`.

- [ ] **Step 2: Run them; expect FAIL** (unexpected argument `taxdump`).
- [ ] **Step 3: Implement the check** with the standard library: read `merged.dmp` into a dict and the IDs of `nodes.dmp` into a set, and check only when `@TaxonomyID` starts with `NCBI` or is absent. Report each ID once.
- [ ] **Step 4: Let `PREPARE_TAXDUMP` download when no archive is given.** Input `[]` runs the `download` subcommand. The version tuple records the md5 of `nodes.dmp` in both cases.
- [ ] **Step 5: Wire the workflow.** Run `PREPARE_TAXDUMP` if `--taxdump` is set, or if any NCBI input is raw or lacks an `id_lineage` header column. Pass its output to `VALIDATE_GOLD_STANDARD` and `TAXPASTA_TO_BIOBOXES`; pass `[]` otherwise.
- [ ] **Step 6: Add module tests:** a gold standard with a merged ID fails and stderr contains the current ID; a pipeline stub run with lineage-column input and no `--taxdump` runs no `PREPARE_TAXDUMP` task.
- [ ] **Step 7: Run unit, module and pipeline tests; expect PASS.** Commit: `fix: check gold standard taxonomy IDs against the taxdump used for predictions`

### Task 4: Pool classifier variants, with a two-sample test (S4, T6)

**Files:**

- Modify: `assets/schema_input.json`, `workflows/taxbencher.nf`, `bin/summarise_benchmark.py`
- Create: `conf/test_multisample.config` (register the profile in `nextflow.config`), `assets/test_data/samplesheet_multisample.csv`, `assets/test_data/gold_standard_multisample.bioboxes`, `tests/multisample.nf.test`
- Modify: `bin/regenerate_test_fixtures.sh` to build the new gold standard
- Test: `tests/python/test_summarise_benchmark.py`

**Interfaces:**

- Produces: optional samplesheet column `variant` (pattern `^[A-Za-z0-9._-]+$`, `meta.variant`); the pooled name is `<classifier>_<variant>`, or `<classifier>` when empty. It is passed through the existing `meta.classifiers`.

- [ ] **Step 1: Create the fixture.** Samples `sA` and `sB`, each with the realistic truth. Rows per sample: `kraken2` variant `dbA` (`realistic_kraken2.tsv`), `kraken2` variant `dbB` (`realistic_centrifuge.tsv`), and `metaphlan` without variant (`realistic_metaphlan.tsv`).
- [ ] **Step 2: Write the failing pipeline test** `two samples are pooled per classifier variant`. Read `benchmark_summary/benchmark_summary.tsv` and assert:

```groovy
{ assert workflow.success },
{ assert species.collect { row -> row.classifier }.toSet() == ['kraken2_dbA', 'kraken2_dbB', 'metaphlan'] as Set },
{ assert species.every { row -> row.n_samples == '2' } }
```

where `species` holds the rows with rank `species` and metric `Completeness`.

- [ ] **Step 3: Run it; expect FAIL** (unknown column, or six groups with n = 1).
- [ ] **Step 4: Add the schema column and build the pooled name** in the `groupTuple` map in `workflows/taxbencher.nf`.
- [ ] **Step 5: Keep the label fallback in `load_metrics`** for repeated classifiers without a variant, and log a warning that names the classifier and recommends the `variant` column. Assert the warning with `capsys`.
- [ ] **Step 6: Run the tests; expect PASS.** Commit: `feat: samplesheet variant column to pool databases and settings over samples`

### Task 5: Rank classifiers on shared samples (S3)

**Files:**

- Modify: `bin/summarise_benchmark.py`, `docs/output.md`
- Test: `tests/python/test_summarise_benchmark.py`

**Interfaces:**

- Consumes: the pooled `classifier` column from Task 4.
- Produces: `shared_samples(data: pd.DataFrame) -> List[str]`; `rank_classifiers(summary, summary_rank, n_ranked: int = 0, comparable: bool = True)`; new ranking columns `n_samples_ranked` and `comparable` (`yes`/`no`). `_summary.tsv` still uses all samples.

- [ ] **Step 1: Write failing tests**

```python
def test_ranking_uses_only_shared_samples(summariser, tmp_path):
    # A: easy 0.95, hard 0.30; B: easy 0.80
    ranking = ranking_for(summariser, tmp_path, {"easy": {"A": .95, "B": .80}, "hard": {"A": .30}})
    top = ranking[ranking["metric"] == "Overall (mean rank)"].iloc[0]
    assert top["classifier"] == "A"
    assert top["n_samples_ranked"] == 1 and top["comparable"] == "yes"

def test_ranking_without_shared_samples_is_marked(summariser, tmp_path):
    ranking = ranking_for(summariser, tmp_path, {"s1": {"A": .9}, "s2": {"B": .8}})
    assert set(ranking["comparable"]) == {"no"}

def test_median_differs_from_mean(summariser, tmp_path):
    summary = summary_for(summariser, tmp_path, {"s1": {"A": .1}, "s2": {"A": .2}, "s3": {"A": .9}})
    row = summary[summary["metric"] == "Completeness"].iloc[0]
    assert row["median"] == pytest.approx(.2) and row["mean"] == pytest.approx(.4)
```

The helpers write one wide table per sample with the value in Completeness, Purity and F1 score at species rank, then call the script's functions as `main()` does.

- [ ] **Step 2: Run them; expect the first two to FAIL.**
- [ ] **Step 3: Implement.** Compute the ranking from the summary of the shared samples. If there are none, use all samples, set `comparable` to `no` and log a warning.
- [ ] **Step 4: Add direction tests** for Bray-Curtis distance and Weighted UniFrac error (the lower value ranks first).
- [ ] **Step 5: State the number of shared samples in the MultiQC table description, and describe the columns in `docs/output.md`.** Run unit tests and the `benchmark_summary` module tests; expect PASS. Commit: `fix: rank classifiers on the samples they have in common`

---

## Phase B

### Task 6: Accept CAMI gold standards and align the per-taxon table (S5, S6, S7, S11)

**Files:**

- Create: `bin/cami_profile.py`, `tests/python/test_cami_profile.py`
- Modify: `bin/validate_bioboxes.py`, `bin/fix_gold_standard.py`, `bin/comparative_analysis.py`, `docs/output.md`

**Interfaces:**

- Produces: `read_blocks(path) -> List[ProfileBlock]`, with `ProfileBlock.headers: Dict[str, str]`, `.columns: List[str]`, `.rows: List[Dict[str, str]]`, `.errors: List[str]`; standard library only. All three scripts use it.

- [ ] **Step 1: Write failing tests** with small hand-written profiles that copy the CAMI layout: rows lacking the last optional column, strain `29524.1`, and no `@TaxonomyID`:

```python
def test_cami_layout_is_valid(validator, cami_like):
    ok, errors, warnings, _ = validator.validate_bioboxes(cami_like)
    assert ok, errors
    assert any("TaxonomyID" in w for w in warnings)

def test_short_row_missing_a_required_column_is_an_error(validator, cami_missing_percentage): ...  # ok is False
def test_n_m_taxid_above_strain_rank_is_an_error(validator, cami_nm_species): ...                  # ok is False
def test_comparison_keeps_short_rows(comparer, cami_like): ...                                     # superkingdom row present
```

- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement the reader and switch the three scripts to it.** Columns after `PERCENTAGE` are optional. `N.M` identifiers are allowed at strain rank, as the last TAXPATH element. The fixer passes such rows through unchanged with a warning.
- [ ] **Step 4: Limit the per-taxon table to ranks present in the gold standard.** Test: a species-only gold standard and a complete, correct prediction give one TP and no FP; the log names the skipped ranks.
- [ ] **Step 5: State in the HTML report and `docs/output.md`** that the per-taxon table uses unfiltered, unnormalised profiles whatever the `--opal_*` settings.
- [ ] **Step 6: Run unit tests and the three module tests; expect PASS.** Commit: `fix: accept CAMI gold standards and compare only ranks present in the truth`

### Task 7: Report conversion quality (S8, S9)

**Files:**

- Modify: `bin/taxpasta_to_bioboxes.py`, `modules/local/taxpasta_to_bioboxes/main.nf` and `meta.yml`, `workflows/taxbencher.nf`, `nextflow.config`, `nextflow_schema.json`, `conf/modules.config`, `docs/output.md`
- Test: `tests/python/test_taxpasta_to_bioboxes.py`

**Interfaces:**

- Produces: `<label>_conversion_qc.tsv` with columns `label, classified, unclassified_pct, unresolved_pct, above_rank_pct`; module output `qc`; parameter `--max_unresolved_pct` (number, 0 to 100, default 50) and the matching script option `--max-unresolved-pct`.

- [ ] **Step 1: Write failing tests:** 900 of 1000 reads on unknown IDs raises `RuntimeError` mentioning `90.0`; the same input with `max_unresolved_pct=100` succeeds; 100 E. coli reads plus 900 in taxid 0 writes `unclassified_pct` 90; in clade mode, an unresolved top-level entry of 60 % leaves the other taxon at 40 %, not 100 %.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.** All percentages use total input as the denominator. In clade mode, derive the top level from `CLADE_MODE_TOTAL` when an unresolved ID prevents its calculation.
- [ ] **Step 4: Collect the QC files into one MultiQC table** (`collectFile` with `keepHeader: true`, name `taxbencher_conversion_qc_mqc.tsv`).
- [ ] **Step 5: Run the tests, review snapshot changes, expect PASS.** Commit: `feat: report unclassified and unresolved shares per profile`

### Task 8: Keep exit statuses and explain the OPAL F1 failure (N2, N3)

**Files:**

- Modify: `main.nf` and tests of `taxpasta_standardise`, `taxpasta_to_bioboxes`, `opal_per_sample`

- [ ] **Step 1: Write a failing OPAL module test** `no shared taxa explains the failure`: the prediction and gold standard have no taxon in common. Assert `process.failed` and that stderr contains `no true positives`.
- [ ] **Step 2: Run it; expect FAIL** (only the generic list is printed).
- [ ] **Step 3: Replace each wrapper** with this form and end the error branch with `exit $status`:

```bash
status=0
opal.py ... 2>&1 | tee opal.log || status=$?
if [ "$status" -ne 0 ]; then
```

- [ ] **Step 4: In the OPAL error branch,** test `opal.log` for `'F1 score'] not in index` and print that no profile has true positives at any rank, with the usual causes: different taxonomy versions or the wrong sample.
- [ ] **Step 5: Remove the unused `meta.filter`, `meta.normalize`, `meta.rank`** and change the existing OPAL test to use `ext.args`.
- [ ] **Step 6: Check the status directly** with `bash -euo pipefail -c 'status=0; sh -c "kill -9 \$\$" | tee /dev/null || status=$?; exit $status'`; expected status 137. Run the three module tests; expect PASS. Commit: `fix: preserve tool exit status so that retries work`

### Task 9: Tests and CI that can detect these errors (T2-T5, T7-T11)

**Files:**

- Modify: `tests/default.nf.test`, `tests/multisample.nf.test`, `tests/python/*`, module negative tests, `nf-test.config`, `.github/workflows/{nf-test,python-tests,linting}.yml`
- Delete, after comparing the pairs: the redundant one of `fix_linting.yml`/`fix-linting.yml` and of `linting_comment.yml`/`pr-comment.yml`

- [ ] **Step 1: Assert known values** for species rank in the `test_realistic` test, read from `opal/<sample>/results.tsv`. The values were calculated from the profiles without OPAL (Centrifuge: L1 taken from OPAL; recalculate it by hand first):

| Profile file               | Completeness | Purity | L1 norm error |
| -------------------------- | ------------ | ------ | ------------- |
| `realistic_kraken2.tsv`    | 0.9          | 0.5    | 0.497947      |
| `realistic_metaphlan.tsv`  | 0.9          | 0.5    | 0.500772      |
| `realistic_centrifuge.tsv` | 0.9          | 0.5    | 0.494767      |

Use a tolerance of 1e-5.

- [ ] **Step 2: Add parameter tests** at pipeline level: `opal_ranks = 'phylum,genus'` gives no species rows in `results.tsv`; `include_unclassified = true` lowers the superkingdom sum below 100 for an input with taxid 0.
- [ ] **Step 3: Assert the reason in module failure tests** by adding a check on `process.stderr` for the relevant message.
- [ ] **Step 4: Close the unit test gaps:** log2 ratio of 50 % observed to 25 % expected is 1.0; `validate_bioboxes.py --strict` returns a non-zero status for an invalid file; the converter CLI honours `--abundance-mode` and `--include-unclassified`.
- [ ] **Step 5: Correct the CI definitions:**
  - `python-tests.yml`: install `scikit-learn` and `plotly`; run with `-rs` and fail if any test is skipped.
  - `nf-test.yml`: `confirm-pass` needs `[nf-test-changes, nf-test]`; the shard action exits 1 on unexpected output; run conda on pull requests to `dev` as well (singularity stays on `main`).
  - Test and lint workflows: add `permissions: contents: read`, with extra scopes only for jobs that need them.
  - `nf-test.config` triggers: add `conf/modules.config`, `conf/base.config`, `assets/test_data/**`, `modules/local/**/environment.yml`.
- [ ] **Step 6: Check the gate.** On a scratch branch, make the shard step fail; `confirm-pass` must fail. Then revert.
- [ ] **Step 7: Commit:** `test: assert known metric values and close CI gaps`
- [ ] **Step 8 (maintainer, GitHub settings):** protect `main` and `dev`; require `confirm-pass`, pytest and lint; set the default workflow token to read.

---

## Phase C

### Task 10: Read multi-sample taxpasta tables (D1, N4)

**Files:**

- Modify: `assets/schema_input.json`, `workflows/taxbencher.nf`, `bin/taxpasta_to_bioboxes.py`, `modules/local/taxpasta_to_bioboxes/main.nf`
- Test: `tests/python/test_taxpasta_to_bioboxes.py`, `tests/multisample.nf.test`

**Interfaces:**

- Produces: optional samplesheet column `count_column` (pattern `^[A-Za-z0-9._-]+$`, `meta.count_column`); script option `--count-column NAME` (default `count`). Several rows may refer to the same file.

- [ ] **Step 1: Write failing tests:** a wide table with columns `taxonomy_id, s1, s2` and `count_column="s2"` gives the same profile as a single-sample file with the s2 counts; a missing column exits with an error listing `s1, s2`; a `.tsv.gz` file converts to the same profile as its uncompressed form.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.** Rename the selected column to `count` directly after reading. In `isStandardisedProfile`, strip a `.gz` suffix, read the header through a gzip stream, and accept `taxonomy_id` plus either `count` or `meta.count_column`. For a remote file, read the header as well; if this fails, log a warning and use the extension.
- [ ] **Step 4: Give a specific error** when a table has `taxonomy_id` but neither `count` nor `count_column`, naming the column to add.
- [ ] **Step 5: Add a pipeline test** with one wide table used by two samples. Run; expect PASS. Commit: `feat: accept multi-sample taxpasta tables from taxprofiler`

### Task 11: Correct the documentation (D2-D7, N9)

**Files:**

- Modify: `docs/raw-inputs.md`, `docs/usage.md`, `docs/troubleshooting.md`, `docs/README.md`, `docs/output.md`, `README.md`, `CLAUDE.md`, `bin/validate_profiler_format.py`, `modules/local/opal_per_sample/meta.yml`
- Delete: `docs/local_testing.md`, after moving still valid content to `docs/development/testing.md`
- Create: `tests/python/test_docs.py`

- [ ] **Step 1: Write failing tests:**
  - every fenced `csv` samplesheet in `docs/` and `README.md` has the required columns of `assets/schema_input.json` and only known columns;
  - every relative link in `docs/`, `README.md` and `CLAUDE.md` resolves;
  - `validate_profiler_format.py` accepts every file in `assets/test_data/profiler_outputs/`, called with its profiler.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Rewrite the raw input table** with the command that produces each accepted file, checked against the taxpasta profiler pages: Bracken `-o` table; `centrifuge-kreport`; `rma2info` for MEGAN6; DIAMOND `--outfmt 102`; `kaiju2table`; `ganon report`.
- [ ] **Step 4: Add a taxprofiler section** using `--run_profile_standardisation` and `count_column`, and a species-only truth example using `fix_gold_standard.py --fill-higher-ranks --taxdump`. State that the helper scripts need a clone and an environment with pandas and taxopy.
- [ ] **Step 5: Remove outdated statements** listed under D5 to D7, and add `--outdir` to every example command. Mark reports older than October 2026 as superseded at the top; do not rewrite them. Transliterate the non-ASCII characters in the two Nextflow files.
- [ ] **Step 6: Run `pytest tests/python -q` and `nf-core pipelines lint`; expect PASS and 0 failures.** Commit: `docs: correct input formats, examples and outdated statements`

### Task 12: Release (T1)

Tags and releases are public. Each step needs the maintainer's approval.

- [ ] **Step 1: Find the 1.5.0 commit** on `main` and check that `manifest.version` there is `1.5.0`: `git show origin/main:nextflow.config | grep -n version`.
- [ ] **Step 2: Tag it `v1.5.0`** and publish a GitHub release with the changelog text, and with the known limits S1 to S4 stated.
- [ ] **Step 3: Mark v1.2.0 and earlier** in the README as not suitable for use, with a link to the October audit.
- [ ] **Step 4: Release 1.6.0** when phases A and B are merged and the full CI matrix has passed on the pull request to `main`. Add a tag step to the release checklist in `docs/CONTRIBUTING.md`.

---

## Deferred

These need their own design, and most depend on phase A: CAMI profiles as direct predictions (suggested next), recording sequence versus taxonomic abundance, isolation of failing profiles, runtime and memory columns, precision-recall curves, confidence intervals, GTDB from raw output, sylph and sourmash adapters, and OPAL 1.0.14 once it is on Bioconda. S10 and S12 are covered by documentation only; a detection rule for S10 needs data from more profilers.
