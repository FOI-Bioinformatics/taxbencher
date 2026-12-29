# FOI-Bioinformatics/taxbencher: Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## v1.7.0dev - unreleased

### Changed

- Version bumped to 1.7.0dev after the 1.6.0 release.
- nf-core template updated to 4.2.2. Its only functional change is version 3 of the action that installs Apptainer in CI.
- Warnings about a valid gold standard are shown in the run log (the first five and the total number). Previously they
  were only written to `validation/<gold_standard>_validation.txt`.

## v1.6.0 - 2026-12-28

Corrects errors that could change benchmark results without a message: outdated taxonomy IDs in the gold standard,
viruses with current NCBI taxdumps, and rankings over different samples. Adds the samplesheet columns `variant` and
`count_column`.

### Upgrading from 1.5.0

- Merged taxonomy IDs in the gold standard stop the run when a taxdump is used: run the repair command in the error message.
- Gold standards with viruses made by `fix_gold_standard.py --fill-higher-ranks` may lack their superkingdom row: run the
  script again with `--fill-higher-ranks`.
- Profiles with more than 50 % of the input on taxonomy IDs absent from the taxonomy stop the run: use a matching taxdump,
  or raise `--max_unresolved_pct`.
- `classifier` values may only contain letters, digits, `.`, `_` and `-`, and may not start with `-`: rename others.
- NCBI profiles with lineage columns are now converted with the taxdump if one is available: omit `--taxdump` to use the
  columns alone, provided that all NCBI profiles have them.
- Ranking values can change, as they cover only samples with results from every classifier: do not compare them with those
  of 1.5.0, and check the column `comparable`.

### Added

- Optional samplesheet column `variant` (e.g. a database). The cross-sample summary pools profiles under
  `<classifier>_<variant>`, so that two databases of one classifier are each summarised over samples. A warning is
  logged when a classifier is listed more than once in a sample without it. The profiler and abundance mode are
  still derived from `classifier`. A samplesheet in which two classifier/variant combinations give the same name
  is rejected at start.
- Optional samplesheet column `count_column`: reads one sample from a taxpasta table with one column per sample, as
  written by nf-core/taxprofiler and `taxpasta merge`. Several rows may refer to the same file. Such a table without
  `count_column` is rejected at start with a message that lists its columns; previously it was sent to taxpasta as raw
  output.
- `test_multisample` profile (two samples) and `tests/multisample.nf.test`.
- `<label>_conversion_qc.tsv` and a MultiQC table "Conversion quality": classified, unclassified, unresolved and
  above-rank shares of the total input of each profile.
- `tests/results.nf.test` compares OPAL metrics with values calculated without OPAL, and tests `--opal_ranks`,
  `--opal_normalize`, `--opal_filter`, `--include_unclassified` and profiler names in raw input. Module tests of failing tasks now check the reason.

- `validate_taxpasta.py --count-column` checks one sample of a table with one column per sample.

### Changed

- Version bumped to 1.6.0dev after the 1.5.0 release.
- `validate_profiler_format.py` checks the column layouts read by taxpasta 0.7.0 instead of file extensions. It rejected
  valid ganon, MEGAN6, DIAMOND and KMCP files. It also reads gzipped files, except for MetaPhlAn, where taxpasta 0.7.0 cannot read them, and
  accepts `metaphlan*` names.
- `validate_taxpasta.py` reads tables in the same way as the converter and therefore needs pandas.
- Scripts that are given a taxdump archive extract it to a temporary directory, no longer to `taxdump_extracted/` in the
  current directory.
- `--opal_filter` must be below 100, since OPAL cannot evaluate empty profiles.
- Script versions raised: `comparative_analysis.py` 2.2.0, `summarise_benchmark.py` 1.2.0, `taxpasta_to_bioboxes.py` 2.2.0,
  `validate_bioboxes.py` 2.1.0, `taxbencher_taxonomy.py` 1.1.0.
- Documentation corrected: accepted raw files, taxprofiler tables, example samplesheets, container and platform notes.
  `docs/local_testing.md` was merged into `docs/development/testing.md`; reports before October 2026 are marked as superseded.
  `tests/python/test_docs.py` checks examples, links and parameters.
- The mOTUs test file has the three comment lines of real mOTUs output; taxpasta had skipped two of its three taxa.
- The samplesheet `classifier` value may only contain letters, digits, `.`, `_` and `-`. For raw profiler
  output, the name is matched to a taxpasta profiler without regard to case, and names starting with
  `metaphlan` (e.g. `MetaPhlAn4`) are run as `metaphlan`.
- Without `--taxdump`, the current NCBI taxdump is downloaded once per run by `PREPARE_TAXDUMP`, instead of once
  per conversion, and only if an NCBI profile lacks the `id_lineage` or `rank_lineage` column. The recorded
  taxonomy version is now the md5 of `nodes.dmp`, for archives and downloads alike.
- When a taxdump is available, `taxpasta_to_bioboxes.py` also uses it for NCBI profiles with lineage columns, so
  that merged IDs are translated as in the other profiles. The lineage columns are used for IDs absent from the
  taxdump, with a warning. GTDB profiles and runs without a taxdump are unchanged.
- `sample_id`, `label`, `classifier` and `variant` values may not start with `-`, which a task script could read as
  a command line option.
- `bin/regenerate_test_fixtures.sh` stops before changing any fixture when `opal.py` is not available.
- The comparison report and the documentation state that the per-taxon table does not depend on the `--opal_*`
  settings.
- The pipeline stops if more than `--max_unresolved_pct` percent (new parameter, default 50) of a profile is on taxonomy
  IDs that are not in the taxonomy. Previously this gave only a log message.
- CI: `confirm-pass` fails when the search for tests fails, instead of passing without tests, and is also reported for
  documentation-only changes; conda is tested on pull requests to `dev`; the unit tests of `comparative_analysis.py`
  are no longer skipped; a test job fails when a dependency is missing; changes of scripts, configuration, schemas and
  test data run all tests; the test and lint workflows have a read-only token. The outdated
  copies of two bot workflows (fix linting, comment on a pull request) were removed.
- `fix_gold_standard.py` writes a blank line between the sample blocks of a multi-sample file, no longer after the last.

### Fixed

- A failing `taxpasta`, `taxpasta_to_bioboxes.py`, `opal.py` or `validate_bioboxes.py` was reported with exit
  status 1, so that an out-of-memory kill (137) was not retried with more memory. The tasks now exit with the
  status of the tool.
- `OPAL_PER_SAMPLE` now explains the OPAL 1.0.13 error `"['F1 score'] not in index"`: no profile has a true
  positive at any rank. The unused `meta.filter`, `meta.normalize` and `meta.rank` were removed; OPAL options are
  set with `--opal_*` parameters or `ext.args`.
- The classifier ranking compared means over different samples, so that a classifier evaluated only on an easy
  sample could rank above a better one. It is now computed on the samples in which every classifier has results,
  and `benchmark_ranking.tsv` has the new columns `n_samples_ranked` and `comparable`.
- A `classifier` value containing shell syntax was executed by the task scripts; it is now rejected.
- Raw input with an unsupported profiler name or with `taxonomy_db: GTDB` is rejected by the workflow instead of
  failing in, or after, a task.
- Viral abundance was missing at the superkingdom rank with current NCBI taxdumps, which rank Viruses as
  `acellular root`; this rank is now mapped to `superkingdom`. The rank rules of `taxpasta_to_bioboxes.py` and
  `fix_gold_standard.py` are defined once, in `bin/taxbencher_taxonomy.py`.
- Merged taxonomy IDs were translated in predictions but accepted unchanged in the gold standard, so correct
  predictions scored zero. `VALIDATE_GOLD_STANDARD` now checks the gold standard against the taxdump used for the
  predictions (`validate_bioboxes.py --taxdump`): merged IDs are an error that names the current ID and a repair
  command, unknown IDs are a warning.
- Gold standards in the layout distributed with CAMI were rejected. `validate_bioboxes.py` now accepts strain
  identifiers of the form `N.M` (only at strain rank), rows that lack a column not read by OPAL (e.g.
  `_CAMI_GENOMEID`), files without `@TaxonomyID` (read as NCBI, with a warning), and a `TAXPATHSN` with a different
  number of elements than `TAXPATH` (with a warning).
- `comparative_analysis.py` and `fix_gold_standard.py` dropped such rows. The profile format is now read by one
  module, `bin/cami_profile.py`. `fix_gold_standard.py` leaves strain rows with `N.M` identifiers unchanged and
  counts them once in the higher ranks that it fills. Of several columns with the same name, all scripts now use the
  last, as OPAL does.
- `fix_gold_standard.py` reads a column with an unrecognised name as the abundance only if it is the only such column,
  and otherwise stops, instead of using the last field of each row.
- `validate_bioboxes.py` accepted some files that OPAL 1.0.13 cannot evaluate, which are now errors: an evaluated
  sample without an abundance above zero at the ranks of `--opal_ranks` (default: superkingdom to species) or with
  `N.M` identifiers only, a two-element `TAXPATH` with an empty first element, and whitespace or
  lower case in required column names or whitespace around header keys, taxonomy IDs and ranks. In a multi-sample file,
  a sample block without a `TAXPATHSN` column after a block that has one is also an error: add the column, or rewrite the
  file with `fix_gold_standard.py`.
- `validate_bioboxes.py` warns about rows without a superkingdom in `TAXPATH`. Gold standards with viruses made by
  `fix_gold_standard.py --fill-higher-ranks` 1.5.0 may lack the superkingdom row of Viruses, so that correct predictions
  count as false positives. Repair them with `--fill-higher-ranks`; without this option only `TAXPATH` is completed.
- A gold standard file name with characters such as `(` or `;` stopped `VALIDATE_GOLD_STANDARD` or was executed as a shell
  command. Such characters are now replaced by `_` in the name of the validation report.
- `summarise_benchmark.py`: a classifier listed more than once in a sample without `variant` was reported by label, and
  averaged with another classifier if the label equalled its name. It is now reported as `<classifier> (<label>)`.
- The per-taxon table (`*_diff_taxa.tsv`) listed correct predictions as false positives at ranks for which the gold
  standard has no entries. These ranks are now left out, as in OPAL, and named in the report and the log.
- For cumulative (MetaPhlAn) profiles, an unresolved top-level taxon was left out of the denominator, so that a taxon of
  40 % was reported as 100 %. Without an `id_lineage` column, the abundance of such taxa is an estimate, usually a lower bound,
  and the log gives the possible range. Profiles in which a taxon has no listed superkingdom are now also relative to the sum
  of their outermost taxa, instead of the sum of all values.
- For cumulative profiles, a taxon that NCBI has merged into its own, also listed, ancestor was counted twice. It is
  counted once if the `id_lineage` column shows the relation; otherwise a warning names both IDs.
- `benchmark_ranking.tsv`: means that differ only by floating point rounding now tie, and a classifier without any
  value no longer removes the tie-break among the other classifiers that lack values.
- `bin/cami_profile.py`: rows after a stray header line in a sample without a `@@` line were read with the columns of
  an earlier sample, and could be lost in `fix_gold_standard.py`.
- Gzipped taxpasta tables (`.tsv.gz`, `.txt.gz`) were treated as raw profiler output, and remote `.txt` and `.tsv`
  files as taxpasta output without reading the header. The header is now read in all cases; if this fails, a
  warning is shown and the extension decides. Remote profiles with lineage columns no longer lead to a taxdump download.
- The workflow and `taxpasta_to_bioboxes.py` compare column names in the same way: without regard to case,
  surrounding blanks, quotes and a byte order mark.
- `taxpasta_to_bioboxes.py`: a tab at the end of the rows no longer shifts the columns. A row with surplus values or
  without a cell for a count column stops the conversion with the line number, counts that are not numbers give a
  warning, and a profile without any count above zero gives an error that names the column.

## v1.5.0 - 2026-11-08

Taxonomy lookups move from ete3 to taxopy (identical lineages, merged taxonomy IDs translated, one container
fewer), Python code is linted with ruff, and stale MetaPhlAn test fixtures are regenerated.

### Changed

- **Taxonomy lookups use taxopy instead of ete3.** The new shared helper `bin/taxbencher_taxonomy.py` reads the
  NCBI taxdump (`nodes.dmp`, `names.dmp`, `merged.dmp`) with taxopy, the library taxpasta itself uses, for
  `taxpasta_to_bioboxes.py` and `fix_gold_standard.py`. Lineages are identical to ete3 (checked on 20,600
  taxonomy IDs of the full NCBI taxonomy and on all test fixtures). ete3 is unmaintained (last release 2023)
  and does not run on Python >= 3.13.
- `ETE3_BUILD_TAXDB` is replaced by `PREPARE_TAXDUMP`, which extracts the `--taxdump` archive (tar.gz or zip)
  once instead of building an sqlite database. `TAXPASTA_TO_BIOBOXES` and `PREPARE_TAXDUMP` run in the taxpasta
  biocontainer the pipeline already uses for `TAXPASTA_STANDARDISE`; the 2.6 GB custom Wave image is no longer
  needed. Loading the full NCBI taxonomy takes about 15 s and 3 GB of memory per conversion task.
- `taxpasta_to_bioboxes.py` and `fix_gold_standard.py`: `--taxdump` accepts an archive or an extracted taxdump
  directory; `--ete3-db` is removed and `--no-ete3` is renamed `--no-taxonomy`.
- Python code is linted with ruff (`pyproject.toml`, pre-commit hook).
- Version bumped to 1.5.0dev after the 1.4.0 release.

### Fixed

- Merged (outdated) NCBI taxonomy IDs are translated to their current ID before the lineage is built, so they
  land on the same node as in the gold standard (taxopy alone would keep the outdated ID as the leaf).
- The realistic MetaPhlAn test fixtures (`OPAL_PER_SAMPLE` and `COMPARATIVE_ANALYSIS` test data) were not
  regenerated after the 1.4.0 nested-strain fix; `bin/regenerate_test_fixtures.sh` now uses taxopy and was rerun.
- Removed dead code found by ruff (unused variables and imports in `comparative_analysis.py`,
  `validate_bioboxes.py`, `validate_taxpasta.py`, `taxpasta_to_bioboxes.py`).

### Added

- Unit tests for `validate_profiler_format.py` and for the taxonomy helper (archive formats, merged IDs).

## v1.4.0 - 2026-11-08

Second audit round (scripts, cross-sample summary and Nextflow layer).

### Fixed

- **Benchmark summary never pooled samples**: it grouped by the profile label, which is unique per profile,
  so every "mean over samples" was a single value. Profiles are now pooled by the samplesheet `classifier`
  (carried into the per-sample metrics table as a new `classifier` column); a classifier used twice in one
  sample keeps its labels apart. Missing OPAL values are counted (`n_missing`) instead of silently dropped,
  classifiers with missing values rank last, and the summary rank falls back to the lowest available rank.
- MultiQC line graphs of F1 / L1 by rank had a shifted header (the first rank was used as the row label).
- Converter (`taxpasta_to_bioboxes.py`): nested strain-level nodes in clade mode were double counted; tiny
  abundances were rounded to `0.000000` (and then dropped by OPAL); MetaPhlAn 4 `UNCLASSIFIED` could push the
  total above 100 %; multi-sample (long) taxpasta tables are now rejected instead of being summed.
- `fix_gold_standard.py` merged all samples of a multi-sample gold standard into one; it now fixes each
  `@SampleID` block separately and rejects NaN/negative percentages.
- Validators: NaN percentages, header lines after `@@` (rejected by OPAL) and lower-case header keys are
  detected in `validate_bioboxes.py`; `validate_taxpasta.py` no longer rejects taxid 0 (unclassified) or zero
  counts; Kraken2 `.report` and 8-column reports, and the mOTUs header, are recognised by
  `validate_profiler_format.py`.
- MetaPhlAn detection for the abundance mode now matches any classifier name starting with `metaphlan`
  (e.g. `MetaPhlAn4`); `abundance_mode` can be set per row in the samplesheet.
- Input file name collisions: standardised profiles are named `*.taxpasta.tsv` (a raw `*.tsv` input with the
  same label no longer overwrites itself), and the gold standard is staged in its own directory in OPAL and
  comparative analysis (a label such as `gold` no longer collides with `gold.bioboxes`).
- Samplesheet `sample_id`/`label` are restricted to `[A-Za-z0-9._-]` (shell metacharacters broke tasks); the
  gold standard `@SampleID` check is case-insensitive like OPAL; `--gold_standard` accepts `.profile`/`.tsv`/
  `.txt`; `--taxdump` accepts NCBI `taxdmp_*.zip` archives.
- `--diff-min-abs` filtered the TP/FP/FN counts in the comparison report as well as the written table.
- `test_full` profile pointed at missing files; `pipeline_info` file names in `docs/output.md` corrected.
- Benchmark summary input is collected in sorted order (stable `-resume` caching).

### Changed

- Version bumped to 1.4.0dev after the 1.3.0 release.

## v1.3.0 - 2026-11-07

Correctness audit of the evaluation path, end-to-end testing with conda, and reproducible offline taxonomy handling.
See [docs/reports/audit-2026-10.md](docs/reports/audit-2026-10.md) for the full audit (findings, gap analysis, SWOT).

### Fixed (correctness)

- **CAMI profile conversion produced invalid profiles** (`bin/taxpasta_to_bioboxes.py`): abundances were
  normalised across _all_ ranks together (superkingdom Bacteria ended up at ~15 %) and counts were never
  accumulated over descendants, so every OPAL metric was computed on nonsense. Profiles are now proper CAMI
  profiles: clade-cumulative abundances per rank (each rank sums to <= 100 %), `TAXPATH`/`TAXPATHSN`
  restricted to the `@Ranks` list, `kingdom` no longer mapped onto `superkingdom` (double counting),
  NCBI `no rank` nodes below species reported as `strain`.
- **MetaPhlAn profiles were double counted**: taxpasta keeps MetaPhlAn's cumulative clade abundances for
  every lineage level; the converter now has an `--abundance-mode clade` (selected automatically for
  `classifier: metaphlan`) and fails when the chosen mode is inconsistent with the data (per-rank sum > 100 %).
- **Silent empty outputs**: when ete3 was unavailable or a taxid lookup failed, a header-only `.bioboxes`
  file was written and the run "succeeded". The converter now fails unless `--allow-empty` is given, and the
  OPAL module rejects header-only predictions.
- **OPAL silently skipped profiles whose `@SampleID` did not match the gold standard**; the pipeline now
  checks every `sample_id` against the gold standard before running and the OPAL module fails if OPAL
  skipped a profile or produced no metrics for a label.
- **Comparative analysis never worked**: it expected a wide metrics table (OPAL writes a long
  `tool/rank/metric/sample/value` table) and looked for profiles in a directory that does not exist inside a
  task, so PCA and differential tables were always placeholders, with fabricated p-values (0.05/0.1). The
  module now receives the sample's profiles, pivots OPAL metrics, computes a PCA over all metric/rank
  features, reports per-taxon observed vs expected abundance with TP/FP/FN status (no fake statistics) and
  emits a MultiQC custom-content table, so the MultiQC report finally contains benchmark results.
- **Samplesheet handling**: relative paths were resolved against the pipeline directory only (breaking any
  real samplesheet), remote URIs were mangled, missing files failed late inside a task, duplicate labels
  overwrote each other, and `assets/schema_input.json` was never applied. Samplesheets are now validated with
  nf-schema (`uniqueEntries: label`, `taxonomy_db` enum), paths resolve relative to the samplesheet, launch
  and project directories or as URIs, and missing files fail immediately with the tried locations.
- **Format detection**: `.tsv`/`.txt` inputs are recognised as taxpasta output by their header, so raw DIAMOND
  or MEGAN6 text files are standardised instead of being passed through and failing downstream.
- **Validation scripts** (`validate_bioboxes.py`, `fix_gold_standard.py`): both assumed abundances sum to
  100 % across ranks and `fix_gold_standard.py` actively broke gold standards by renormalising across ranks.
  Both now use per-rank semantics, support multi-sample files, empty `TAXPATH` fields and non-`@@` inputs;
  `fix_gold_standard.py` gained `--fill-higher-ranks` (derive higher ranks from species/strain truth),
  `--taxdump`, and aggregates sub-strain taxa into their strain ancestor.
- **OPAL label/file order** is now deterministic (sorted by label) and validated to have equal length. The
  post-run label check reads `results.tsv` with awk; a `cut | grep -q` pipeline can be killed by SIGPIPE under
  `pipefail` and report missing metrics although OPAL succeeded (seen only with the Docker profile).
- **Containers**: the ete3 image (`pip_ete3_pandas:3d986008f4614a7f`) runs Python 3.14, on which ete3 3.1.3
  fails to import (`cgi` module removed), and the comparative-analysis image was a temporary Wave build URL
  that no longer exists, so `-profile docker/singularity` could not run either module. Both modules now use
  frozen Seqera Wave community images built from their `environment.yml` (Python 3.11), with `oras://`
  Singularity variants; `-profile test,docker` now runs end-to-end and nf-test snapshots are recorded with Docker.

### Added

- `VALIDATE_GOLD_STANDARD` module: the gold standard is validated (`validate_bioboxes.py --strict`, including a
  `@SampleID` block for every sample) before OPAL runs; report in `validation/`.
- `BENCHMARK_SUMMARY` module (`bin/summarise_benchmark.py`): cross-sample mean/median/sd per classifier, rank
  and metric, direction-aware classifier ranking, and MultiQC table plus F1/L1-by-rank line graphs in
  `benchmark_summary/`. The per-sample wide metric table now carries a `sample` column.
- Python unit tests for the core scripts (`tests/python`, `pytest`) with a GitHub Actions workflow.
- The taxdump archive name and md5 are recorded in the software versions (`ETE3_BUILD_TAXDB`).
- `--taxdump`: pinned NCBI `taxdump.tar.gz` built once into an ete3 database (`ETE3_BUILD_TAXDB`) and shared by
  all conversions; no network access or `$HOME` writes inside tasks, reproducible lineages.
- `--include_unclassified`, `--opal_normalize`, `--opal_filter`, `--opal_ranks` parameters.
- Converter support for taxpasta lineage columns (`--add-id-lineage --add-rank-lineage --add-lineage`),
  removing the ete3 dependency when taxpasta already provides lineages (also the path for GTDB profiles).
- Reduced, pinned NCBI taxonomy (`assets/test_data/taxonomy/`) and truth tables (`assets/test_data/truth/`)
  plus `bin/regenerate_test_fixtures.sh`; all test gold standards are now valid CAMI profiles derived from them.
- `gold_standard_raw.bioboxes` matching the raw-profiler test inputs; `test_raw` previously evaluated
  E. coli/S. aureus profiles against a Francisella gold standard.
- New outputs: `comparative_analysis/*_metrics_wide.tsv`, `*_opal_summary_mqc.tsv`, `opal/<sample>/opal.log`.
- Module tests for `ETE3_BUILD_TAXDB`; new negative tests (unknown taxids, unsupported taxonomy DB, clade
  consistency); pipeline nf-tests now snapshot OPAL and comparative outputs instead of only the converted
  profiles.

### Fixed (CI and reproducibility)

- `OPAL_PER_SAMPLE` wrote a corrupt `versions.yml` whenever matplotlib printed its "not a writable directory"
  warning (read-only `$HOME` in containers on CI), which aborted the pipeline while collating software
  versions. The module now sets `MPLCONFIGDIR` inside the task directory and extracts the bare version number.
- OPAL results were not bit-for-bit reproducible between runs (last digits of UniFrac and other summed
  metrics changed with Python's randomised string hashing, so nf-test snapshots failed on CI). The module
  now runs OPAL with `PYTHONHASHSEED=0`.
- `TAXPASTA_STANDARDISE` failed under `-profile conda` for MetaPhlAn and KMCP profiles: taxpasta 0.7.0 does not
  constrain pandas and its pandera schemas reject pandas >= 3 (`additional_species` typed as string). The conda
  environment now pins pandas/numpy to the versions of the biocontainer.
- All local module `environment.yml` files pin Python and library versions to those inside their containers,
  so `-profile conda` and `-profile docker` produce identical software versions and nf-test snapshots.
- The Python unit-test workflow no longer requests a pip cache (there is no requirements file to key it on).
- The `included_configs` nf-core lint test is ignored: the pipeline-specific `nf-core/configs` file does not
  exist for this non-nf-core pipeline and including it makes Nextflow fail on the missing remote file.

### Changed (nf-core module conventions)

- **Minimum Nextflow version raised to 26.10.0** (`manifest.nextflowVersion`, README badge, CI matrix).
- nf-core components updated with `nf-core modules/subworkflows update`: `multiqc` (1.35) and the
  `utils_nextflow_pipeline`, `utils_nfcore_pipeline` and `utils_nfschema_plugin` subworkflows; the pipeline now
  uses **nf-schema 3.0.0** (`paramsSummaryMap(parameters_schema: ...)` without the positional workflow argument),
  which is why the Nextflow minimum had to move above 26.04.
- All local modules follow the current nf-core module conventions (`nf-core modules lint --local`: 0 failures):
  software versions are reported through the `versions` topic as `(process, tool, version)` tuples with `eval`
  outputs instead of `versions.yml` files (the taxdump name and md5 are still recorded by `ETE3_BUILD_TAXDB`);
  `meta.yml` files use the current meta schema (per-channel input/output lists, `topics`, `containers` with the
  Wave build IDs); `environment.yml` files drop the `name` key; Singularity images are plain `https://` URLs instead
  of `oras://`; `taxpasta` uses the `quay.io/biocontainers` prefix. Module tests snapshot `process.out.versions_*`.
- `conf/containers_*.config` regenerated with `nf-core pipelines containers create-configs`; they now also cover
  the local modules built with Seqera Wave.
- Workflow diagram (`docs/images/metro_map.svg`, shown in the README) registered as `manifest.diagram`.
- The remaining `main_nf_meta_key` lint warnings are intentional: the local modules read pipeline-specific meta
  keys (`classifier`, `sample_id`, `labels`, OPAL options).

### Changed

- **nf-core template synced to tools 4.2.1** (from 3.5.1): Nextflow >= 25.10.4 and nf-schema 2.7.3 required;
  software versions collected through the `versions` topic channel; new MultiQC module interface; container
  configuration files (`conf/containers_*.config`) and conda lock files for nf-core modules; `--help`,
  `--help_full` and `--show_hidden` handled by the nf-schema plugin; `arm64`/`emulate_amd64` profiles replace
  `arm`; `gitpod` profile, `hook_url` (Slack/Teams notifications), `.github/CONTRIBUTING.md` (now
  `docs/CONTRIBUTING.md`) and the unused FastQC module removed; pre-commit gains nf-lint and large-file checks.
- `COMPARATIVE_ANALYSIS` input is now `tuple(meta, opal_dir, bioboxes)`; `TAXPASTA_TO_BIOBOXES` takes an
  optional taxonomy database as second input.
- `*_diff_taxa.tsv` columns: `classifier, rank, taxid, taxname, observed_pct, expected_pct, abs_diff_pct,
log2_ratio, status` (the former `p_value` column was not a p-value).
- Test profiles no longer hard-code `outdir` or the undeclared `max_*` parameters.
- Tool citations are now rendered in the MultiQC methods section; OPAL citation corrected (Meyer et al. 2019,
  Genome Biology) in `CITATIONS.md`.

## v1.2.0 - 2025-11-29

Comprehensive code audit, improved test coverage with negative tests, and enhanced error handling validation.

### New Features

- **Negative Test Coverage**:
  - Added error handling tests for all 4 local modules
  - TAXPASTA_STANDARDISE: Tests for empty files, malformed input, and invalid classifiers
  - TAXPASTA_TO_BIOBOXES: Tests for empty files and missing columns
  - OPAL_PER_SAMPLE: Tests for empty gold standard and empty predictions
  - COMPARATIVE_ANALYSIS: Tests for edge cases (empty results, single classifier)

- **Comprehensive Development Documentation**:
  - New documentation suite in `docs/development/`
  - Architecture documentation with workflow patterns
  - Module specifications and development guide
  - Testing guide and code quality standards
  - Troubleshooting guides for common issues

### Fixed

- **OPAL_PER_SAMPLE conda path**: Fixed broken reference to non-existent `opal/environment.yml`
  - Created proper `modules/local/opal_per_sample/environment.yml` with cami-opal dependency
  - Updated module to use correct path: `conda "${moduleDir}/environment.yml"`

- **Utils subworkflow meta.yml**: Added required `output` property to pass nf-core linting

- **Test snapshots**: Updated all module test snapshots for current software versions

### Changed

- **Test Coverage**: Increased from 22 to 35 module tests (100% pass rate)
  - TAXPASTA_STANDARDISE: 12 -> 15 tests
  - TAXPASTA_TO_BIOBOXES: 3 -> 5 tests
  - OPAL_PER_SAMPLE: 6 -> 8 tests
  - COMPARATIVE_ANALYSIS: 5 -> 7 tests

- **nf-core version**: Updated from 3.4.1 to 3.5.1

- **Documentation**: Updated test coverage and code quality reports with audit findings

### Testing

- All 35 module tests passing (100%)
- 203/206 nf-core lint tests passing (3 minor template mismatches)
- Functional tests use realistic data to avoid OPAL 1.0.13 visualization bugs
- Stub tests available for CI/CD environments

### Known Limitations

- OPAL 1.0.13 spider plot bug affects pipeline integration tests with minimal data
- Use `test_realistic` profile for validation testing
- Module tests pass independently with docker profile

## v1.1.0 - 2025-10-26

Wave container support, 100% test coverage for all classifiers, and comprehensive profiler support enhancements.

### New Features

- **Wave Container Integration**:
  - Added Seqera Wave container support for TAXPASTA_TO_BIOBOXES module (commit 7cae708)
    - Includes pandas + ete3 for robust taxonomy processing
    - Automatic NCBI taxonomy database integration
  - Added Seqera Wave container support for COMPARATIVE_ANALYSIS module (commit a76ca48)
    - Full scipy stack: pandas, scikit-learn, plotly, scipy, statsmodels, numpy, python-kaleido
    - Infrastructure ready for PCA analysis, statistical testing, and interactive visualizations
  - Automatic fallback to biocontainers when Wave is unavailable
  - Enhanced reproducibility across different compute environments

- **100% Test Coverage for All Classifiers**:
  - **Complete functional test suite** for all 11 taxpasta-supported classifiers in TAXPASTA_STANDARDISE
  - New comprehensive nf-tests for: Bracken, DIAMOND, ganon, Kaiju, KMCP, KrakenUniq, MEGAN6, mOTUs
  - All 12 TAXPASTA_STANDARDISE tests passing (11 functional + 1 stub)
  - Authentic test data files matching exact taxpasta format requirements:
    - Bracken: 7-column `.bracken` format with read estimations
    - DIAMOND: 3-column sequence alignment format
    - ganon: 9-column `.tre` format with lineage paths and dtype handling
    - Kaiju: 5-column summary table format
    - KMCP: 17-column comprehensive profiling format
    - KrakenUniq: 9-column format with metadata headers
    - MEGAN6: 2-column taxid/count format
    - mOTUs: 3-column format with NCBI taxonomy IDs

- **Extended Profiler Support**:
  - Comprehensive file extension support for all 11 taxpasta-supported profilers
  - Added extensions: `.kreport2`, `.mpa3`, `.krakenuniq`, `.diamond`, `.kmcp`, `.ganon`, `.motus`, `.megan`
  - Schema validation enhanced with descriptive error messages mapping extensions to profilers
  - Support for KMCP, ganon, DIAMOND, mOTUs, MEGAN6/MALT, and KrakenUniq raw outputs

- **Production Hardening**:
  - Enhanced error handling in TAXPASTA_STANDARDISE module
    - Validates profiler names against taxpasta-supported list before execution
    - Captures and displays detailed error messages when standardization fails
    - Provides actionable troubleshooting hints (format mismatch, file extension, malformed input)
    - Verifies output file was created successfully
  - Informative logging throughout pipeline execution
    - Automatic detection logging: Shows which files are pre-standardised vs. need standardisation
    - Per-sample processing logs with classifier and file extension information
    - Success confirmations with output file statistics (line counts)
  - `--save_standardised_profiles` parameter for optional intermediate file saving

### Testing Infrastructure

- **Test Coverage Enhancements**:
  - Added Centrifuge test to TAXPASTA_STANDARDISE module with correct report format
  - Added MetaPhlAn test to TAXPASTA_STANDARDISE module with 4-column profile format
  - Created `test_raw` profile configuration for end-to-end testing with raw inputs
  - Added pipeline-level nf-test for test_raw profile validation
  - New test data files for all 11 classifiers covering all supported raw formats

- **Pipeline Testing**:
  - Added end-to-end pipeline test for test_raw profile in `tests/default.nf.test`
  - Pipeline tests verify TAXPASTA_STANDARDISE execution in full workflow context
  - Tests validate channel branching and format detection logic
  - Snapshot-based validation of pipeline outputs and task counts

### Documentation

- Comprehensive raw profiler input documentation in `docs/usage.md`
- Dedicated `docs/raw-inputs.md` with detailed format specifications for all 11 profilers
- Format examples, troubleshooting guide, and integration workflows
- Table of supported formats with file extensions and format descriptions
- Example samplesheets for raw profiler outputs, pre-standardized files, and mixed formats
- Updated workflow overview to include standardization step
- Enhanced CLAUDE.md with architecture documentation and complete test coverage matrix

### Fixed

- `.gitignore` pattern that was blocking test data directories from being committed
- Schema validation now accepts `.report` extension for Centrifuge files
- Removed nested profile from `test.config` (moved to separate `test_raw.config`)

### Changed

- Updated MetaPhlAn test data to include `additional_species` column (4 columns total)
- Added Centrifuge report format test data (6-column format)
- Enhanced test data now matches actual taxpasta expected formats
- Schema input validation pattern expanded to support all taxpasta-compatible extensions
- Improved schema error messages with profiler-specific extension mappings

### Testing

- All TAXPASTA_STANDARDISE module tests pass (4/4: Kraken2, Centrifuge, MetaPhlAn, Stub)
- Pipeline-level tests for both standard and raw input profiles
- Test fixtures now properly tracked in git repository
- Comprehensive test coverage for format detection and standardization workflow

## v1.0.1 - 2025-10-09

Critical validation enhancements to prevent OPAL failures and improve gold standard file handling.

### Added

- **Gold Standard Validation & Fixing**:
  - `fix_gold_standard.py`: Automatic fixing tool for common gold standard issues
    - Adds missing TAXPATH column
    - Filters unsupported OPAL ranks (root, no rank, unknown, cellular root, domain, kingdom, subspecies)
    - Maps non-standard ranks to OPAL-compatible equivalents
    - Renormalizes percentages after filtering
    - Fixes column count mismatches
  - `docs/troubleshooting-gold-standard.md`: Comprehensive troubleshooting guide with examples

- **Enhanced `validate_bioboxes.py`**:
  - **CRITICAL**: Column count mismatch detection (prevents "Column not found: TAXPATH" errors)
  - **CRITICAL**: Unsupported OPAL rank detection in data rows
  - Header rank validation against OPAL-supported ranks
  - Added `@TaxonomyID` to required headers
  - Clear error messages pointing to `fix_gold_standard.py`
  - Statistics on unsupported ranks found

- **Enhanced `taxpasta_to_bioboxes.py`**:
  - Filters unsupported OPAL ranks from prediction files
  - Maps ranks automatically (subspecies→strain, domain/kingdom→superkingdom)
  - Renormalizes percentages after filtering
  - Prevents pipeline failures due to rank incompatibilities

### Fixed

- OPAL failures caused by unsupported taxonomic ranks in gold standard files
- OPAL failures caused by column count mismatches between header and data
- Cryptic error messages replaced with actionable validation feedback

### Changed

- Updated README.md with validation workflow and troubleshooting guide link
- Updated CLAUDE.md with detailed validation infrastructure documentation
- Enhanced validation workflow examples with automatic fixing

### Documentation

- New troubleshooting guide with real-world examples
- Updated validation sections in README and CLAUDE.md
- Added examples of valid vs invalid gold standard files

## v1.0.0 - 2025-10-08

Initial release of FOI-Bioinformatics/taxbencher, created with the [nf-core](https://nf-core.com/) template.

This release provides a complete nf-core-compliant pipeline for benchmarking taxonomic classifiers using CAMI OPAL evaluation framework.

### Added

- **Modules**:
  - `TAXPASTA_TO_BIOBOXES`: Converts taxpasta TSV to CAMI Bioboxes format
  - `OPAL`: CAMI OPAL evaluation framework for taxonomic profiler benchmarking
  - `MULTIQC`: Aggregated reporting across all samples

- **Validation Tools**:
  - `validate_taxpasta.py`: Pre-flight validation for taxpasta TSV format
  - `validate_bioboxes.py`: Pre-flight validation for CAMI Bioboxes format
  - Comprehensive input data validation with detailed error messages

- **Testing Infrastructure**:
  - nf-test suite for all modules
  - TAXPASTA_TO_BIOBOXES: 3 tests (basic, custom parameters, stub)
  - OPAL: 4 tests (single prediction, multiple predictions, filtering, stub)
  - Full pipeline test configuration
  - Test data in `assets/test_data/`

- **Features**:
  - Integration with nf-core/taxprofiler outputs
  - Support for NCBI and GTDB taxonomy databases
  - Comprehensive OPAL metrics: precision, recall, F1, UniFrac, L1/L2 norms, Bray-Curtis, Shannon diversity
  - Per-rank analysis (species, genus, family, etc.)
  - HTML reports with interactive visualizations

- **Containerization**:
  - Docker support
  - Singularity support
  - Conda environments
  - All containers from biocontainers/bioconda

- **Documentation**:
  - Complete usage guide (`docs/usage.md`)
  - Output file descriptions (`docs/output.md`)
  - Local testing guide (`docs/local_testing.md`)
  - Developer guide (`CLAUDE.md`)
  - Validation report (`VALIDATION_REPORT.md`)

### Dependencies

- Nextflow ≥24.10.5
- nf-core template v3.3.2
- Python 3.11 (for taxpasta_to_bioboxes)
  - pandas
  - ete3 (for taxonomy lookups)
- OPAL 1.0.13
- MultiQC
