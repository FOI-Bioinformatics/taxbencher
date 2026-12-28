# Input Formats

taxbencher accepts two kinds of profiles in the samplesheet column `taxpasta_file`:

1. **taxpasta tables** (`.tsv` or `.txt`, also gzipped), as written by `taxpasta standardise`, `taxpasta merge` or
   nf-core/taxprofiler
2. **Raw profiler output**, which the pipeline converts with `taxpasta standardise` (taxpasta 0.7.0)

Both kinds can be mixed in one samplesheet. The samplesheet columns are described in the [usage guide](usage.md#samplesheet-format).

## Format detection

A `.tsv` or `.txt` file whose first line contains the column `taxonomy_id` and a count column (`count`, or the column named in
`count_column`) is a taxpasta table and is used directly. Everything else is raw output, including `.tsv` and `.txt` files
without a `taxonomy_id` column. Two special cases:

- A table with a `taxonomy_id` column but without the count column stops the run with a message that lists the columns.
- Raw Bracken output also has a `taxonomy_id` column; it is recognised by its `taxonomy_lvl` column.

The header of remote files is read as well. If this fails, a warning is shown and `.tsv` and `.txt` files are taken as
taxpasta tables.

## Raw profiler output

The `classifier` column must hold the taxpasta name of the profiler. Case is ignored, and names starting with
`metaphlan` (e.g. `MetaPhlAn4`) mean `metaphlan`. File extensions other than `.tsv` and `.txt` have no meaning. taxpasta
accepts one kind of file per profiler:

| `classifier` | Accepted file                                                    | Written by                                                                       | taxpasta page                                                                           |
| ------------ | ---------------------------------------------------------------- | -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `bracken`    | Table with header, 7 columns                                     | `bracken -o <file>`; not the Kraken-style report (`-w`)                          | [Bracken](https://taxpasta.readthedocs.io/en/latest/supported_profilers/bracken/)       |
| `centrifuge` | Kraken-style report, 6 columns                                   | `centrifuge-kreport -x <index> <output>`; not `centrifuge -S` or `--report-file` | [Centrifuge](https://taxpasta.readthedocs.io/en/latest/supported_profilers/centrifuge/) |
| `diamond`    | One row per read, 3 columns                                      | `diamond blastx --outfmt 102`                                                    | [DIAMOND](https://taxpasta.readthedocs.io/en/latest/supported_profilers/diamond/)       |
| `ganon`      | Report (`.tre`), 9 columns                                       | `ganon report`                                                                   | [ganon](https://taxpasta.readthedocs.io/en/latest/supported_profilers/ganon/)           |
| `kaiju`      | Table with header, 5 columns                                     | `kaiju2table -r <rank>`; not the output of `kaiju`                               | [Kaiju](https://taxpasta.readthedocs.io/en/latest/supported_profilers/kaiju/)           |
| `kmcp`       | Table with header, 17 columns                                    | `kmcp profile`                                                                   | [KMCP](https://taxpasta.readthedocs.io/en/latest/supported_profilers/kmcp/)             |
| `kraken2`    | Report, 6 columns (8 with `--report-minimizer-data`)             | `kraken2 --report <file>`; not `--output`                                        | [Kraken2](https://taxpasta.readthedocs.io/en/latest/supported_profilers/kraken2/)       |
| `krakenuniq` | Report with 2 comment lines and a header, 9 columns              | `krakenuniq --report-file <file>`                                                | [KrakenUniq](https://taxpasta.readthedocs.io/en/latest/supported_profilers/krakenuniq/) |
| `megan6`     | Taxonomy ID and count, 2 columns (MEGAN6 or MALT)                | `rma2info -i <file.rma6> -c2c Taxonomy -o <file>`; not the `.rma6` file          | [MEGAN6/MALT](https://taxpasta.readthedocs.io/en/latest/supported_profilers/megan6/)    |
| `metaphlan`  | Profile with `#` comment lines, 4 columns                        | `metaphlan -o <file>`                                                            | [MetaPhlAn](https://taxpasta.readthedocs.io/en/latest/supported_profilers/metaphlan/)   |
| `motus`      | Profile with 3 comment lines, taxonomy IDs and counts, 3 columns | `motus profile -p -c -o <file>`                                                  | [mOTUs](https://taxpasta.readthedocs.io/en/latest/supported_profilers/motus/)           |

Notes:

- `kaiju2table` summarises the reads at one rank, so ranks below it are missing from the profile.
- For ganon, taxpasta uses only the reads with a unique match, and it cuts IDs such as `562.9` to 562.
- MetaPhlAn files need the fourth column (`additional_species`), which may be empty, and must not be gzipped. The files of
  the other profilers may be gzipped (`.gz`).
- `taxonomy_db: GTDB` is not possible with raw output, because no lineage columns are added; see
  [taxonomy database](usage.md#taxonomy-database---taxdump).

With `--save_standardised_profiles`, the tables made from raw output are saved in `taxpasta_standardise/`.

## Abundance semantics

taxpasta's `count` column does not mean the same for every profiler. The conversion to CAMI format has two modes:

| Mode     | Profilers                                                                            | Meaning of `count`                                                  | Conversion                                                      |
| -------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------- | --------------------------------------------------------------- |
| `direct` | kraken2, krakenuniq, centrifuge, bracken, kaiju, kmcp, ganon, diamond, megan6, motus | reads assigned directly to the taxon                                | summed over all descendants to obtain clade abundances per rank |
| `clade`  | metaphlan                                                                            | cumulative clade relative abundance (every lineage level is listed) | used as is                                                      |

The mode follows from the `classifier` column (`clade` if the name starts with `metaphlan`), unless the samplesheet column
`abundance_mode` sets it. Cumulative values converted as `direct` are not detected, because the result still sums to 100 %.
Set `abundance_mode` to `clade` if a profile lists cumulative values under another classifier name.

## Output of nf-core/taxprofiler

[nf-core/taxprofiler](https://nf-co.re/taxprofiler) runs taxpasta when `--run_profile_standardisation` is set:

```bash
nextflow run nf-core/taxprofiler \
  --input samplesheet.csv --databases databases.csv \
  --run_kraken2 --run_metaphlan --perform_runmerging \
  --run_profile_standardisation \
  --outdir taxprofiler_results -profile docker
```

It writes one table per profiler and database, `taxpasta/<tool>_<database>*.tsv`
([documentation](https://nf-co.re/taxprofiler/output#taxpasta)):

- With several profiles, the table has one column of counts per profile, named after the profile file without its last
  extension, e.g. `sample1_run1_db1.kraken2.kraken2.report`. With `--perform_runmerging`, the run (`run1`) is missing from
  the name. List the table once per sample and name the column in `count_column`.
- With a single profile, the column is named `count`, and `count_column` stays empty.

Show the names with `head -n 1 <table>`, since they depend on the profiler and the taxprofiler version:

```csv title="samplesheet.csv"
sample_id,label,classifier,taxpasta_file,count_column
sample1,sample1_kraken2,kraken2,taxprofiler_results/taxpasta/kraken2_db1.tsv,sample1_db1.kraken2.kraken2.report
sample2,sample2_kraken2,kraken2,taxprofiler_results/taxpasta/kraken2_db1.tsv,sample2_db1.kraken2.kraken2.report
sample1,sample1_metaphlan,metaphlan,taxprofiler_results/taxpasta/metaphlan_db2.tsv,sample1_db2.metaphlan_profile
sample2,sample2_metaphlan,metaphlan,taxprofiler_results/taxpasta/metaphlan_db2.tsv,sample2_db2.metaphlan_profile
```

- The `classifier` of MetaPhlAn tables must start with `metaphlan`, because their values are cumulative.
- MALT tables are named `megan6_<database>.tsv`.
- For Bracken, use `bracken_<database>.tsv`. The table `kraken2_<database>-bracken.tsv` holds the counts before the
  re-estimation.
- Profiles of several sequencing runs of a sample are not added up by taxbencher; use `--perform_runmerging`.
- Use the `variant` column for several databases of one profiler.
- Column names may only contain letters, digits, `.`, `_` and `-`; change other names in the table.
- sylph, melon and MetaCache results are not standardised by taxprofiler and cannot be used.

Without `--run_profile_standardisation`, the raw files of taxprofiler can be listed instead, if they are of the kind given in
the table above (for Centrifuge `*.centrifuge.txt`, for Kaiju `*.kaijutable.txt`).

## Checking files before a run

The [helper scripts](usage.md#helper-scripts) check the layout without running the pipeline:

```bash
# Raw output: number of columns, header, taxonomy IDs and counts
python3 bin/validate_profiler_format.py kraken2 sample1.kreport
python3 bin/validate_profiler_format.py kraken2 --show-spec

# taxpasta tables, also with one column per sample
python3 bin/validate_taxpasta.py --strict sample1_kraken2.tsv
python3 bin/validate_taxpasta.py --strict --count-column sample1_db1.kraken2.kraken2.report kraken2_db1.tsv
```

### "Unexpected report format. It has X columns but only Y are expected"

taxpasta received another kind of file than the one in the table above, for example the output per read of Centrifuge
(8 columns) instead of the report of `centrifuge-kreport` (6 columns).

### Profiles in the results

`taxpasta_to_bioboxes/` holds the converted profile of each row and a table with its
[conversion quality](output.md#conversion-quality). Check a profile with:

```bash
python3 bin/validate_bioboxes.py --strict results/taxpasta_to_bioboxes/sample1_kraken2.bioboxes
```
