# Test data

All test inputs are small, synthetic profiles restricted to a handful of taxa.

| Path | Used by | Content |
|------|---------|---------|
| `samplesheet_test.csv`, `taxpasta/sample*_*.tsv` | `-profile test` | Three pre-standardised taxpasta profiles (Francisellaceae) for one sample `test_sample` |
| `samplesheet_test_raw.csv`, `profiler_outputs/` | `-profile test_raw` | Raw Kraken2 / Centrifuge / MetaPhlAn outputs for `test_sample` (E. coli, S. aureus, B. pseudomallei, M. smithii) |
| `samplesheet_realistic.csv`, `taxpasta/realistic_*.tsv` | `-profile test_realistic` | Larger profiles (~50 taxa incl. strains) for sample `test1` |
| `samplesheet_multisample.csv`, `gold_standard_multisample.bioboxes` | `-profile test_multisample` | The realistic profiles listed for two samples `sA` and `sB`, with two kraken2 variants (the `dbB` variant uses the Centrifuge profile) |
| `samplesheet_multisample_partial_variant.csv` | `tests/multisample.nf.test` | As above, with a `variant` on only one of the two kraken2 rows |
| `samplesheet_multisample_wide.csv`, `taxpasta/multisample_kraken2.tsv`(`.gz`) | `tests/multisample.nf.test` | One taxpasta table with a column per sample: `sA` holds the realistic Kraken2 and `sB` the realistic Centrifuge counts; taxonomy ID 999999, which is not in the taxonomy, occurs only in `sC` |
| `samplesheet_bad_count_column.csv` | `tests/input_validation.nf.test` | A `count_column` value with shell characters |
| `samplesheet_raw_spelling.csv` | `tests/results.nf.test` | The raw Kraken2 and MetaPhlAn outputs with the classifier names `Kraken2` and `MetaPhlAn4` |
| `gold_standard.bioboxes` | `test` | Truth for `test_sample` (Francisellaceae composition) |
| `gold_standard_raw.bioboxes` | `test_raw` | Truth for `test_sample` matching the raw profiler outputs |
| `gold_standard_realistic.bioboxes` | `test_realistic` | Truth for `test1` |
| `samplesheet_lineage.csv`, `taxpasta/lineage_*.tsv`, `gold_standard_lineage.bioboxes` | `tests/input_validation.nf.test` | Two samples with taxpasta lineage columns, evaluated without a taxdump |
| `samplesheet_lineage_no_rank.csv`, `samplesheet_lineage_mixed.csv` | `tests/input_validation.nf.test` | Profiles of which some lack a lineage column, so that a taxdump is needed |
| `samplesheet_bad_pooled_name.csv` | `tests/input_validation.nf.test` | `kraken2` with variant `dbA` and a classifier `kraken2_dbA`, which give the same pooled name |
| `samplesheet_bad_leading_dash.csv` | `tests/input_validation.nf.test` | A `variant` value that starts with `-` |
| `truth/*.tsv` | fixture generation | Species/strain level compositions the gold standards are derived from |
| `taxonomy/taxdump.tar.gz` | all profiles | Reduced NCBI taxonomy, see `taxonomy/README.md` |

## Regenerating the gold standards

The gold standards are proper CAMI profiles: every rank sums to 100 % and `TAXPATH`
holds one taxonomy ID per rank of `@Ranks`. They are derived from the species/strain
level truth tables with the pipeline's own helper script and the reduced taxonomy:

```bash
python3 bin/fix_gold_standard.py -i assets/test_data/truth/truth_test1.tsv \
    -o assets/test_data/gold_standard_realistic.bioboxes \
    --taxdump assets/test_data/taxonomy/taxdump.tar.gz --fill-higher-ranks
```

`bin/regenerate_test_fixtures.sh` runs this for all gold standards and also
rebuilds the module test fixtures under `modules/local/*/testdata/` (converted
profiles and OPAL results).

## Known mislabelled taxon

The raw test files and the reduced taxdump name taxonomy ID 272631 _Burkholderia pseudomallei_ K96243. In the NCBI taxonomy,
272631 is _Mycobacterium leprae_ TN and _B. pseudomallei_ K96243 is 272560. The name was kept, because the reduced taxdump,
the gold standards and the expected values of the tests depend on it. The files agree with each other, so the tests are valid.
