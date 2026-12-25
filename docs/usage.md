# FOI-Bioinformatics/taxbencher: Usage

> _Documentation of pipeline parameters is generated automatically from the pipeline schema and can no longer be found in markdown files._

## Introduction

taxbencher compares taxonomic profiles with a gold standard, using CAMI OPAL. It accepts taxpasta tables, for example from [nf-core/taxprofiler](https://nf-co.re/taxprofiler), and raw profiler output.

### Workflow overview

1. **Input**: Taxonomic profiles from multiple classifiers + gold standard bioboxes file
2. **Standardization**: Raw profiler outputs are converted with taxpasta
3. **Conversion**: Transform taxpasta format to CAMI Bioboxes format
4. **Evaluation**: Run OPAL to compute performance metrics
5. **Reporting**: Generate HTML reports with MultiQC

## Samplesheet input

You will need to create a samplesheet with information about the taxonomic profiles you would like to benchmark before running the pipeline. Use the `--input` parameter to specify its location. It must be a comma-separated file with at least the 4 required columns and a header row.

```bash
--input '[path to samplesheet file]'
```

### Samplesheet format

The samplesheet has the following columns. Values of `sample_id`, `label`, `classifier`, `variant` and
`count_column` must not start with `-`.

| Column           | Description                                                                                                                                                                                                                                                                                                                                                        |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `sample_id`      | Biological sample identifier. Profiles with the same sample_id are evaluated together in per-sample OPAL analysis. Letters, digits, `.`, `_` and `-` only.                                                                                                                                                                                                         |
| `label`          | Unique identifier for this taxonomic profile (e.g. `sample1_kraken2`). Used for distinguishing profiles in reports. Letters, digits, `.`, `_` and `-` only.                                                                                                                                                                                                        |
| `classifier`     | Name of the taxonomic classifier (e.g., kraken2, metaphlan, centrifuge). Letters, digits, `.`, `_` and `-` only. Raw outputs need a taxpasta profiler name (case is ignored; `metaphlan4` etc. mean `metaphlan`). Used to choose the abundance mode and to pool samples in the cross-sample summary, so use the same name for the same classifier in every sample. |
| `variant`        | Optional: database or setting of the classifier (e.g. `dbA`). The cross-sample summary pools rows under `<classifier>_<variant>`, or `<classifier>` when empty, so use it when a sample lists one classifier more than once. It does not affect the profiler or the abundance mode. Letters, digits, `.`, `_` and `-` only; not a bare number (`db2`, not `2`).    |
| `taxpasta_file`  | Path to the taxonomic profile file: taxpasta table or raw profiler output (see [input formats](raw-inputs.md)). Absolute paths and remote URIs are used as given; relative paths are resolved against the samplesheet directory, then the launch directory.                                                                                                        |
| `taxonomy_db`    | Taxonomy database used (e.g., NCBI, GTDB). Optional, defaults to NCBI.                                                                                                                                                                                                                                                                                             |
| `abundance_mode` | Optional: `direct` (counts assigned directly to each taxon, e.g. Kraken2) or `clade` (cumulative clade abundances, e.g. MetaPhlAn). Defaults to `clade` for classifiers whose name starts with `metaphlan`, otherwise `direct`.                                                                                                                                    |
| `count_column`   | Optional: column with the counts of this sample, for a taxpasta table with one column per sample (nf-core/taxprofiler, `taxpasta merge`). Used instead of `count`. Several rows may refer to the same file. Not for raw profiler output. Letters, digits, `.`, `_` and `-` only; not a bare number.                                                                |

### Example samplesheet

```csv title="samplesheet.csv"
sample_id,label,classifier,taxpasta_file,taxonomy_db
sample1,sample1_kraken2,kraken2,/path/to/sample1_kraken2.tsv,NCBI
sample1,sample1_metaphlan,metaphlan,/path/to/sample1_metaphlan.tsv,NCBI
sample1,sample1_centrifuge,centrifuge,/path/to/sample1_centrifuge.kreport,NCBI
sample2,sample2_kraken2,kraken2,/path/to/sample2_kraken2.tsv,NCBI
sample2,sample2_metaphlan,metaphlan,/path/to/sample2_metaphlan.tsv,NCBI
```

In this example:

- `sample1` has 3 classifiers → 1 OPAL evaluation comparing kraken2 vs metaphlan vs centrifuge
- `sample2` has 2 classifiers → 1 OPAL evaluation comparing kraken2 vs metaphlan
- Each sample_id gets its own comparative analysis report

Two databases of one classifier are told apart with the `variant` column; each is then pooled over samples
(`kraken2_dbA`, `kraken2_dbB`):

```csv title="samplesheet_variants.csv"
sample_id,label,classifier,variant,taxpasta_file
sample1,sample1_kraken2_dbA,kraken2,dbA,/path/to/sample1_kraken2_dbA.tsv
sample1,sample1_kraken2_dbB,kraken2,dbB,/path/to/sample1_kraken2_dbB.tsv
sample2,sample2_kraken2_dbA,kraken2,dbA,/path/to/sample2_kraken2_dbA.tsv
sample2,sample2_kraken2_dbB,kraken2,dbB,/path/to/sample2_kraken2_dbB.tsv
```

Rows of a classifier without a `variant` form their own group under the classifier name. The pipeline stops at
start if two classifier/variant combinations give the same name (e.g. `kraken2` with variant `dbA` and a
classifier `kraken2_dbA`). The
`test_multisample` profile runs an [example](../assets/test_data/samplesheet_multisample.csv) with two samples.

An [example samplesheet](../assets/test_data/samplesheet_test.csv) has been provided with the pipeline.

### Input file formats

#### taxpasta tables

Tab-separated files with at least these columns:

- `taxonomy_id`: NCBI taxonomy ID
- `count`: Read count for this taxon

Every row needs a value or an empty cell for each count column; a row with too many or too few cells stops the run with
its line number. The files may be gzipped (`.tsv.gz`, `.txt.gz`). Column names are compared without regard to case, surrounding blanks
and quotes.

nf-core/taxprofiler and `taxpasta merge` write one table for several samples, with one column of counts per sample
instead of `count`. List such a table once per sample and name the column in `count_column` (see the
[example for taxprofiler](raw-inputs.md#output-of-nf-coretaxprofiler)). Taxa with an empty or zero count belong to other samples
and are ignored. The run stops if the column is missing, has no counts, or if `count_column` is set for raw
profiler output. A column name with other characters than those allowed (e.g. `+` or `,`), or one that is only a number,
has to be changed in the table.

#### Raw profiler output

Other files are converted with taxpasta. The `classifier` column must then be a taxpasta profiler name, and the file must
be of the kind that taxpasta accepts for it: see the [table of accepted files](raw-inputs.md#raw-profiler-output). Use
`--save_standardised_profiles` to keep the converted tables.

## Running the pipeline

The typical command for running the pipeline is as follows:

```bash
nextflow run FOI-Bioinformatics/taxbencher \
  --input samplesheet.csv \
  --gold_standard gold_standard.bioboxes \
  --outdir ./results \
  -profile docker
```

This will launch the pipeline with the `docker` configuration profile. See below for more information about profiles.

### Required parameters

- `--input`: Path to samplesheet CSV file
- `--gold_standard`: Path to gold standard bioboxes file (ground truth taxonomic composition)
- `--outdir`: Output directory for results

### Helper scripts

The scripts in `bin/` check input files before a run. They are part of the repository, so they need a clone:

```bash
git clone https://github.com/FOI-Bioinformatics/taxbencher.git
cd taxbencher
pip install pandas taxopy   # in a virtual or conda environment
```

| Script                        | Purpose                                                       | Needs          |
| ----------------------------- | ------------------------------------------------------------- | -------------- |
| `validate_profiler_format.py` | Checks the layout of [raw output](raw-inputs.md)              | Python         |
| `validate_taxpasta.py`        | Checks taxpasta tables, also one sample with `--count-column` | Python, pandas |
| `validate_bioboxes.py`        | Checks gold standards and converted profiles                  | Python         |
| `fix_gold_standard.py`        | Repairs or completes a gold standard                          | Python, taxopy |

```bash
python3 bin/validate_taxpasta.py --strict sample1_kraken2.tsv
python3 bin/validate_bioboxes.py --strict --sample-id sample1 gold_standard.bioboxes
```

Without `--strict`, the two scripts list problems but exit with status 0. The pipeline makes the same check of the gold standard at
the start.

### Gold standard format

The gold standard file must be in CAMI profiling Bioboxes format. Its `@SampleID` must equal the
`sample_id` used in the samplesheet (one `@SampleID` block per biological sample; several blocks may be
concatenated in one file). The pipeline checks this before starting because OPAL silently skips profiles
without a matching sample ID. Example:

```
@SampleID:benchmark_sample
@Version:0.9.1
@Ranks:superkingdom|phylum|class|order|family|genus|species|strain
@TaxonomyID:NCBI
@@TAXID	RANK	TAXPATH	TAXPATHSN	PERCENTAGE
2	superkingdom	2	Bacteria	100.0
1224	phylum	2|1224	Bacteria|Pseudomonadota	55.0
1239	phylum	2|1239	Bacteria|Bacillota	45.0
562	species	2|1224|1236|91347|543|561|562	Bacteria|Pseudomonadota|Gammaproteobacteria|Enterobacterales|Enterobacteriaceae|Escherichia|Escherichia coli	55.0
1280	species	2|1239|91061|1385|90964|1279|1280	Bacteria|Bacillota|Bacilli|Bacillales|Staphylococcaceae|Staphylococcus|Staphylococcus aureus	45.0
```

Abundances are given **per rank**: all species sum to 100 %, all phyla sum to 100 %, and so on. `TAXPATH`
contains one taxonomy ID per rank of `@Ranks` up to the entry's own rank.

If the truth is only known at the species or strain level, list the taxonomy ID, rank and abundance of each organism:

```text title="truth_species.tsv"
@SampleID:sample1
@Version:0.9.1
@Ranks:superkingdom|phylum|class|order|family|genus|species|strain
@TaxonomyID:NCBI
@@TAXID	RANK	PERCENTAGE
562	species	55.0
1280	species	45.0
```

The [helper script](#helper-scripts) `fix_gold_standard.py` then adds the lineages and derives the higher ranks. Use the same
taxdump as for the pipeline run:

```bash
python3 bin/fix_gold_standard.py -i truth_species.tsv -o gold_standard.bioboxes \
  --taxdump taxdump.tar.gz --fill-higher-ranks
python3 bin/validate_bioboxes.py --strict gold_standard.bioboxes
```

Problems with existing files are described in [gold standard troubleshooting](troubleshooting-gold-standard.md).

For more information on the CAMI Bioboxes format, see the [CAMI documentation](https://github.com/bioboxes/rfc/tree/master/data-format).

### Taxonomy database (`--taxdump`)

Converting profiles to CAMI format needs the NCBI taxonomy to build lineages. Provide a pinned
`taxdump.tar.gz` (from <https://ftp.ncbi.nlm.nih.gov/pub/taxonomy/>) or a dated archive
(`taxdump_archive/taxdmp_YYYY-MM-DD.zip`) with `--taxdump`. It is extracted once (`PREPARE_TAXDUMP`:
`nodes.dmp`, `names.dmp`, `merged.dmp`) and read by every conversion with
[taxopy](https://github.com/apcamargo/taxopy), so runs are reproducible and need no network access inside
tasks. The gold standard is checked against the same taxonomy. Outdated (merged) taxonomy IDs in a profile
are replaced by their current ID; in the gold standard they stop the run with an error that names the current
ID and a repair command (see [gold standard troubleshooting](troubleshooting-gold-standard.md)):

```bash
nextflow run FOI-Bioinformatics/taxbencher \
  --input samplesheet.csv \
  --gold_standard gold_standard.bioboxes \
  --taxdump taxdmp_2025-01-01.zip \
  --outdir results -profile docker
```

Without `--taxdump`, `PREPARE_TAXDUMP` downloads the current NCBI taxdump (about 80 MB) once per run and
shares it between the gold standard check and all conversions. This needs network access and makes results
depend on the download date; the md5 of `nodes.dmp` is recorded with the software versions in either case.
Loading the full NCBI taxonomy takes about 15 s and 3 GB of memory per conversion task.

Profiles that already carry taxpasta lineage columns (`taxpasta standardise --taxonomy <dir>
--add-id-lineage --add-rank-lineage --add-lineage`) need no taxonomy database; this is also the only
supported route for `taxonomy_db: GTDB`. Both `id_lineage` and `rank_lineage` are required. If all profiles
have them and `--taxdump` is not set, nothing is downloaded and the taxonomy IDs of the gold standard are not
checked. If the header of a file cannot be read at the start (a warning is shown), the columns count as missing.

When a taxdump is available (given or downloaded), it is also used for NCBI profiles with lineage columns, so
that all profiles and the gold standard refer to the same taxonomy. The lineage columns are then only used for
taxonomy IDs that are not in the taxdump, and a warning lists these. Without a taxdump, the IDs in lineage columns
are used as they are: merged IDs are not translated.

### Abundance semantics

Per-rank abundances are computed from taxpasta counts according to the profiler: read counts assigned
directly to a taxon (Kraken2, Centrifuge, Kaiju, ...) are summed over descendants, MetaPhlAn clade abundances
are used as they are (see [raw inputs](raw-inputs.md#abundance-semantics)). The mode follows the
`classifier` column (any name starting with `metaphlan` means clade abundances) unless the samplesheet sets
`abundance_mode` for the row. By default percentages are
relative to classified reads; `--include_unclassified` makes them relative to all reads so that unclassified
reads appear as missing abundance.

### Unresolved taxonomy IDs

Abundance on taxonomy IDs that are not in the taxonomy cannot be placed in the profile. The pipeline stops if this
is more than `--max_unresolved_pct` (0 to 100, default 50) percent of the total input of a profile, because the
comparison would then describe only a minor part of it. The usual cause is that the profile was made with a different
taxonomy version; use a matching `--taxdump`, or raise the limit (100 disables it). Unclassified reads do not
count as unresolved. The shares of every profile are reported as [conversion quality](output.md#conversion-quality).

In MetaPhlAn profiles, a taxonomy ID that NCBI has merged into one of its own ancestors is counted once if the
profile has the `id_lineage` column. Without it, the values are summed, and a warning names both IDs.

### OPAL options

- `--opal_normalize`: normalise gold standard and predictions to 100 % per rank before computing metrics (OPAL `-n`)
- `--opal_filter <percent>`: ignore the least abundant predictions summing up to this percentage within a rank (OPAL `-f`, below 100; unfiltered metrics are reported as well)
- `--opal_ranks highest,lowest`: rank range of the performance ranking in OPAL's `results.html` (default `superkingdom,species`)

`--opal_ranks` changes only the ranking in OPAL's `results.html`: `results.tsv`, the tables per sample and the summary
across samples cover all ranks of the gold standard. Every evaluated sample needs gold standard entries at one or more
ranks of the range, because OPAL stops without them. The [per-taxon comparison](output.md#per-taxon-comparison-_diff_taxatsv)
does not depend on any of the three options.

### Example with params file

Pipeline settings can be provided in a `yaml` or `json` file via `-params-file <file>`.

```bash
nextflow run FOI-Bioinformatics/taxbencher -profile docker -params-file params.yaml
```

with:

```yaml title="params.yaml"
input: "./samplesheet.csv"
gold_standard: "./gold_standard.bioboxes"
outdir: "./results/"
```

You can also generate such `YAML`/`JSON` files via [nf-core/launch](https://nf-co.re/launch).

Note that the pipeline will create the following files in your working directory:

```bash
work                # Directory containing the nextflow working files
<OUTDIR>            # Finished results in specified location (defined with --outdir)
.nextflow_log       # Log file from Nextflow
# Other nextflow hidden files, eg. history of pipeline runs and old logs.
```

> [!WARNING]
> Do not use `-c <file>` to specify parameters as this will result in errors. Custom config files specified with `-c` must only be used for [tuning process resource specifications](https://nf-co.re/docs/usage/configuration#tuning-workflow-resources), other infrastructural tweaks (such as output directories), or module arguments (args).

### Updating the pipeline

When you run the above command, Nextflow automatically pulls the pipeline code from GitHub and stores it as a cached version. When running the pipeline after this, it will always use the cached version if available - even if the pipeline has been updated since. To make sure that you're running the latest version of the pipeline, make sure that you regularly update the cached version of the pipeline:

```bash
nextflow pull FOI-Bioinformatics/taxbencher
```

### Reproducibility

It is a good idea to specify the pipeline version when running the pipeline on your data. This ensures that a specific version of the pipeline code and software are used when you run your pipeline. If you keep using the same tag, you'll be running the same version of the pipeline, even if there have been changes to the code since.

Choose a version from the [tags of the repository](https://github.com/FOI-Bioinformatics/taxbencher/tags) and give it with `-r` (one hyphen), or give a commit hash, which also selects versions without a tag.

This version number will be logged in reports when you run the pipeline, so that you'll know what you used when you look back in the future. For example, at the bottom of the MultiQC reports.

To further assist in reproducibility, you can use share and reuse [parameter files](#running-the-pipeline) to repeat pipeline runs with the same settings without having to write out a command with every single parameter.

> [!TIP]
> If you wish to share such profile (such as upload as supplementary material for academic publications), make sure to NOT include cluster specific paths to files, nor institutional specific profiles.

## Core Nextflow arguments

> [!NOTE]
> These options are part of Nextflow and use a _single_ hyphen (pipeline parameters use a double-hyphen)

### `-profile`

Use this parameter to choose a configuration profile. Profiles can give configuration presets for different compute environments.

Several generic profiles are bundled with the pipeline which instruct the pipeline to use software packaged using different methods (Docker, Singularity, Podman, Shifter, Charliecloud, Apptainer, Conda) - see below.

> [!IMPORTANT]
> Docker or Singularity containers are preferred for reproducibility. Conda is also supported.

The pipeline also dynamically loads configurations from [https://github.com/nf-core/configs](https://github.com/nf-core/configs) when it runs, making multiple config profiles for various institutional clusters available at run time. For more information and to check if your system is supported, please see the [nf-core/configs documentation](https://github.com/nf-core/configs#documentation).

Note that multiple profiles can be loaded, for example: `-profile test,docker` - the order of arguments is important!
They are loaded in sequence, so later profiles can overwrite earlier profiles.

If `-profile` is not specified, the pipeline will run locally and expect all software to be installed and available on the `PATH`. This is _not_ recommended, since it can lead to different results on different machines dependent on the computer environment.

- `test`
  - Small bundled test data; needs no other parameters than `--outdir`. See also `test_raw`, `test_realistic` and `test_multisample`
- `docker`
  - A generic configuration profile to be used with [Docker](https://docker.com/)
- `singularity`
  - A generic configuration profile to be used with [Singularity](https://sylabs.io/docs/)
- `podman`
  - A generic configuration profile to be used with [Podman](https://podman.io/)
- `shifter`
  - A generic configuration profile to be used with [Shifter](https://nersc.gitlab.io/development/shifter/how-to-use/)
- `charliecloud`
  - A generic configuration profile to be used with [Charliecloud](https://hpc.github.io/charliecloud/)
- `apptainer`
  - A generic configuration profile to be used with [Apptainer](https://apptainer.org/)
- `wave`
  - A generic configuration profile to enable [Wave](https://seqera.io/wave/) containers. Use together with one of the above (requires Nextflow `24.03.0-edge` or later).
- `arm64`
  - Run on ARM64 hosts; containers are built for the architecture through Wave.
- `emulate_amd64`
  - Run AMD64 containers on ARM64 hosts via Docker emulation (slower).
- `conda`
  - A generic configuration profile to be used with [Conda](https://conda.io/docs/). Please only use Conda as a last resort i.e. when it's not possible to run the pipeline with Docker, Singularity, Podman, Shifter, Charliecloud, or Apptainer.

### `-resume`

Specify this when restarting a pipeline. Nextflow will use cached results from any pipeline steps where the inputs are the same, continuing from where it got to previously. For input to be considered the same, not only the names must be identical but the files' contents as well. For more info about this parameter, see [this blog post](https://www.nextflow.io/blog/2019/demystifying-nextflow-resume.html).

You can also supply a run name to resume a specific run: `-resume [run-name]`. Use the `nextflow log` command to show previous run names.

### `-c`

Specify the path to a specific config file (this is a core Nextflow command). See the [nf-core website documentation](https://nf-co.re/usage/configuration) for more information.

## Custom configuration

### Resource requests

Whilst the default requirements set within the pipeline will hopefully work for most people and with most input data, you may find that you want to customise the compute resources that the pipeline requests. Each step in the pipeline has a default set of requirements for number of CPUs, memory and time. For most of the pipeline steps, if the job exits with one of the exit codes in [conf/base.config](../conf/base.config) (e.g. 137, out of memory) it will be resubmitted once with twice the resources. If it fails again, the pipeline stops after the running tasks have finished.

To change the resource requests, please see the [max resources](https://nf-co.re/docs/usage/configuration#max-resources) and [tuning workflow resources](https://nf-co.re/docs/usage/configuration#tuning-workflow-resources) section of the nf-core website.

### Custom Containers

In some cases, you may wish to change the container or conda environment used by a pipeline steps for a particular tool. By default, nf-core pipelines use containers and software from the [biocontainers](https://biocontainers.pro/) or [bioconda](https://bioconda.github.io/) projects. However, in some cases the pipeline specified version maybe out of date.

To use a different container from the default container or conda environment specified in a pipeline, please see the [updating tool versions](https://nf-co.re/docs/usage/configuration#updating-tool-versions) section of the nf-core website.

### Custom Tool Arguments

A pipeline might not always support every possible argument or option of a particular tool used in pipeline. Fortunately, nf-core pipelines provide some freedom to users to insert additional parameters that the pipeline does not include by default.

To learn how to provide additional arguments to a particular tool of the pipeline, please see the [customising tool arguments](https://nf-co.re/docs/usage/configuration#customising-tool-arguments) section of the nf-core website.

### nf-core/configs

In most cases, you will only need to create a custom config as a one-off but if you and others within your organisation are likely to be running nf-core pipelines regularly and need to use the same settings regularly it may be a good idea to request that your custom config file is uploaded to the `nf-core/configs` git repository. Before you do this please can you test that the config file works with your pipeline of choice using the `-c` parameter. You can then create a pull request to the `nf-core/configs` repository with the addition of your config file, associated documentation file (see examples in [`nf-core/configs/docs`](https://github.com/nf-core/configs/tree/master/docs)), and amending [`nfcore_custom.config`](https://github.com/nf-core/configs/blob/master/nfcore_custom.config) to include your custom profile.

See the main [Nextflow documentation](https://www.nextflow.io/docs/latest/config.html) for more information about creating your own configuration files.

If you have any questions or issues please send us a message on [Slack](https://nf-co.re/join/slack) on the [`#configs` channel](https://nfcore.slack.com/channels/configs).

## Running in the background

Nextflow handles job submissions and supervises the running jobs. The Nextflow process must run until the pipeline is finished.

The Nextflow `-bg` flag launches Nextflow in the background, detached from your terminal so that the workflow does not stop if you log out of your session. The logs are saved to a file.

Alternatively, you can use `screen` / `tmux` or similar tool to create a detached session which you can log back into at a later time.
Some HPC setups also allow you to run nextflow within a cluster job submitted your job scheduler (from where it submits more jobs).

## Nextflow memory requirements

In some cases, the Nextflow Java virtual machines can start to request a large amount of memory.
We recommend adding the following line to your environment to limit this (typically in `~/.bashrc` or `~./bash_profile`):

```bash
NXF_OPTS='-Xms1g -Xmx4g'
```
