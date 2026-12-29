# Troubleshooting Gold Standard Files

This guide describes how to check and repair gold standard files. The scripts are described under
[helper scripts](usage.md#helper-scripts); they need a clone of the repository, and the repair script needs taxopy.

## Quick Validation

Always validate your gold standard file before running the pipeline:

```bash
python3 bin/validate_bioboxes.py --strict gold_standard.bioboxes
```

## Common Issues and Fixes

### Issue 1: Column Count Mismatch

**Error:**

```
[my_sample] Line 6: no value for PERCENTAGE (expected 5 columns, got 4)
```

**Cause:** The column header lists a column that OPAL reads (TAXID, RANK, TAXPATH, TAXPATHSN or PERCENTAGE), but the
data row has no such field. Other columns, such as `_CAMI_GENOMEID`, may be missing at the end of a row.

**Fix:** Add a missing TAXID, RANK or PERCENTAGE by hand; `fix_gold_standard.py` cannot derive these values and skips
such rows with a warning. Missing TAXPATH and TAXPATHSN values are rebuilt by the script if the row has a value in the
PERCENTAGE column:

```bash
python3 bin/fix_gold_standard.py \
  -i gold_standard.bioboxes \
  -o gold_standard_fixed.bioboxes \
  -s your_sample_id
```

### Issue 2: Unsupported Ranks

**Error:**

```
[my_sample] Data contains ranks unsupported by OPAL: ['cellular root', 'domain', 'no rank', 'root', 'unknown']. Use fix_gold_standard.py to drop or remap them.
```

**Cause:** OPAL only supports standard CAMI ranks: `superkingdom`, `phylum`, `class`, `order`, `family`, `genus`, `species`, `strain`

**Fix:** The `fix_gold_standard.py` script automatically:

- Reconstructs TAXPATH/TAXPATHSN from the NCBI taxonomy (taxopy), one element per rank of `@Ranks`; merged
  (outdated) taxonomy IDs are replaced by their current ID
- Filters out unsupported ranks (root, no rank, kingdom, cellular root, etc.)
- Maps `domain` and `acellular root` (Viruses) → `superkingdom`, and `subspecies`/`no rank` below species →
  `strain`; taxa below the strain level are aggregated into their strain ancestor
- Optionally derives higher ranks from species/strain level truth (`--fill-higher-ranks`)
- Optionally rescales every rank to exactly 100 % (`--renormalise`)

Pass `--taxdump taxdump.tar.gz` (or an extracted taxdump directory) to use the same pinned NCBI taxonomy as
the pipeline (`--taxdump`); without it the current taxonomy is downloaded into the working directory.

### Issue 2b: Abundances do not sum to 100 % per rank

CAMI profiles are _per rank_: the entries of each rank (all species, all genera, ...) sum to 100 %, so a file
with eight ranks sums to 800 % in total. A gold standard whose ranks sum to much less than 100 % (for example
one that was normalised across all ranks) makes every OPAL abundance metric (L1 norm, Bray-Curtis, UniFrac)
meaningless. `validate_bioboxes.py` reports the per-rank sums; fix with
`fix_gold_standard.py --renormalise` when every organism of the sample is represented at each rank.

### Issue 2c: Only species (or strain) level truth is available

Simulated datasets often provide the truth at the species or strain level only. OPAL and the per-taxon comparison
evaluate only the ranks that have entries in the gold standard, so the higher ranks are missing from the results.
OPAL stops when the gold standard has no entries at the ranks used to rank classifiers (`--opal_ranks`, by default
superkingdom to species). The validator therefore rejects, for example, a gold standard with entries only at strain rank,
unless `--opal_ranks` includes this rank (`--opal-ranks` when the script is run by hand). Derive the higher ranks from the leaves:

```bash
python3 bin/fix_gold_standard.py -i truth_species.tsv -o gold_standard.bioboxes \
  -s my_sample --taxdump taxdump.tar.gz --fill-higher-ranks
```

The input may be a plain `TAXID<TAB>RANK<TAB>PERCENTAGE` table with the four `@` header lines
([example](usage.md#gold-standard-format)).

### Issue 2d: Sample ID does not match the samplesheet

OPAL matches predictions to the gold standard by `@SampleID` and silently skips profiles without a match.
The pipeline therefore refuses to start when a `sample_id` from the samplesheet has no `@SampleID` block in the
gold standard. Multi-sample gold standards (several `@SampleID` blocks in one file, separated by their own
header lines) are supported. Check them with `validate_bioboxes.py --strict --sample-id <id> <file>`, with one
`--sample-id` per sample.

### Issue 2e: Merged or unknown taxonomy IDs

**Error:**

```
1 taxonomy ID(s) were merged into another ID and cannot match the predictions: 469598 -> 562. Replace them by the current ID, ...
```

**Cause:** NCBI merges taxonomy IDs over time. Outdated IDs in predictions are translated to the current ID, so
an outdated ID in the gold standard would make a correct prediction count as an error. The pipeline does not
change the gold standard by itself.

**Fix:** Run the command given in the error message, or the equivalent below, and use the new file as
`--gold_standard`. The script needs Python with taxopy.

```bash
python3 bin/fix_gold_standard.py -i gold_standard.bioboxes \
  -o gold_standard_fixed.bioboxes --taxdump taxdump.tar.gz
```

Check its messages before using the result: rows with unknown taxonomy IDs are dropped, as are rows whose current
taxon has no node at the stated rank (for example a strain that was merged into its species).

Taxonomy IDs that are not in the taxdump (deleted, or newer than the taxdump) only give a warning, in the run
log and in `validation/<gold_standard>_validation.txt`. Such taxa cannot be matched by predictions converted with the same
taxdump. To run the check outside the pipeline, extract the archive first:

```bash
python3 bin/taxbencher_taxonomy.py extract taxdump.tar.gz taxdump
python3 bin/validate_bioboxes.py --strict gold_standard.bioboxes --taxdump taxdump
```

If a rank sums to more than 100 % after the repair, add `--renormalise` to the command (see
[CAMI gold standards](#cami-gold-standards)).

The check applies to gold standards with an `@TaxonomyID` starting with `NCBI`, and only when the pipeline
prepares a taxdump (see [usage](usage.md#taxonomy-database---taxdump)).

### Issue 2f: Strain identifiers of the form N.M

CAMI gold standards name genomes without an own taxonomy ID `N.M`, the `M`-th genome of NCBI taxonomy ID `N` (for
example `1121391.1`). They are accepted at strain rank, as `TAXID` and as last element of `TAXPATH`. At other ranks
they are an error.

`fix_gold_standard.py` writes these rows unchanged, with a warning. Outdated taxonomy IDs in their `TAXPATH` thus
remain, and the validator reports them as a warning. With `--fill-higher-ranks` their abundance is added to the higher
ranks, unless an ancestor is listed. With `--renormalise` the strain rank of such a sample is not rescaled. As for all
rows, zero abundances and columns such as `_CAMI_GENOMEID` are not written.

### Issue 2g: Viruses without a superkingdom

**Warning:**

```
[my_sample] 1 row(s) with an empty first TAXPATH element, i.e. without a superkingdom: 10665 (line 9). ...
```

**Cause:** Current NCBI taxdumps rank Viruses as `acellular root`. `fix_gold_standard.py --fill-higher-ranks` up to
version 1.5.0 did not map this rank to `superkingdom`, so its output has no superkingdom row for viruses. Predictions
now have this row, and correct ones would count as false positives at superkingdom rank. A path of two elements, such
as `|2732396`, is an error, because OPAL cannot read it.

**Fix:** Repair the file with `--fill-higher-ranks`. Without this option the script only completes `TAXPATH`: the
warning disappears, but the superkingdom row is still missing.

```bash
python3 bin/fix_gold_standard.py -i gold_standard.bioboxes \
  -o gold_standard_fixed.bioboxes --taxdump taxdump.tar.gz --fill-higher-ranks
```

The option adds missing entries at all higher ranks, not only for viruses. The warning does not stop the pipeline;
taxa that have no superkingdom in the NCBI taxonomy need no change.

### CAMI gold standards

Two files distributed with OPAL were tested: CAMI I high complexity (`gs_cami_i_hc`) and CAMI II mouse gut
(`gs_cami_ii_mg`, 64 samples). Both are accepted, but with a current NCBI taxdump they contain merged taxonomy IDs and need
the repair of issue 2e.

For CAMI II mouse gut, `--renormalise` is also needed. Some taxa have been reclassified since 2017, and in 3 of the 64
samples the lineages of the current taxonomy give sums of 101 to 104 % at phylum rank:

```bash
python3 bin/fix_gold_standard.py -i gs_cami_ii_mg.profile -o gold_standard.bioboxes \
  --taxdump taxdump.tar.gz --renormalise
```

The strain rank is not rescaled in these samples, because it has identifiers of the form `N.M`.

OPAL's HMP example (`gs_hmp_mc`) is rejected: in four rows, `TAXID` differs from the last element of `TAXPATH`, so it is
not clear which taxon is meant.

### Issue 3: Missing Required Headers

**Error:**

```
Missing required header: @SampleID
```

**Fix:** Add required metadata headers to your file:

```
@SampleID:your_sample_name
@Version:0.9.1
@Ranks:superkingdom|phylum|class|order|family|genus|species|strain
@TaxonomyID:NCBI
```

`@TaxonomyID` is recommended. CAMI gold standards lack it; the validator then gives a warning and reads the taxonomy
IDs as NCBI IDs.

## Validation Workflow

```bash
# 1. Validate your gold standard
python3 bin/validate_bioboxes.py --strict gold_standard.bioboxes

# 2. If validation fails, fix the file
python3 bin/fix_gold_standard.py \
  -i gold_standard.bioboxes \
  -o gold_standard_fixed.bioboxes \
  -s my_sample

# 3. Validate the fixed file
python3 bin/validate_bioboxes.py --strict gold_standard_fixed.bioboxes

# 4. Run the pipeline with the fixed file
nextflow run . \
  --input samplesheet.csv \
  --gold_standard gold_standard_fixed.bioboxes \
  --outdir results \
  -profile docker
```

## Validator Features

`validate_bioboxes.py` checks:

**Structure (errors; most of them stop OPAL):**

- Missing required headers (@SampleID, @Version, @Ranks)
- Missing required columns (TAXID, RANK, TAXPATH, PERCENTAGE)
- Data rows without a value for a column that OPAL reads, or with more fields than columns
- Evaluated samples (`--sample-id`, by default all) without an abundance above zero at the ranks of `--opal-ranks`
- Unsupported ranks in data (root, no rank, unknown, cellular root, domain, kingdom, subspecies)

**Values:**

- Invalid TAXIDs (non-integer or non-positive)
- Invalid percentages (out of range 0-100)
- Abundance sums per rank: above 100 % (error)
- Duplicate TAXID entries
- TAXPATH format validation
- TAXPATHSN/TAXPATH element count matching (warning)
- Missing @TaxonomyID (warning)
- Rows without a superkingdom in TAXPATH (warning)

**Statistics:**

- Total data rows
- Unique TAXIDs
- Percentage range and sum
- Ranks found

## Examples

### Valid File (passes all checks):

```
@SampleID:test1
@Version:0.9.1
@Ranks:superkingdom|phylum|class|order|family|genus|species|strain
@TaxonomyID:NCBI
@@TAXID	RANK	TAXPATH	TAXPATHSN	PERCENTAGE
2	superkingdom	2	Bacteria	100.0
1224	phylum	2|1224	Bacteria|Pseudomonadota	100.0
1236	class	2|1224|1236	Bacteria|Pseudomonadota|Gammaproteobacteria	100.0
```

Output:

```
✓ VALID: File conforms to CAMI Bioboxes format
```

### Invalid File (will fail):

```
@SampleID:test1
@Version:0.9.1
@Ranks:superkingdom|phylum|class
@TaxonomyID:NCBI
@@TAXID	RANK	TAXPATH	TAXPATHSN	PERCENTAGE
1	root	root	100.0
2	superkingdom	Bacteria	50.0
```

Output:

```
✗ [test1] Line 6: no value for PERCENTAGE (expected 5 columns, got 4)
✗ [test1] Line 7: no value for PERCENTAGE (expected 5 columns, got 4)
✗ INVALID: File has format issues
```

## Check before a run

The pipeline makes the same check at the start. To check first, use `--strict`, since the script otherwise exits with
status 0 also for invalid files:

```bash
python3 bin/validate_bioboxes.py --strict gold_standard.bioboxes &&
  nextflow run . --gold_standard gold_standard.bioboxes --input samplesheet.csv --outdir results -profile docker
```

## Reference

- CAMI Bioboxes format: https://github.com/bioboxes/rfc/tree/master/data-format
- OPAL documentation: https://github.com/CAMI-challenge/OPAL
- taxbencher pipeline: https://github.com/FOI-Bioinformatics/taxbencher
