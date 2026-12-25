# Testing

The pipeline has unit tests of the Python scripts (pytest) and tests of modules and workflows (nf-test). All test data are in
the repository and use a reduced, pinned NCBI taxonomy, so the tests need no taxonomy download.

## Python unit tests

The calculations are done by the scripts in `bin/`, which are tested without Nextflow:

```bash
pip install pandas taxopy scikit-learn plotly pytest ruff
pytest tests/python
ruff check bin tests/python
```

`tests/python/test_docs.py` checks the documentation: example samplesheets against `assets/schema_input.json`, relative
links, the parameters named in `docs/usage.md`, and `--outdir` in example commands.

## Running tests

nf-test runs with the profile `test`; a leading `+` adds a further profile instead of replacing it:

```bash
nf-test test --profile +docker                                      # all tests
nf-test test modules/local/taxpasta_to_bioboxes --profile +docker   # one module
nf-test test tests/results.nf.test --profile +docker                # one pipeline test
```

`+conda` and `+singularity` work in the same way. The first run with conda builds the environments, which takes several minutes.

| Tests                            | Content                                                                             |
| -------------------------------- | ----------------------------------------------------------------------------------- |
| `modules/local/*/tests/`         | Each local module, with failing input and a stub run where useful                   |
| `workflows/tests/`               | Detection of the input format                                                       |
| `tests/default.nf.test`          | Output of the profiles `test`, `test_raw` and `test_realistic` (snapshots)          |
| `tests/input_validation.nf.test` | Samplesheet and gold standard errors, and when a taxdump is prepared                |
| `tests/multisample.nf.test`      | Two samples, classifier variants, tables with one column per sample                 |
| `tests/results.nf.test`          | OPAL metrics compared with values calculated without OPAL, and pipeline parameters  |

On ARM64 hosts with emulation, `tests/default.nf.test` does not match its snapshots, because MultiQC does not write
`multiqc_plots/` there. The other tests can be used.

The whole pipeline can be run with a test profile:

```bash
nextflow run . -profile test_realistic,docker --outdir results_test
```

## Writing module tests

A module has its tests in `modules/local/<name>/tests/main.nf.test` and its small input files in
`modules/local/<name>/testdata/`:

```groovy
test("mymodule - basic") {
    when {
        process {
            """
            input[0] = [
                [ id: 'test1', sample_id: 'sample1', label: 'test1', classifier: 'kraken2' ],
                file('${moduleDir}/testdata/input.tsv', checkIfExists: true)
            ]
            """
        }
    }

    then {
        assertAll(
            { assert process.success },
            { assert snapshot(process.out).match() }
        )
    }
}
```

- Use `options "-stub"` for a test of the structure without running the tool.
- A test of a failure checks the reason as well as `process.failed`, with `TaskOutput.commandError()` (see
  [below](#tests-that-do-not-depend-on-snapshots)).
- Snapshot only output that does not change between runs, not HTML reports or logs.

## Snapshot testing

A snapshot (`main.nf.test.snap`) records output names and checksums. After an intended change, read the difference before
committing it, and give the reason in the commit message:

```bash
nf-test test modules/local/mymodule --profile +docker --update-snapshot
git diff modules/local/mymodule/tests/main.nf.test.snap
```

Snapshots are recorded with the Docker profile (`nf-test test --profile +docker --update-snapshot`). CI runs
the same snapshots with the conda, docker and singularity profiles, so every local module's `environment.yml`
pins Python and library versions to exactly what its container ships (see the comment at the top of each
file). When you rebuild a container, update the pins in `environment.yml` in the same commit, otherwise the
version tuples in the snapshots (`process.out.versions_*`) differ between profiles.

Two sources of non-determinism are neutralised in the modules themselves and must stay in place:

- `OPAL_PER_SAMPLE` runs OPAL with `PYTHONHASHSEED=0`; OPAL sums abundances while iterating over Python sets
  of taxon IDs, and randomised string hashing changes the last digits of UniFrac and other metrics between runs.
- `OPAL_PER_SAMPLE` points `MPLCONFIGDIR` at the task directory; with a read-only `$HOME` matplotlib prints a
  warning on every call, which would otherwise end up in the reported version string.

The software versions in the snapshots include the versions of the scripts in `bin/`, so raising the version of a script changes
the snapshots of its module and of the pipeline tests.

## Tests that do not depend on snapshots


A snapshot detects a change but not whether the recorded result was right. `tests/results.nf.test` therefore compares
metrics with values calculated without OPAL, and has no snapshot of output files, so it can also be run where the file lists of
`tests/default.nf.test` differ (e.g. under emulation on arm64). Module tests of failing tasks check the reason with
`TaskOutput.commandError()` (`tests/lib/`), since the full Nextflow output also contains the task script and with it
every possible error message.

## Test data

`assets/test_data/README.md` describes the shared files. Gold standards, converted profiles and OPAL results are derived
from primary files with `bin/regenerate_test_fixtures.sh`, which needs taxopy, pandas and OPAL.

## Running the scripts by hand

A conversion can be repeated outside Nextflow, for example to look at its messages:

```bash
# read counts assigned directly to each taxon (Kraken2 and most others)
python3 bin/taxpasta_to_bioboxes.py -s test_sample -o kraken2.bioboxes \
  -i assets/test_data/taxpasta/sample1_kraken2.tsv \
  --taxdump assets/test_data/taxonomy/taxdump.tar.gz

# cumulative clade abundances (MetaPhlAn)
python3 bin/taxpasta_to_bioboxes.py -s test_sample -o metaphlan.bioboxes \
  -i assets/test_data/taxpasta/sample1_metaphlan.tsv --abundance-mode clade \
  --taxdump assets/test_data/taxonomy/taxdump.tar.gz

python3 bin/validate_bioboxes.py --strict kraken2.bioboxes
```

Without `--taxdump`, the script downloads the current NCBI taxdump in every run, unless the table has lineage columns. The
[helper scripts](../usage.md#helper-scripts) for users are described in the usage guide.

## CI/CD integration

`.github/workflows/nf-test.yml` runs for every pull request, in three steps:

1. `nf-test-changes` finds the tests related to the change (`nf-test --changed-since`) and divides them into shards.
   A change to a file listed under `triggers` in `nf-test.config` (scripts, configuration, test data) runs all tests.
   The job fails if the number of tests cannot be determined.
2. `nf-test` runs the shards with docker and conda, and for pull requests to `main` also with singularity. Failures with
   the latest Nextflow version are only reported.
3. `confirm-pass` succeeds if neither job failed or was cancelled. It also succeeds when a change has no related
   tests, e.g. in documentation, so that it can be a required check.

`.github/workflows/python-tests.yml` runs the unit tests of `bin/` with `--fail-on-skip`: tests that are skipped because a
dependency is missing count as a failure. `.github/workflows/linting.yml` runs `nf-core pipelines lint` and the
pre-commit hooks.

## Troubleshooting tests

- **Snapshot differs**: `nf-test test <path> --profile +docker --verbose` shows the difference.
- **Module fails**: read `.command.log`, `.command.err` and `.command.sh` in the work directory of the task, below
  `.nf-test/tests/<hash>/work/`.
- **Passes locally, fails in CI**: compare the profiles. CI runs docker and conda, and singularity for pull requests to
  `main`.

## References

- [nf-test documentation](https://www.nf-test.com/)
- [nf-core documentation](https://nf-co.re/docs/)
- [Development guide](development-guide.md) and [modules](modules.md)
