# Troubleshooting Guide

- [Containers and platforms](#containers-and-platforms)
- [Input Validation Errors](#input-validation-errors)
- [OPAL Failures](#opal-failures)
- [Out of memory](#out-of-memory)
- [Getting Help](#getting-help)

## Containers and platforms

`-profile docker`, `singularity` and `conda` need no further profile. All containers are published images; the `wave`
profile is not required.

The containers are built for x86_64. On Apple Silicon and other ARM64 hosts there are two options:

- `-profile docker`, with emulation of x86_64 in Docker (on macOS: Rosetta, in the settings of Docker Desktop). Tasks take longer.
  MultiQC writes its report but not the static images in `multiqc_plots/`. Add `emulate_amd64` if Docker does not select the
  platform by itself.
- `-profile conda`, which installs packages for the host.

If MultiQC stops with `Illegal instruction` (exit status 132) under emulation, use `-profile conda`. The results of the other steps are
already in the output directory; `-resume` does not reuse container tasks for conda.

### "No module named 'pandas'"

A custom configuration replaces the container of a pipeline step. Remove `container` settings for the steps of taxbencher
from your configuration. When the scripts in `bin/` are run by hand, install their
[requirements](usage.md#helper-scripts).

## Input Validation Errors

### Gold standard errors

Missing columns, ranks that OPAL does not support, outdated taxonomy IDs and rank sums above 100 % stop the run before the
evaluation. See [gold standard troubleshooting](troubleshooting-gold-standard.md).

`fix_gold_standard.py` removes or maps unsupported ranks and rebuilds the lineages. It rescales abundances only with
`--renormalise`.

### Raw Profiler Format Errors

**Symptom:**

```
Unexpected report format. It has 8 columns but only 6 are expected.
```

**Cause:** taxpasta accepts one kind of output file per profiler. Here, the output per read of Centrifuge (8 columns) was given
instead of the report of `centrifuge-kreport` (6 columns).

**Solution:** Use the file named in the [table of accepted files](raw-inputs.md#raw-profiler-output), and check it with:

```bash
python3 bin/validate_profiler_format.py centrifuge sample.report
```

## OPAL Failures

### "['F1 score'] not in index"

**Cause:** No profile has a true positive at any rank, a case that OPAL 1.0.13 cannot report.

**Solution:** Check that the gold standard belongs to the sample, and that the gold standard and the profiles use
the same taxonomy version (`--taxdump`).

### Errors in the plots

The plotting code of OPAL 1.0.13 can stop on degenerate profiles, for example with entries at a single rank. Small data are
not a problem as such: the `test` profile (one sample, 12 taxa) runs through OPAL. If OPAL stops in `plots.py`, check that the
converted profiles in `taxpasta_to_bioboxes/` contain the expected taxa.

## Out of memory

Tasks that end with exit status 137 are repeated once with twice the memory. If this is not enough, set the memory in a
file and pass it with `-c`:

```groovy title="memory.config"
process {
    withName: 'OPAL_PER_SAMPLE' {
        memory = 32.GB
    }
}
```

## Getting Help

1. Read `.nextflow.log`, and `.command.log` in the work directory of the failed task (the path is in the error message).
2. Run a [test profile](usage.md#-profile) to separate problems of the installation from those of the data:

   ```bash
   nextflow run FOI-Bioinformatics/taxbencher -profile test,docker --outdir results_test
   ```

3. Report problems at <https://github.com/FOI-Bioinformatics/taxbencher/issues>, with platform, profile, error message and
   `.nextflow.log`.
