# Raw Profiler Input Guide

This guide describes how to use raw taxonomic profiler outputs directly with taxbencher, without requiring pre-standardization through taxpasta.

## Overview

taxbencher automatically detects and standardizes raw profiler outputs using the integrated TAXPASTA_STANDARDISE module. You can provide either:

1. **Pre-standardized** taxpasta TSV files (`.tsv`, `.txt`)
2. **Raw profiler outputs** (automatically standardized during pipeline execution)

The pipeline determines which inputs need standardization from the file extension **and** the header: a `.tsv`/`.txt` file (also gzipped) whose header row contains `taxonomy_id` and `count`, or the column named in `count_column`, is treated as taxpasta output, anything else is standardised with taxpasta (so raw DIAMOND or MEGAN6 text files are handled correctly). The header of remote files is read as well; if this fails, a warning is shown and the extension decides.

## Supported Profilers

taxbencher supports all profilers compatible with [taxpasta](https://taxpasta.readthedocs.io/):

| Profiler        | Supported Versions | Common Extensions           | Format Description                                                            |
| --------------- | ------------------ | --------------------------- | ----------------------------------------------------------------------------- |
| **Bracken**     | Latest             | `.kreport`, `.bracken`      | Kraken-style report with re-estimated abundances                              |
| **Centrifuge**  | Latest             | `.report`                   | 6-column TSV: percentage, numReads, numUniqueReads, rank, taxID, name         |
| **DIAMOND**     | Latest             | `.diamond`, `.tsv`          | Taxonomic assignment output from DIAMOND+MEGAN workflow                       |
| **ganon**       | Latest             | `.ganon`, `.out`            | ganon taxonomic profiling output                                              |
| **Kaiju**       | Latest             | `.kaiju`, `.out`            | Kaiju taxonomic classification summary                                        |
| **KMCP**        | Latest             | `.kmcp`, `.out`             | KMCP profiling results                                                        |
| **Kraken2**     | Latest             | `.kreport`, `.kreport2`     | 6-column report: percentage, clade_reads, taxon_reads, rank, taxID, name      |
| **KrakenUniq**  | Latest             | `.krakenuniq`, `.kreport`   | KrakenUniq-specific report format                                             |
| **MEGAN6/MALT** | MEGAN6             | `.megan`, `.rma6`           | MEGAN6 taxonomic summary files                                                |
| **MetaPhlAn**   | 3.x, 4.x           | `.profile`, `.mpa`, `.mpa3` | 4-column TSV: clade_name, NCBI_tax_id, relative_abundance, additional_species |
| **mOTUs**       | Latest             | `.motus`, `.out`            | mOTUs taxonomic profiling output                                              |

## File Extension Detection

The pipeline inspects extension and header to determine processing:

### Standardized Format (Pass-Through)

- `.tsv` / `.txt` files, also gzipped (`.gz`), whose first line contains the columns `taxonomy_id` and `count`, or
  `taxonomy_id` and the column named in `count_column` (taxpasta `standardise`/`merge` output, optionally with `--add-name`, `--add-rank`,
  `--add-lineage`, `--add-id-lineage`, `--add-rank-lineage` columns)

A table with a `taxonomy_id` column but without a column for the counts stops the run with a message that lists the
columns. Raw Bracken output also has a `taxonomy_id` column; it is recognised by its `taxonomy_lvl` column.

**These files bypass standardization** and go directly to bioboxes conversion. When the lineage
columns are present they are used for TAXPATH/TAXPATHSN and no NCBI taxonomy database is needed.

### Raw Formats (Auto-Standardized)

All other files (including `.tsv`/`.txt` files without a `taxonomy_id` column) trigger the TAXPASTA_STANDARDISE module; the `classifier` column must then be one of taxpasta's profiler names (`bracken`, `centrifuge`, `diamond`, `ganon`, `kaiju`, `kmcp`, `kraken2`, `krakenuniq`, `megan6`, `metaphlan`, `motus`):

- `.kreport`, `.kreport2` - Kraken2/Bracken
- `.report` - Centrifuge
- `.out` - Kaiju/ganon/KMCP/mOTUs
- `.profile`, `.mpa`, `.mpa3` - MetaPhlAn
- `.diamond` - DIAMOND
- `.motus` - mOTUs
- `.megan`, `.rma6` - MEGAN6
- `.krakenuniq` - KrakenUniq
- `.kaiju` - Kaiju
- `.bracken` - Bracken
- `.ganon` - ganon
- `.kmcp` - KMCP

## Samplesheet Format

### Example with Raw Profiler Outputs

```csv
sample_id,label,classifier,taxpasta_file,taxonomy_db
sample1,sample1_kraken2,kraken2,/path/to/sample1.kreport,NCBI
sample1,sample1_metaphlan,metaphlan,/path/to/sample1.profile,NCBI
sample1,sample1_centrifuge,centrifuge,/path/to/sample1.report,NCBI
sample2,sample2_kaiju,kaiju,/path/to/sample2.kaiju.out,NCBI
sample2,sample2_bracken,bracken,/path/to/sample2.bracken,NCBI
```

### Example with Pre-Standardized Files

```csv
sample_id,label,classifier,taxpasta_file,taxonomy_db
sample1,sample1_kraken2,kraken2,/path/to/sample1_kraken2.tsv,NCBI
sample1,sample1_metaphlan,metaphlan,/path/to/sample1_metaphlan.tsv,NCBI
```

### Mixed Format (Both Raw and Standardized)

```csv
sample_id,label,classifier,taxpasta_file,taxonomy_db
sample1,sample1_kraken2,kraken2,/path/to/sample1.kreport,NCBI
sample1,sample1_metaphlan,metaphlan,/path/to/sample1_metaphlan.tsv,NCBI
sample2,sample2_centrifuge,centrifuge,/path/to/sample2_centrifuge.tsv,NCBI
```

The pipeline handles mixed inputs automatically. Relative paths are resolved against the samplesheet's
directory, then the launch directory; absolute paths and remote URIs (`s3://`, `https://`, ...) are used as given.

## Column Specifications

Values of `sample_id`, `label`, `classifier`, `variant` and `count_column` must not start with `-`.

### Required Columns

1. **sample_id** (string, no spaces, commas or pipes)
   - Biological sample identifier for grouping results; must equal a `@SampleID` of the gold standard
   - Example: `sample1`, `patient_42`, `site_A`

2. **label** (string, unique, no spaces, commas or pipes)
   - Name of this profile in OPAL and in all outputs, e.g. `sample1_kraken2`

3. **classifier** (string; letters, digits, `.`, `_` and `-` only)
   - Taxonomic profiler name
   - Raw outputs: must be a supported profiler (case is ignored; names starting with `metaphlan` mean
     `metaphlan`). Standardised profiles may use any name
   - Example: `kraken2`, `metaphlan`, `centrifuge`

4. **taxpasta_file** (file path)
   - Path to profiler output file (absolute, relative to the samplesheet, or a remote URI)
   - Must exist and be readable
   - Extension and header determine processing (standardized vs. raw)

### Optional Columns

5. **variant** (string; letters, digits, `.`, `_` and `-` only; not a bare number: `db2`, not `2`)
   - Database or setting of the profiler, e.g. `dbA`. The cross-sample summary pools rows under
     `<classifier>_<variant>`, or `<classifier>` when empty
   - Does not affect the profiler or the abundance mode

6. **taxonomy_db** (string, default: `NCBI`)
   - Taxonomy database used by the profiler
   - Options: `NCBI`, `GTDB`
   - `NCBI` profiles get their lineages from the NCBI taxdump (`--taxdump`, read with taxopy); `GTDB`
     profiles must carry taxpasta lineage columns (`--add-id-lineage --add-rank-lineage --add-lineage` with a
     GTDB taxonomy) because the pipeline only resolves NCBI taxonomy IDs; raw outputs with `GTDB` are rejected

7. **count_column** (string; letters, digits, `.`, `_` and `-` only; not a bare number)
   - Column with the counts of this sample in a taxpasta table with one column per sample (nf-core/taxprofiler,
     `taxpasta merge`). Several rows may refer to the same file
   - The named column is used even if the table also has a `count` column. An exact name is preferred to one that
     differs in upper and lower case
   - `taxpasta merge` names the columns after the profile files without their last extension, e.g.
     `sample1_run1_db1.kraken2.kraken2.report`. Change the name in the table if it contains other characters
   - Only for standardised tables; the run stops if it is set for raw profiler output

## Abundance semantics

taxpasta's `count` column has different meanings per profiler and the conversion to CAMI format accounts for
that (`--abundance-mode` of `bin/taxpasta_to_bioboxes.py`, chosen from the `classifier` column):

| Mode     | Profilers                                                                            | Meaning of `count`                                                  | Conversion                                                      |
| -------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------- | --------------------------------------------------------------- |
| `direct` | kraken2, krakenuniq, centrifuge, bracken, kaiju, kmcp, ganon, diamond, megan6, motus | reads assigned directly to the taxon                                | summed over all descendants to obtain clade abundances per rank |
| `clade`  | metaphlan                                                                            | cumulative clade relative abundance (every lineage level is listed) | used as is                                                      |

Choosing the wrong mode produces per-rank sums above 100 % and the conversion fails with an explicit message.
Override per row with `abundance_mode` in the module `meta` map if a custom profile needs the other mode.

## Format Requirements by Profiler

### Bracken

**Format**: Kraken-style report (6 columns, tab-separated)

```
percentage  clade_reads  taxon_reads  rank  taxID  scientific_name
```

**Extensions**: `.kreport`, `.bracken`

### Centrifuge

**Format**: Report format (6 columns, tab-separated)

```
percentage  numReads  numUniqueReads  rank  taxID  name
```

**Extensions**: `.report`

**Example**:

```
50.00	5	5	S	562	Escherichia coli
30.00	3	3	S	1280	Staphylococcus aureus
20.00	2	2	S	272631	Burkholderia pseudomallei
```

### DIAMOND

**Format**: DIAMOND taxonomic assignment output
**Extensions**: `.diamond`, `.tsv`

### ganon

**Format**: ganon profiling output
**Extensions**: `.ganon`, `.out`

### Kaiju

**Format**: Kaiju summary table
**Extensions**: `.kaiju`, `.out`

### KMCP

**Format**: KMCP profiling results
**Extensions**: `.kmcp`, `.out`

### Kraken2

**Format**: Report format (6 columns, tab-separated)

```
percentage  clade_reads  taxon_reads  rank  taxID  scientific_name
```

**Extensions**: `.kreport`, `.kreport2`

**Example**:

```
 99.95	9995	9995	U	0	unclassified
  0.05	5	0	R	1	root
  0.03	3	0	D	2	  Bacteria
  0.02	2	0	P	1224	    Pseudomonadota
  0.01	1	1	G	561	            Escherichia
```

### KrakenUniq

**Format**: KrakenUniq-specific report
**Extensions**: `.krakenuniq`, `.kreport`

### MEGAN6/MALT

**Format**: MEGAN6 taxonomic summary
**Extensions**: `.megan`, `.rma6`

### MetaPhlAn

**Format**: Profile format (4 columns, tab-separated)

```
clade_name  NCBI_tax_id  relative_abundance  additional_species
```

**Extensions**: `.profile`, `.mpa`, `.mpa3`

**Example**:

```
#clade_name	NCBI_tax_id	relative_abundance	additional_species
k__Bacteria	2	98.5
p__Proteobacteria	1224	85.3
c__Gammaproteobacteria	1236	75.2
o__Enterobacterales	91347	60.1
f__Enterobacteriaceae	543	55.0
g__Escherichia	561	50.0
s__Escherichia_coli	562	50.0
```

**Note**: MetaPhlAn files must have 4 columns. The `additional_species` column may be empty but must be present.

### mOTUs

**Format**: mOTUs profiling output
**Extensions**: `.motus`, `.out`

## Workflow Architecture

### Automatic Format Detection

The pipeline uses Nextflow channel branching to detect formats:

```groovy
ch_samplesheet
    // inspectProfile() checks the extension and the column names in the first line of the file
    .map { meta, file -> [meta, file, inspectProfile(meta, file, readColumns(file))] }
    .branch { meta, file, profile ->
        standardised: profile.standardised
        raw: true
    }
    .set { ch_branched }
```

### Processing Flow

```
Raw Profiler Outputs (.kreport, .report, .profile, etc.)
    ↓
[TAXPASTA_STANDARDISE] - Convert to taxpasta TSV format
    ↓
    ├──→ Mix with pre-standardized files (.tsv, .txt)
    ↓
[TAXPASTA_TO_BIOBOXES] - Convert to CAMI Bioboxes format
    ↓
[OPAL] - Evaluate against gold standard
    ↓
Results
```

### Channel Operations

1. **Branch**: Split inputs by format
   - `raw`: Files needing standardization
   - `standardised`: Files ready for bioboxes conversion

2. **Standardize**: Run taxpasta on raw files

   ```groovy
   TAXPASTA_STANDARDISE(ch_branched.raw)
   ```

3. **Mix**: Combine standardized outputs

   ```groovy
   ch_taxpasta = TAXPASTA_STANDARDISE.out.tsv.mix(ch_branched.standardised)
   ```

4. **Convert**: Transform to bioboxes format
   ```groovy
   TAXPASTA_TO_BIOBOXES(ch_taxpasta)
   ```

## Integration with nf-core/taxprofiler

taxbencher is designed to work seamlessly with outputs from [nf-core/taxprofiler](https://nf-co.re/taxprofiler).

### Using taxprofiler Outputs

If you ran taxprofiler with `--run_taxpasta`, use the standardized TSV files:

```bash
# taxprofiler output
taxprofiler_results/taxpasta/*.tsv
```

**Samplesheet**:

```csv
sample,classifier,taxpasta_file,taxonomy_db
sample1,kraken2,taxprofiler_results/taxpasta/sample1_kraken2.tsv,NCBI
sample1,metaphlan,taxprofiler_results/taxpasta/sample1_metaphlan.tsv,NCBI
```

If you have raw profiler outputs from taxprofiler:

```bash
# taxprofiler raw outputs
taxprofiler_results/kraken2/*.kreport
taxprofiler_results/metaphlan/*.profile
taxprofiler_results/centrifuge/*.report
```

**Samplesheet**:

```csv
sample,classifier,taxpasta_file,taxonomy_db
sample1,kraken2,taxprofiler_results/kraken2/sample1.kreport,NCBI
sample1,metaphlan,taxprofiler_results/metaphlan/sample1.profile,NCBI
sample1,centrifuge,taxprofiler_results/centrifuge/sample1.report,NCBI
```

## Validation

### Pre-Flight Checks

Before running the pipeline, validate your files:

**For raw profiler outputs** (NEW in v1.0.2):

```bash
# Validate file format matches profiler expectations
python3 bin/validate_profiler_format.py kraken2 /path/to/sample.kreport
python3 bin/validate_profiler_format.py metaphlan /path/to/sample.profile
python3 bin/validate_profiler_format.py centrifuge /path/to/sample.report

# Show format specification for a profiler
python3 bin/validate_profiler_format.py kraken2 --show-spec
```

**For standardized files**:

```bash
python3 bin/validate_taxpasta.py /path/to/sample.tsv
```

**For gold standard**:

```bash
python3 bin/validate_bioboxes.py gold_standard.bioboxes
```

### Common Issues

#### Issue: "Unexpected report format. It has X columns but only Y are expected"

**Cause**: Profiler output format doesn't match taxpasta expectations

**Solutions**:

- Verify profiler version compatibility
- Check that output file is in the correct format (e.g., Centrifuge report, not classification output)
- Consult profiler documentation for output format options

#### Issue: "Column not found in header"

**Cause**: Missing required columns in profiler output

**Solutions**:

- MetaPhlAn files must have 4 columns (including `additional_species`)
- Centrifuge must use report format (6 columns), not classification format (8 columns)
- Check profiler run parameters to ensure correct output format

#### Issue: "File extension not recognized"

**Cause**: File extension not in schema validation pattern

**Solutions**:

- Use one of the supported extensions listed above
- Rename file to use standard extension (e.g., `.kreport` for Kraken2)
- For standardized files, use `.tsv` or `.txt`

## Testing

The pipeline includes comprehensive tests for raw profiler inputs:

**Test raw profiler standardization**:

```bash
nf-test test modules/local/taxpasta_standardise/tests/main.nf.test
```

**Test full pipeline with raw inputs**:

```bash
nextflow run . -profile test_raw,conda
```

**Test with your own data**:

```bash
nextflow run . \
  --input samplesheet_raw.csv \
  --gold_standard gold_standard.bioboxes \
  --outdir results \
  -profile docker
```

**Save standardised profiles** (optional):

```bash
nextflow run . \
  --input samplesheet_raw.csv \
  --gold_standard gold_standard.bioboxes \
  --save_standardised_profiles \
  --outdir results \
  -profile docker
```

When `--save_standardised_profiles` is used, the intermediate taxpasta TSV files will be saved to `results/taxpasta_standardise/` for inspection or reuse.

## Performance Considerations

### When to Pre-Standardize

**Use raw inputs** when:

- Working with fresh profiler outputs
- Processing outputs from nf-core/taxprofiler without taxpasta
- Simplifying workflow (one less manual step)

**Pre-standardize with taxpasta** when:

- Processing large batches (can parallelize independently)
- Reusing standardized files across multiple analyses
- Troubleshooting format issues (easier to inspect TSV)

### Resource Requirements

The TAXPASTA_STANDARDISE module is lightweight:

- CPU: 2 cores (default)
- Memory: 6 GB (default)
- Time: < 1 minute per file (typically)

For large files or many samples, consider:

- Running on compute cluster with parallel execution
- Using `-profile conda` or `-profile singularity` for better reproducibility
- Adjusting `conf/base.config` resource allocations if needed

## References

- **taxpasta documentation**: https://taxpasta.readthedocs.io/
- **nf-core/taxprofiler**: https://nf-co.re/taxprofiler
- **CAMI Bioboxes format**: https://github.com/bioboxes/rfc/tree/master/data-format
- **Supported profilers**: https://taxpasta.readthedocs.io/en/latest/supported_profilers/

## Example Workflows

### Workflow 1: Kraken2 + MetaPhlAn Comparison

```bash
# Samplesheet: samplesheet.csv
# sample,classifier,taxpasta_file,taxonomy_db
# sample1,kraken2,data/sample1.kreport,NCBI
# sample1,metaphlan,data/sample1.profile,NCBI

nextflow run FOI-Bioinformatics/taxbencher \
  --input samplesheet.csv \
  --gold_standard gold_standard.bioboxes \
  --outdir results/kraken_vs_metaphlan \
  -profile docker
```

### Workflow 2: Multi-Tool Benchmarking

```bash
# Samplesheet with 5 profilers per sample
# sample,classifier,taxpasta_file,taxonomy_db
# sample1,kraken2,data/sample1.kreport,NCBI
# sample1,metaphlan,data/sample1.profile,NCBI
# sample1,centrifuge,data/sample1.report,NCBI
# sample1,kaiju,data/sample1.kaiju.out,NCBI
# sample1,bracken,data/sample1.bracken,NCBI

nextflow run FOI-Bioinformatics/taxbencher \
  --input samplesheet_multitool.csv \
  --gold_standard gold_standard.bioboxes \
  --outdir results/multitool_benchmark \
  -profile singularity \
  -resume
```

### Workflow 3: Mixed Standardized and Raw

```bash
# Samplesheet mixing formats
# sample,classifier,taxpasta_file,taxonomy_db
# sample1,kraken2,standardized/sample1_kraken2.tsv,NCBI
# sample1,metaphlan,raw/sample1.profile,NCBI
# sample2,centrifuge,raw/sample2.report,NCBI

nextflow run FOI-Bioinformatics/taxbencher \
  --input samplesheet_mixed.csv \
  --gold_standard gold_standard.bioboxes \
  --outdir results/mixed_formats \
  -profile conda
```

## Troubleshooting

### Enable Verbose Logging

```bash
nextflow run . -profile test_raw,docker -with-trace -with-report -with-timeline
```

### Check Standardization Output

Standardized files are published to:

```
results/taxpasta_standardise/
├── sample1_kraken2_standardised.tsv
├── sample1_metaphlan_standardised.tsv
└── sample1_centrifuge_standardised.tsv
```

Inspect these files to verify standardization:

```bash
head results/taxpasta_standardise/sample1_kraken2_standardised.tsv
```

Expected format:

```
taxonomy_id	count
562	50
1280	30
272631	20
```

### Check Bioboxes Conversion

Bioboxes files are published to:

```
results/taxpasta_to_bioboxes/
├── sample1_kraken2.bioboxes
├── sample1_metaphlan.bioboxes
└── sample1_centrifuge.bioboxes
```

Validate bioboxes format:

```bash
python3 bin/validate_bioboxes.py results/taxpasta_to_bioboxes/sample1_kraken2.bioboxes
```

### Debug Profile Detection

Add this to your samplesheet to test detection:

```csv
sample,classifier,taxpasta_file,taxonomy_db
test_raw,kraken2,test.kreport,NCBI
test_std,kraken2,test.tsv,NCBI
```

The `.kreport` file will trigger standardization; the `.tsv` file will not if it has a taxpasta header.
