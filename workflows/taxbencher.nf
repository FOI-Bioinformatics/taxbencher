/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    IMPORT MODULES / SUBWORKFLOWS / FUNCTIONS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/
include { VALIDATE_GOLD_STANDARD } from '../modules/local/validate_gold_standard/main'
include { PREPARE_TAXDUMP        } from '../modules/local/prepare_taxdump/main'
include { TAXPASTA_STANDARDISE   } from '../modules/local/taxpasta_standardise/main'
include { TAXPASTA_TO_BIOBOXES   } from '../modules/local/taxpasta_to_bioboxes/main'
include { OPAL_PER_SAMPLE        } from '../modules/local/opal_per_sample/main'
include { COMPARATIVE_ANALYSIS   } from '../modules/local/comparative_analysis/main'
include { BENCHMARK_SUMMARY      } from '../modules/local/benchmark_summary/main'
include { MULTIQC                } from '../modules/nf-core/multiqc/main'
include { paramsSummaryMap       } from 'plugin/nf-schema'
include { paramsSummaryMultiqc   } from '../subworkflows/nf-core/utils_nfcore_pipeline'
include { softwareVersionsToYAML } from '../subworkflows/nf-core/utils_nfcore_pipeline'
include { methodsDescriptionText } from '../subworkflows/local/utils_nfcore_taxbencher_pipeline'
include { taxpastaProfiler       } from '../subworkflows/local/utils_nfcore_taxbencher_pipeline'
include { taxpastaProfilers      } from '../subworkflows/local/utils_nfcore_taxbencher_pipeline'
include { pooledName             } from '../subworkflows/local/utils_nfcore_taxbencher_pipeline'

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    FUNCTIONS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

//
// Column name without byte order mark, surrounding blanks and quotes. Must agree with column_name() in
// bin/taxpasta_to_bioboxes.py; both compare the names without regard to case.
//
def columnName(String text) {
    return text.replace('\uFEFF', '').trim().replaceAll('^"|"$', '').trim()
}

//
// Whether taxpasta output may have this file name: .tsv or .txt, also gzipped
//
def isTableName(String name) {
    return name.toLowerCase() ==~ /.*\.(tsv|txt)(\.gz)?/
}

//
// Column names in the first line of a .tsv or .txt file (local or remote, also gzipped), or [] for other
// files and if the line cannot be read
//
def readColumns(input_file) {
    if (!isTableName(input_file.name)) {
        return []
    }
    def header = null
    try {
        header = input_file.newInputStream().withCloseable { stream ->
            def text = input_file.name.toLowerCase().endsWith('.gz') ? new java.util.zip.GZIPInputStream(stream) : stream
            text.newReader('UTF-8').readLine()
        }
    } catch (Exception e) {
        log.warn "[TAXBENCHER] Could not read the header of ${input_file.toUriString()} (${e.message ?: e}); assuming taxpasta format because of the file extension"
    }
    return header == null ? [] : header.split('\t', -1).collect { column -> columnName(column) }
}

//
// Log message with the first warnings in the report of bin/validate_bioboxes.py, or null if it has none.
// The script lists the most important warnings first, as '  ! <text>', and at most 50 of them.
//
def goldStandardWarnings(report) {
    def lines = report.getText('UTF-8').readLines()
    def listed = lines.findAll { line -> line.startsWith('  ! ') }.collect { line -> line.substring(4) }
    if (!listed) {
        return null
    }
    def omitted = lines.collect { line -> (line =~ /^  \.\.\. (\d+) more warnings$/) }.findAll { match -> match.find() }.collect { match -> match.group(1).toInteger() }
    def total = listed.size() + (omitted ? omitted[0] : 0)
    def shown = listed.take(5)
    def rest = total > shown.size() ? "\n  ... and ${total - shown.size()} more" : ''
    return "[TAXBENCHER] The gold standard has ${total} warning(s); see validation/${report.name} in the output directory:\n" +
        shown.collect { text -> "  - ${text}" }.join('\n') + rest
}

//
// Decide from the name and the columns (readColumns) of an input file
//   standardised: whether it already is a taxpasta standardised profile. A .tsv/.txt file with a
//                 'taxonomy_id' column and the count column of this sample (meta.count_column, or 'count')
//                 is considered standardised; anything else is sent through taxpasta (DIAMOND and MEGAN6
//                 raw outputs are also tab separated text files, so the extension alone is not enough).
//   lineage:      whether it has both lineage columns that bin/taxpasta_to_bioboxes.py needs to
//                 work without a taxdump (LineageColumnResolver.available).
// Files whose header could not be read are judged by extension only and count as lacking lineage columns.
//
def inspectProfile(meta, input_file, List columns) {
    def names = columns.collect { column -> column.toLowerCase() }
    def table = isTableName(input_file.name)
    if (table && !columns) {
        return [standardised: true, lineage: false]
    }
    // raw Bracken output also has a taxonomy_id column
    def bracken = names.contains('taxonomy_lvl') && !names.contains('count')
    if (!table || !names.contains('taxonomy_id') || bracken) {
        if (meta.count_column) {
            error(
                "${meta.label}: count_column '${meta.count_column}' is set for ${input_file.name}, which is not a taxpasta table. " +
                "It applies only to .tsv or .txt files (also gzipped) with a taxonomy_id column; leave it empty for raw profiler output."
            )
        }
        return [standardised: false, lineage: false]
    }
    // ANNOTATION_COLUMNS in bin/taxpasta_to_bioboxes.py
    def annotations = ['taxonomy_id', 'name', 'rank', 'id_lineage', 'rank_lineage', 'lineage']
    def count_columns = columns.findAll { column -> !(column.toLowerCase() in annotations) }
    def wanted = meta.count_column ?: 'count'
    if (!count_columns.any { column -> column.equalsIgnoreCase(wanted) }) {
        error(
            "${meta.label}: the taxpasta table ${input_file.name} has no count column '${wanted}' " +
            "(count columns: ${count_columns.join(', ') ?: 'none'}). " +
            (meta.count_column
                ? "Correct count_column in the samplesheet, or leave it empty if the counts are in a column named 'count'."
                : "If it has one column per sample, name the column of this sample in the samplesheet column count_column.")
        )
    }
    // as find_column() in bin/taxpasta_to_bioboxes.py: an exact name is preferred, otherwise it must be unique
    def used = ['taxonomy_id', wanted, 'id_lineage', 'rank_lineage', 'lineage'] + (wanted.equalsIgnoreCase('count') ? ['sample'] : [])
    def ambiguous = used.find { name ->
        def exact = columns.count { column -> column == name }
        exact > 1 || (exact == 0 && names.count { column -> column == name.toLowerCase() } > 1)
    }
    if (ambiguous) {
        error("${meta.label}: the taxpasta table ${input_file.name} has more than one column '${ambiguous}' (upper and lower case are not distinguished). Rename or remove one of them.")
    }
    return [standardised: true, lineage: names.containsAll(['id_lineage', 'rank_lineage'])]
}

//
// MultiQC custom content header of the conversion quality table
//
def conversionQcHeader() {
    def columns = [
        classified: ['Classified', 'Abundance placed at one or more of the reported ranks'],
        unclassified_pct: ['Unclassified', 'Abundance in taxonomy ID 0'],
        unresolved_pct: ['Unresolved', 'Abundance on taxonomy IDs that are not in the taxonomy. For cumulative profiles (MetaPhlAn) this is an estimate, usually a lower bound, see the log of the conversion'],
        above_rank_pct: ['Above ranks', 'Abundance on taxa above the highest reported rank, e.g. root'],
    ]
    def lines = [
        "id: 'taxbencher_conversion_qc'",
        "section_name: 'Conversion quality'",
        "description: 'Shares of the total input of each profile, in percent. Only the classified share is used in the converted profile. For cumulative profiles (MetaPhlAn) the unresolved share is an estimate, usually a lower bound.'",
        "plot_type: 'table'",
        "pconfig:",
        "    id: 'taxbencher_conversion_qc_table'",
        "    namespace: 'taxbencher'",
        "headers:",
    ] + columns.collectMany { name, texts ->
        [
            "    ${name}:",
            "        title: '${texts[0]}'",
            "        description: '${texts[1]}'",
            "        min: 0",
            "        max: 100",
            "        suffix: '%'",
            "        format: '{:,.2f}'",
        ]
    }
    return lines.collect { line -> "# ${line}\n" }.join('')
}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    RUN MAIN WORKFLOW
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

workflow TAXBENCHER {

    take:
    ch_input         // channel: [ [meta], path(input_file) ] - Can be taxpasta TSV or raw profiler output
    ch_gold_standard // channel: path(gold_standard.bioboxes) (value channel)
    ch_taxdump       // channel: path(taxdump.tar.gz) (value channel) or empty
    multiqc_config
    multiqc_logo
    multiqc_methods_description
    outdir

    main:

    def ch_versions = channel.empty()
    def ch_multiqc_files = channel.empty()

    // The header of every input file is read once, for the two decisions below. Several rows may refer to
    // the same file.
    def file_columns = [:]
    def ch_inspected = ch_input.map { meta, input_file ->
        def columns = file_columns.computeIfAbsent(input_file) { path -> readColumns(path) }
        [meta, input_file, inspectProfile(meta, input_file, columns)]
    }

    //
    // MODULE: Prepare one NCBI taxdump for the gold standard check and the lineage lookups of every
    // conversion: the --taxdump archive if given, otherwise a download ([]) if any NCBI profile lacks
    // lineage columns. GTDB profiles never use it.
    // The result is a value channel holding the directory, or [] when no taxdump was prepared.
    //
    def ch_taxdump_request = ch_taxdump
        .concat(
            ch_inspected
                .filter { meta, _file, profile -> meta.taxonomy_db != 'GTDB' && !profile.lineage }
                .map { _meta, _file, _profile -> [] }
        )
        .take(1)
    PREPARE_TAXDUMP(ch_taxdump_request)
    def ch_taxonomy = PREPARE_TAXDUMP.out.taxdump.toList().map { dirs -> dirs ? dirs[0] : [] }

    //
    // MODULE: Validate the gold standard (CAMI format, per-rank sums, one @SampleID block per sample,
    // no merged taxonomy IDs)
    // Downstream processes use the validated file so that OPAL never runs on a malformed gold standard.
    //
    def ch_sample_ids = ch_input.map { meta, _file -> meta.sample_id }.unique().collect()
    VALIDATE_GOLD_STANDARD(ch_gold_standard, ch_sample_ids, ch_taxonomy)
    def ch_gold_standard_validated = VALIDATE_GOLD_STANDARD.out.gold_standard
    VALIDATE_GOLD_STANDARD.out.report
        .subscribe { report ->
            def message = goldStandardWarnings(report)
            if (message) {
                log.warn message
            }
        }

    //
    // BRANCH: Separate inputs that need standardisation from those that don't
    //
    def ch_branched = ch_inspected
        .branch { meta, input_file, profile ->
            standardised: profile.standardised
                return [meta, input_file]
            needs_standardisation: true
                return [meta, input_file]
        }

    ch_branched.standardised
        .subscribe { meta, input_file ->
            log.info "[TAXBENCHER] Sample ${meta.sample_id} | Label ${meta.label} | Classifier ${meta.classifier}: Using pre-standardised profile ${input_file.name}"
        }

    //
    // Raw outputs need a taxpasta profiler and NCBI taxonomy IDs: standardisation adds no lineage
    // columns, which GTDB profiles require. Pre-standardised profiles are not restricted this way.
    //
    def ch_to_standardise = ch_branched.needs_standardisation
        .map { meta, input_file ->
            def profiler = taxpastaProfiler(meta.classifier)
            if (!profiler) {
                error(
                    "${meta.label}: classifier '${meta.classifier}' is not a taxpasta profiler, so ${input_file.name} cannot be standardised. " +
                    "Supported profilers: ${taxpastaProfilers().join(', ')}."
                )
            }
            if (meta.taxonomy_db == 'GTDB') {
                error(
                    "${meta.label}: taxonomy_db GTDB is not supported for raw profiler output (${input_file.name}). " +
                    "Provide taxpasta output with lineage columns (--add-id-lineage --add-rank-lineage --add-lineage)."
                )
            }
            [meta + [profiler: profiler], input_file]
        }

    ch_to_standardise
        .subscribe { meta, input_file ->
            log.info "[TAXBENCHER] Sample ${meta.sample_id} | Label ${meta.label} | Classifier ${meta.classifier}: Standardising raw profiler output ${input_file.name}"
        }

    //
    // MODULE: Standardise raw profiler outputs (only for files not already in taxpasta format)
    //
    TAXPASTA_STANDARDISE(ch_to_standardise)

    def ch_taxpasta = ch_branched.standardised
        .mix(TAXPASTA_STANDARDISE.out.standardised)

    //
    // MODULE: Convert taxpasta profiles to CAMI Bioboxes format
    //
    TAXPASTA_TO_BIOBOXES (
        ch_taxpasta,
        ch_taxonomy
    )

    //
    // One MultiQC table with the conversion quality of all profiles. The MultiQC header is added in a
    // second step, because collectFile accepts either a seed or the header of the collected files.
    //
    def ch_conversion_qc = TAXPASTA_TO_BIOBOXES.out.qc
        .map { _meta, tsv -> tsv }
        .collectFile(name: 'conversion_qc.tsv', keepHeader: true, sort: { tsv -> tsv.name })
        .map { tsv -> conversionQcHeader() + tsv.text }
        .collectFile(name: 'taxbencher_conversion_qc_mqc.tsv')
    ch_multiqc_files = ch_multiqc_files.mix(ch_conversion_qc)

    //
    // Group bioboxes by sample_id for per-sample OPAL evaluation.
    // Labels and files are kept in the same order so OPAL's -l matches the file list.
    //
    def ch_bioboxes_per_sample = TAXPASTA_TO_BIOBOXES.out.bioboxes
        // meta.classifier is left as it is, since the profiler and abundance mode are derived from it
        .map { meta, bioboxes -> [meta.sample_id, meta.label, pooledName(meta), bioboxes] }
        .groupTuple()
        .map { sample_id, labels, classifiers, bioboxes_files ->
            def order = (0..<labels.size()).toList().sort { index -> labels[index] }
            def sorted_labels = order.collect { index -> labels[index] }
            def sorted_classifiers = order.collect { index -> classifiers[index] }
            def sorted_files = order.collect { index -> bioboxes_files[index] }
            def meta_grouped = [
                id: sample_id,
                sample_id: sample_id,
                labels: sorted_labels.join(','),
                // classifier (with variant, if given) per label: BENCHMARK_SUMMARY pools samples by this name
                classifiers: sorted_classifiers.join(','),
                num_classifiers: sorted_labels.size()
            ]
            [meta_grouped, sorted_files]
        }

    //
    // MODULE: Run OPAL evaluation per sample_id
    //
    OPAL_PER_SAMPLE (
        ch_bioboxes_per_sample
            .combine(ch_gold_standard_validated)
            .map { meta, bioboxes_files, gold_std -> tuple(meta, gold_std, bioboxes_files) }
    )

    //
    // MODULE: Comparative analysis of classifiers per sample
    // Joined with the sample's bioboxes files so that per-taxon comparisons are possible.
    //
    def ch_comparative_input = OPAL_PER_SAMPLE.out.results
        .map { meta, opal_dir -> [meta.id, meta, opal_dir] }
        .join(ch_bioboxes_per_sample.map { meta, bioboxes_files -> [meta.id, bioboxes_files] }, failOnMismatch: true)
        .map { _id, meta, opal_dir, bioboxes_files -> [meta, opal_dir, bioboxes_files] }

    COMPARATIVE_ANALYSIS (
        ch_comparative_input,
        ch_gold_standard_validated
    )
    ch_multiqc_files = ch_multiqc_files.mix(COMPARATIVE_ANALYSIS.out.multiqc.map { _meta, mqc -> mqc })

    //
    // MODULE: Cross-sample summary (mean/median/sd per classifier and rank, ranking) for MultiQC
    //
    BENCHMARK_SUMMARY (
        // sorted so the task hash, and -resume, do not depend on completion order
        COMPARATIVE_ANALYSIS.out.metrics_wide.map { _meta, tsv -> tsv }.collect(sort: true)
    )
    ch_multiqc_files = ch_multiqc_files.mix(BENCHMARK_SUMMARY.out.multiqc.flatten())

    //
    // Collate and save software versions
    // All modules publish (process, tool, version) tuples to the 'versions' topic; MULTIQC emits its own
    // versions tuple because it consumes the collated topic and must not feed it.
    //
    def topic_versions = channel.topic("versions")
        .distinct()
        .branch { entry ->
            versions_file: entry instanceof Path
            versions_tuple: true
        }

    def topic_versions_string = topic_versions.versions_tuple
        .map { process, tool, version ->
            [ process[process.lastIndexOf(':')+1..-1], "  ${tool}: ${version}" ]
        }
        .groupTuple(by:0)
        .map { process, tool_versions ->
            tool_versions.unique().sort()
            "${process}:\n${tool_versions.join('\n')}"
        }

    def ch_collated_versions = softwareVersionsToYAML(ch_versions.mix(topic_versions.versions_file))
        .mix(topic_versions_string)
        .collectFile(
            storeDir: "${outdir}/pipeline_info",
            name:  'taxbencher_software_'  + 'mqc_'  + 'versions.yml',
            sort: true,
            newLine: true
        )

    //
    // MODULE: MultiQC
    //
    ch_multiqc_files = ch_multiqc_files.mix(ch_collated_versions)
    def ch_summary_params = paramsSummaryMap(parameters_schema: "nextflow_schema.json")
    def ch_workflow_summary = channel.value(paramsSummaryMultiqc(ch_summary_params))
    ch_multiqc_files = ch_multiqc_files.mix(ch_workflow_summary.collectFile(name: 'workflow_summary_mqc.yaml'))
    def ch_multiqc_custom_methods_description = multiqc_methods_description
        ? file(multiqc_methods_description, checkIfExists: true)
        : file("${projectDir}/assets/methods_description_template.yml", checkIfExists: true)
    def ch_methods_description = channel.value(methodsDescriptionText(ch_multiqc_custom_methods_description))
    ch_multiqc_files = ch_multiqc_files.mix(ch_methods_description.collectFile(name: 'methods_description_mqc.yaml', sort: true))
    MULTIQC(
        ch_multiqc_files.flatten().collect().map { files ->
            [
                [id: 'taxbencher'],
                files,
                multiqc_config
                    ? file(multiqc_config, checkIfExists: true)
                    : file("${projectDir}/assets/multiqc_config.yml", checkIfExists: true),
                multiqc_logo ? file(multiqc_logo, checkIfExists: true) : [],
                [],
                [],
            ]
        }
    )

    emit:
    opal_results   = OPAL_PER_SAMPLE.out.results                                    // channel: [ [meta], path(opal_results/) ]
    multiqc_report = MULTIQC.out.report.map { _meta, report -> [report] }.toList()  // channel: /path/to/multiqc_report.html
    versions       = ch_versions                                                    // channel: [ path(versions.yml) ]

}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    THE END
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/
