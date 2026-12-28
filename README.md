# FOI-Bioinformatics/taxbencher

[![GitHub Actions CI Status](https://github.com/FOI-Bioinformatics/taxbencher/actions/workflows/nf-test.yml/badge.svg)](https://github.com/FOI-Bioinformatics/taxbencher/actions/workflows/nf-test.yml)
[![GitHub Actions Linting Status](https://github.com/FOI-Bioinformatics/taxbencher/actions/workflows/linting.yml/badge.svg)](https://github.com/FOI-Bioinformatics/taxbencher/actions/workflows/linting.yml)
[![nf-test](https://img.shields.io/badge/unit_tests-nf--test-337ab7.svg)](https://www.nf-test.com)

[![Nextflow](https://img.shields.io/badge/version-%E2%89%A526.10.0-green?style=flat&logo=nextflow&logoColor=white&color=%230DC09D&link=https%3A%2F%2Fnextflow.io)](https://www.nextflow.io/)
[![nf-core template version](https://img.shields.io/badge/nf--core_template-4.2.1-green?style=flat&logo=nfcore&logoColor=white&color=%2324B064&link=https%3A%2F%2Fnf-co.re)](https://github.com/nf-core/tools/releases/tag/4.2.1)
[![run with conda](http://img.shields.io/badge/run%20with-conda-3EB049?labelColor=000000&logo=anaconda)](https://docs.conda.io/en/latest/)
[![run with docker](https://img.shields.io/badge/run%20with-docker-0db7ed?labelColor=000000&logo=docker)](https://www.docker.com/)
[![run with singularity](https://img.shields.io/badge/run%20with-singularity-1d355c.svg?labelColor=000000)](https://sylabs.io/docs/)
[![Launch on Seqera Platform](https://img.shields.io/badge/Launch%20%F0%9F%9A%80-Seqera%20Platform-%234256e7)](https://cloud.seqera.io/launch?pipeline=https://github.com/FOI-Bioinformatics/taxbencher)

## Introduction

**FOI-Bioinformatics/taxbencher** is a Nextflow pipeline that compares the output of taxonomic classifiers with a known composition (gold standard). It accepts taxpasta tables, for example from nf-core/taxprofiler, and raw profiler output, and computes completeness, purity, F1 score, UniFrac, L1 norm and other metrics with CAMI OPAL. The results are reported per sample and summarised across samples.

![FOI-Bioinformatics/taxbencher workflow](docs/images/metro_map.svg)

**Pipeline steps:**

1. Validate the gold standard CAMI profile ([`VALIDATE_GOLD_STANDARD`](modules/local/validate_gold_standard/))
2. Standardise raw profiler outputs with [taxpasta](https://taxpasta.readthedocs.io/) when needed ([`TAXPASTA_STANDARDISE`](modules/local/taxpasta_standardise/))
3. Extract a pinned NCBI taxonomy from `--taxdump`, or download the current one if needed ([`PREPARE_TAXDUMP`](modules/local/prepare_taxdump/))
4. Convert profiles to CAMI Bioboxes format with per-rank clade abundances ([`TAXPASTA_TO_BIOBOXES`](modules/local/taxpasta_to_bioboxes/))
5. Evaluate all classifiers of a sample against the gold standard ([`OPAL`](https://github.com/CAMI-challenge/OPAL))
6. Compare classifiers per sample: metrics tables, PCA, per-taxon agreement ([`COMPARATIVE_ANALYSIS`](modules/local/comparative_analysis/))
7. Summarise and rank classifiers across samples ([`BENCHMARK_SUMMARY`](modules/local/benchmark_summary/))
8. Aggregate results ([`MultiQC`](http://multiqc.info/))

> [!WARNING]
> Do not use results from v1.2.0 or earlier. These versions wrote invalid CAMI profiles, and the metrics calculated from them are not reliable. Repeat such runs with a current version; see the [audit of October 2026](docs/reports/audit-2026-10.md).

## Usage

> [!NOTE]
> If you are new to Nextflow and nf-core, please refer to [this page](https://nf-co.re/docs/usage/installation) on how to set-up Nextflow. Make sure to [test your setup](https://nf-co.re/docs/usage/introduction#how-to-run-a-pipeline) with `-profile test` before running the workflow on actual data.

### Test Profiles

Four test profiles are available for validating your setup; all run offline against a reduced, pinned NCBI taxonomy:

- **`test`**: Three pre-standardised taxpasta profiles of one sample
- **`test_raw`**: Raw Kraken2, Centrifuge and MetaPhlAn outputs that are standardised by the pipeline
- **`test_realistic`**: Larger profiles (~50 taxa including strains, 3 classifiers)
- **`test_multisample`**: Two samples, with two variants of one classifier pooled across samples

```bash
nextflow run FOI-Bioinformatics/taxbencher -profile test,docker --outdir results_test
nextflow run FOI-Bioinformatics/taxbencher -profile test_realistic,docker --outdir results_realistic
```

First, prepare a samplesheet with your input data that looks as follows:

`samplesheet.csv`:

```csv
sample_id,label,classifier,taxpasta_file,taxonomy_db
sample1,sample1_kraken2,kraken2,data/sample1_kraken2.tsv,NCBI
sample1,sample1_metaphlan,metaphlan,data/sample1_metaphlan.tsv,NCBI
sample2,sample2_kraken2,kraken2,data/sample2_kraken2.tsv,NCBI
sample2,sample2_metaphlan,metaphlan,data/sample2_metaphlan.tsv,NCBI
```

Each row is the profile of one classifier for one sample. Profiles with the same `sample_id` are evaluated together. Optional
columns are described in the [usage guide](docs/usage.md#samplesheet-format), and accepted files in
[input formats](docs/raw-inputs.md), including tables of [nf-core/taxprofiler](docs/raw-inputs.md#output-of-nf-coretaxprofiler).

The gold standard is a [CAMI profile](docs/usage.md#gold-standard-format). Input files can be checked before the run with the
[helper scripts](docs/usage.md#helper-scripts).

Now, you can run the pipeline using:

```bash
nextflow run FOI-Bioinformatics/taxbencher \
   -profile <docker/singularity/conda/.../institute> \
   --input samplesheet.csv \
   --gold_standard gold_standard.bioboxes \
   --outdir <OUTDIR>
```

Use `docker` or `singularity` where possible, or `conda`. The containers are built for x86_64; for Apple Silicon and other ARM64
hosts see [containers and platforms](docs/troubleshooting.md#containers-and-platforms). A pinned NCBI taxonomy, given with
[`--taxdump`](docs/usage.md#taxonomy-database---taxdump), makes runs reproducible.

> [!WARNING]
> Please provide pipeline parameters via the CLI or Nextflow `-params-file` option. Custom config files including those provided by the `-c` Nextflow option can be used to provide any configuration _**except for parameters**_; see [docs](https://nf-co.re/docs/usage/getting_started/configuration#custom-configuration-files).

## Documentation

For detailed information, see:

### User Documentation

- **[Usage Guide](docs/usage.md)** - Samplesheet, gold standard, parameters and configuration
- **[Input Formats](docs/raw-inputs.md)** - Accepted profiler output, and tables of nf-core/taxprofiler
- **[Output Files](docs/output.md)** - Description of output files and OPAL metrics interpretation
- **[Gold Standard Troubleshooting](docs/troubleshooting-gold-standard.md)** - Validate and fix gold standard files
- **[Troubleshooting](docs/troubleshooting.md)** - Common errors, containers and platforms

### Developer Documentation

- **[Developer Hub](docs/development/README.md)** - Architecture, modules and tests
- **[Contributing Guide](docs/CONTRIBUTING.md)** - How to contribute
- **[Audit Report 2026-12](docs/reports/audit-2026-12.md)** - Latest code audit, with the status of its findings
- **[All reports](docs/reports/README.md)** - Earlier audits and superseded reports

## Credits

FOI-Bioinformatics/taxbencher was originally written by Andreas Sjödin at the Swedish Defence Research Agency (FOI).

<!-- Additional contributors will be listed here as the project grows -->

## Contributions and Support

If you would like to contribute to this pipeline, please see the [contributing guidelines](docs/CONTRIBUTING.md).

## Citations

The pipeline has no DOI yet. Please cite the repository with the version or commit used, and the tools below.

An extensive list of references for the tools used by the pipeline can be found in the [`CITATIONS.md`](CITATIONS.md) file.

Key tools used in this pipeline:

- **OPAL** (CAMI taxonomic profiling evaluation)

  > Meyer F, Bremges A, Belmann P, Janssen S, McHardy AC, Koslicki D. Assessing taxonomic metagenome profilers with OPAL. _Genome Biology_. 2019;20:51. doi: [10.1186/s13059-019-1646-y](https://doi.org/10.1186/s13059-019-1646-y)

- **taxpasta** (Taxonomic profile standardization)
  > Beber ME, Borry M, Stamouli S, Fellows Yates JA. taxpasta: TAXonomic Profile Aggregation and STAndardisation. _Journal of Open Source Software_. 2023;8(87):5627. doi: [10.21105/joss.05627](https://doi.org/10.21105/joss.05627)

This pipeline uses code and infrastructure developed and maintained by the [nf-core](https://nf-co.re) community, reused here under the [MIT license](https://github.com/nf-core/tools/blob/main/LICENSE).

> **The nf-core framework for community-curated bioinformatics pipelines.**
>
> Philip Ewels, Alexander Peltzer, Sven Fillinger, Harshil Patel, Johannes Alneberg, Andreas Wilm, Maxime Ulysse Garcia, Paolo Di Tommaso & Sven Nahnsen.
>
> _Nat Biotechnol._ 2020 Feb 13. doi: [10.1038/s41587-020-0439-x](https://dx.doi.org/10.1038/s41587-020-0439-x).
