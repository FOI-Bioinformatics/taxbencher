# FOI-Bioinformatics/taxbencher: Output

## Introduction

This document describes the output produced by the taxbencher pipeline. The pipeline evaluates taxonomic classifiers by comparing their predictions against a gold standard using the CAMI OPAL framework.

All output files are created in the directory specified with `--outdir`.

## Pipeline overview

The pipeline processes data using the following steps:

1. **Format Conversion** - Convert taxpasta TSV to CAMI Bioboxes format
2. **Evaluation** - Run OPAL benchmarking against gold standard
3. **Reporting** - Aggregate results with MultiQC

## Output Directory Structure

```
results/
├── validation/                # Gold standard validation report
├── taxpasta_standardise/      # Standardised raw profiler outputs (with --save_standardised_profiles)
├── taxpasta_to_bioboxes/      # Converted bioboxes files
├── opal/                      # Per-sample OPAL evaluation results
├── comparative_analysis/      # Per-sample comparative analysis reports
├── benchmark_summary/         # Cross-sample summary and classifier ranking
├── multiqc/                   # Aggregated reports
└── pipeline_info/             # Pipeline execution info
```

### Gold standard validation

<details markdown="1">
<summary>Output files</summary>

- `validation/`
  - `<gold_standard>_validation.txt` - Report of `validate_bioboxes.py --strict`: headers, per-sample and per-rank abundance sums, warnings

</details>

**Description:**

The gold standard is validated before any evaluation: required headers, column layout, OPAL-supported ranks,
TAXPATH structure, per-rank abundance sums (each rank must sum to <= 100 %) and one `@SampleID` block per
`sample_id` of the samplesheet. A malformed gold standard stops the pipeline with the validator output.

## Detailed Outputs

### taxpasta_to_bioboxes

<details markdown="1">
<summary>Output files</summary>

- `taxpasta_to_bioboxes/`
  - `<label>.bioboxes` - Converted profiles in CAMI Bioboxes format (one per taxonomic profile)
  - `<label>_conversion_qc.tsv` - Shares of the input that were used in, or are missing from, the profile

</details>

**Description:**

Taxpasta TSV files are converted to CAMI profiling Bioboxes format, which is required for OPAL evaluation.
Abundances are _clade cumulative per rank_: the abundance of a genus includes all of its species, and the
entries of one rank sum to at most 100 % (exactly 100 % when every classified read could be placed at that
rank). Read counts assigned directly to a taxon (Kraken2, Centrifuge, Kaiju, ...) are summed over
descendants; MetaPhlAn clade abundances are used as they are. Unclassified reads (taxonomy ID 0) are excluded
from the denominator unless `--include_unclassified` is set. Each profile contains:

- Sample metadata headers (@SampleID, @Version, @Ranks, @TaxonomyID)
- Taxonomic assignments with:
  - **TAXID**: NCBI/GTDB taxonomy ID
  - **RANK**: Taxonomic rank (species, genus, etc.)
  - **TAXPATH**: Pipe-separated taxonomy IDs, one per rank of `@Ranks` up to the entry's rank (empty for missing ranks)
  - **TAXPATHSN**: Matching scientific names
  - **PERCENTAGE**: Relative abundance at that rank

**Example**:

```
@SampleID:sample1
@Version:0.9.1
@Ranks:superkingdom|phylum|class|order|family|genus|species|strain
@TaxonomyID:NCBI
@@TAXID	RANK	TAXPATH	TAXPATHSN	PERCENTAGE
2	superkingdom	2	Bacteria	100.000000
1224	phylum	2|1224	Bacteria|Pseudomonadota	97.904856
562	species	2|1224|1236|91347|543|561|562	Bacteria|Pseudomonadota|Gammaproteobacteria|Enterobacterales|Enterobacteriaceae|Escherichia|Escherichia coli	45.500000
```

#### Conversion quality

`<label>_conversion_qc.tsv` has one row; the MultiQC report shows the rows of all profiles in the table "Conversion
quality". All values except `label` are percentages of the total input of the profile, including unclassified, and
add up to 100:

| Column             | Content                                                                                                                                         |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `label`            | Profile label of the samplesheet                                                                                                                |
| `classified`       | Abundance placed at one or more of the ranks in `@Ranks`, i.e. used in the profile (in percent)                                                 |
| `unclassified_pct` | Abundance in taxonomy ID 0                                                                                                                      |
| `unresolved_pct`   | Abundance on taxonomy IDs without a lineage, which is missing from the profile                                                                  |
| `above_rank_pct`   | Abundance on resolved taxa that cannot be placed at a reported rank, because they are above the highest one (e.g. root or "cellular organisms") |

- **Direct counts** (Kraken2, Centrifuge, ...): the total is the sum of all counts, and each count belongs to one column.
- **Clade abundances** (MetaPhlAn): a value includes those of the taxa below it, so only taxa without a listed ancestor
  are summed. An unresolved taxon counts in `unresolved_pct` only as far as its abundance is not part of a taxon in the
  profile; otherwise it is missing at the lower ranks only. This is known if the profile has the `id_lineage` column.
  Without it, `unresolved_pct` is an estimate (lower bound):
  - The free part of the total (100 %) is what the taxa in the profile and taxonomy ID 0 leave. If taxonomy ID 0 is larger
    than what the taxa leave, it also holds rows without a taxonomy ID (common with MetaPhlAn 4) and is ignored here.
  - If the unresolved values add up to the free part (equal values counted once or separately), all of it is unresolved.
  - Otherwise only an unresolved taxon with a larger value than every taxon in the profile is counted, because it cannot
    be part of one of them. This applies whatever taxonomy ID 0 holds.

  The conversion log (`.command.err` in the work directory of the task) then gives the possible range. The abundance may
  be underestimated, for example when an unresolved phylum has several unresolved classes and a resolved phylum is
  larger; the percentages in the profile are then too high.

The percentages in the profile are relative to `classified`, `unresolved_pct` and, for direct counts, `above_rank_pct`
together, and also to `unclassified_pct` with `--include_unclassified`. The conversion stops if `unresolved_pct` is above
`--max_unresolved_pct` (default 50).

### OPAL

<details markdown="1">
<summary>Output files</summary>

- `opal/<sample_id>/`
  - `results.html` - Interactive HTML report with plots and metrics
  - `results.tsv` - Tab-separated metrics table (long format: tool, rank, metric, sample, value)
  - `opal.log` - OPAL log of this run
  - `confusion.tsv` - Confusion matrix data
  - `plot_*.{png,pdf}` - Individual metric plots (Shannon diversity, etc.)
  - `by_rank/` - Per-rank metrics breakdowns
  - `by_tool/` - Per-tool metrics breakdowns
  - `gold_standard/` - Gold standard profile visualizations

</details>

**Description:**

OPAL runs once per biological sample (sample_id), evaluating all classifiers for that sample together. Each sample gets its own OPAL results directory.

OPAL computes comprehensive benchmarking metrics for each classifier within the sample:

#### Accuracy Metrics

- **Precision** - Fraction of predicted taxa that are correct
- **Recall** - Fraction of true taxa that were detected
- **F1 Score** - Harmonic mean of precision and recall

#### Distance Metrics

- **UniFrac** - Phylogenetic distance considering evolutionary relationships
- **L1 Norm** - Manhattan distance between abundance profiles
- **L2 Norm** - Euclidean distance
- **Bray-Curtis** - Ecological dissimilarity index

#### Diversity Metrics

- **Shannon Diversity** - Species diversity comparison
- **Jaccard Index** - Set similarity

#### Per-Rank Analysis

Results are computed at multiple taxonomic ranks (species, genus, family, etc.)

#### HTML Report

The interactive HTML report includes:

- Heatmaps comparing all classifiers
- Rarefaction curves
- Beta diversity plots
- Rank-specific performance tables
- Tool-specific detailed breakdowns

### Comparative Analysis

<details markdown="1">
<summary>Output files</summary>

- `comparative_analysis/`
  - `<sample_id>_metrics_wide.tsv` - OPAL metrics pivoted to one row per classifier and rank
  - `<sample_id>_pca.html` - Interactive PCA of classifiers (and the gold standard) on all OPAL metric/rank features
  - `<sample_id>_diff_taxa.tsv` - Per-taxon comparison of every classifier with the gold standard
  - `<sample_id>_comparison.html` - HTML report with per-rank metric plots, metric table and TP/FP/FN counts
  - `<sample_id>_opal_summary_mqc.tsv` - MultiQC custom-content table (key metrics per classifier)

</details>

**Description:**

Comparative analysis is performed once per biological sample, using that sample's OPAL results and the
converted classifier profiles.

#### Metrics table (`*_metrics_wide.tsv`)

OPAL writes metrics in a long format (`tool, rank, metric, sample, value`). This table pivots them to one row
per `tool` (label) and `rank`, with the samplesheet `classifier` (with `_<variant>`, if given) in its own column and one column per metric (Completeness, Purity, F1 score, L1 norm error, Bray-Curtis
distance, Shannon diversity, True/False positives, False negatives, Taxon counts, ...). Rank independent
metrics (weighted and unweighted UniFrac) are repeated on every rank row of a tool.

#### PCA (`*_pca.html`)

Principal component analysis of the classifiers, using the standardised OPAL metric values of every rank as
features. The gold standard is included as a reference point (perfect scores), so distance to it summarises
overall accuracy. PCA needs at least two classifiers and two non-constant features; otherwise an explanatory
placeholder page is written.

#### Per-taxon comparison (`*_diff_taxa.tsv`)

| Column       | Description                                                                       |
| ------------ | --------------------------------------------------------------------------------- |
| classifier   | Classifier label                                                                  |
| rank         | Taxonomic rank                                                                    |
| taxid        | Taxonomy ID                                                                       |
| taxname      | Taxon name (from TAXPATHSN)                                                       |
| observed_pct | Abundance reported by the classifier                                              |
| expected_pct | Abundance in the gold standard                                                    |
| abs_diff_pct | observed - expected (percentage points)                                           |
| log2_ratio   | log2(observed / expected); `+inf` for false positives, `-inf` for false negatives |
| status       | `TP` (in both), `FP` (classifier only) or `FN` (gold standard only)               |

The table covers only the ranks for which the sample has entries with an abundance above zero in the gold standard,
the same ranks that OPAL evaluates. Predictions at other ranks are left out, and the comparison report and the log
of the task name these ranks. Strain identifiers of the form `N.M` in CAMI gold standards are not NCBI taxonomy IDs, so profilers cannot
report them and they are counted as `FN` at strain rank.

The table and the TP/FP/FN counts in the report use the unfiltered, unnormalised profiles, whatever the values of
`--opal_filter`, `--opal_normalize` and `--opal_ranks`. With these settings, the counts can therefore differ from
those of OPAL.

No p-values are reported: with a single profile per classifier there is no replication to test against, so
the comparison is descriptive. Use `--diff-min-abs` (module `ext.args`) to restrict the table to larger
differences (the TP/FP/FN counts in the report always use all taxa).

#### Comparison report (`*_comparison.html`)

Interactive bar charts of Completeness, Purity, F1, L1 norm error, weighted UniFrac and Bray-Curtis per rank
and classifier, the full metrics table and a TP/FP/FN summary per classifier and rank.

### Benchmark summary (across samples)

<details markdown="1">
<summary>Output files</summary>

- `benchmark_summary/`
  - `benchmark_summary.tsv` - Per classifier, rank and metric: `n_samples`, `n_missing`, `mean`, `median`, `sd`, `min`, `max` over all samples
  - `benchmark_ranking.tsv` - Direction-aware rank of every classifier per metric at the summary rank (1 = best) and an overall mean rank, computed on the samples that the classifiers have in common (columns below)
  - `benchmark_table_mqc.tsv`, `benchmark_f1_by_rank_mqc.tsv`, `benchmark_l1_by_rank_mqc.tsv` - MultiQC custom content

</details>

**Description:**

Aggregates the per-sample metric tables of all samples, pooling profiles by the samplesheet `classifier`
column, followed by `_<variant>` when the `variant` column is set (labels are unique per profile, so they cannot
be used to pool samples). If such a name appears more than once in a sample (e.g. two databases without a
`variant`), its labels are kept apart instead and a warning is logged. `n_missing` counts samples in
which OPAL reported no value (e.g. no prediction at that rank; a missing F1 score with a reported
Completeness counts as 0). With one sample the summary equals that sample's values. If the summary rank is
absent from the results, the lowest available rank is used.

`benchmark_summary.tsv` and the MultiQC table and graphs use all samples, so their means may cover different
samples for different classifiers. The ranking uses only the shared samples: those in which every classifier has
results at the ranking rank. For each metric:

1. Shared samples in which no classifier has a value for the metric are left out, as they say nothing about it.
2. Classifiers with a value in every remaining sample are ranked first, by their mean over these samples.
3. The other classifiers follow. Those lacking fewer samples come first; among those lacking the same number, the
   mean over the samples in which all of these incomplete classifiers have a value decides. They tie if that does
   not separate them. Their `mean` is empty, as it would not cover the same samples as the others.
   Means, and the mean ranks of the overall row, that agree to 12 decimals tie.
4. If no classifier has a value in any shared sample, the metric is not ranked: `comparable` is `no`,
   `rank_position` is empty and the metric does not enter the overall rank.

The columns of `benchmark_ranking.tsv` are:

| Column             | Content                                                                                    |
| ------------------ | ------------------------------------------------------------------------------------------ |
| `classifier`       | Pooled classifier name                                                                     |
| `metric`           | Metric, or `Overall (mean rank)`                                                           |
| `rank`             | Taxonomic rank of the ranking                                                              |
| `mean`             | Mean over the ranked samples (empty if a value is missing); for the overall row, mean rank |
| `n_missing`        | Ranked samples without a value (summed over metrics for the overall row)                   |
| `n_samples_ranked` | Shared samples in which the metric is defined; for the overall row, all shared samples     |
| `comparable`       | `yes`: ranked on shared samples. `no`: there are none, or the metric has no value in them  |
| `rank_position`    | Position of the classifier, 1 = best                                                       |
| `direction`        | Whether higher or lower values are better                                                  |

The overall row is the mean of the `rank_position` values in the metric rows. Metrics without a position are not
counted, and single metrics may rest on fewer samples than the `n_samples_ranked` of the overall row.

If there is no shared sample, a warning is logged and every classifier is ranked on its own samples:
`mean` is over its own values and `n_samples_ranked` counts them (its own samples in the overall row), and those
lacking a value come after the others. With `comparable`
= `no` the order should not be interpreted as a comparison. With one classifier the positions carry no
information. Rows reported by label because a name is listed twice in a sample are specific to that sample, so a
run with several samples then has no shared sample.

The ranking uses Completeness, Purity, F1 score, L1 norm error, Bray-Curtis distance, weighted UniFrac
error and Jaccard index at the species rank by default (`--summary-rank` via the module `ext.args`); lower
values rank first for the distance metrics. The MultiQC report shows the summary table and line graphs of mean
F1 score and L1 norm error across ranks.

### MultiQC

<details markdown="1">
<summary>Output files</summary>

- `multiqc/`
  - `multiqc_report.html` - Standalone HTML report
  - `multiqc_data/` - Parsed statistics and data tables
  - `multiqc_plots/` - Static plot images

</details>

**Description:**

[MultiQC](http://multiqc.info) aggregates results from all pipeline steps into a single report:

- Pipeline execution summary and methods description with tool citations
- Software versions used
- **OPAL summary** table: Completeness, Purity, F1, L1 norm error, Bray-Curtis, UniFrac errors, Shannon
  diversity and TP/FP/FN counts at the species rank (configurable with `--summary-rank` in the
  `COMPARATIVE_ANALYSIS` `ext.args`) for every sample and classifier
- **Conversion quality** table: [shares of the input](#conversion-quality) that were classified, unclassified, unresolved
  or above the reported ranks, for every profile
- **Benchmark summary across samples**: mean metrics per classifier, and line graphs of F1 score and L1 norm
  error by rank

### Pipeline Information

<details markdown="1">
<summary>Output files</summary>

- `pipeline_info/`
  - `execution_report_<timestamp>.html` - Nextflow execution report
  - `execution_timeline_<timestamp>.html` - Timeline of all tasks
  - `execution_trace_<timestamp>.txt` - Trace file with resource usage
  - `pipeline_dag_<timestamp>.html` - Pipeline directed acyclic graph
  - `params_<timestamp>.json` - Parameters used for this run
  - `taxbencher_software_mqc_versions.yml` - Software versions

</details>

**Description:**

[Nextflow](https://www.nextflow.io/docs/latest/tracing.html) generates detailed execution reports showing:

- Task completion times
- Resource usage (CPU, memory, time)
- Failed tasks (if any)
- Complete audit trail

## Interpreting Results

### Good Classifier Performance

A good taxonomic classifier shows:

- **High precision** (>0.9) - Few false positives
- **High recall** (>0.8) - Detects most true taxa
- **Low UniFrac distance** (<0.2) - Phylogenetically accurate
- **High F1 score** (>0.85) - Balanced accuracy

### Comparing Classifiers

Use OPAL HTML report to compare:

1. **Overall metrics** - Which classifier has highest F1?
2. **Rank-specific** - Does performance vary by taxonomic level?
3. **Beta diversity** - Are all classifiers consistently wrong, or differently wrong?
4. **Species-level accuracy** - Critical for applications needing strain resolution

### Common Issues

#### Low Recall

- Classifier database may be incomplete
- Stringent filtering removing true positives
- Check tool-specific thresholds

#### Low Precision

- Over-classification (assigning reads too specifically)
- Database contamination
- Check for false positive patterns in confusion matrix

#### High UniFrac but good accuracy

- Classifier may be assigning to closely related taxa
- May indicate database/taxonomy version mismatch

## Quality Control

Before interpreting results, verify:

1. All input taxpasta files were valid (use `validate_taxpasta.py`)
2. Gold standard format is correct (use `validate_bioboxes.py`)
3. Pipeline completed without errors
4. Check `pipeline_info/execution_report.html` for warnings

For validation tools, see [Local Testing documentation](local_testing.md#validation-scripts).

## Additional Resources

- [OPAL Documentation](https://github.com/CAMI-challenge/OPAL)
- [CAMI Challenge](https://cami-challenge.org/)
- [Bioboxes Format Specification](https://github.com/bioboxes/rfc/tree/master/data-format)
