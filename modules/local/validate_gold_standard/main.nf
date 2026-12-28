process VALIDATE_GOLD_STANDARD {
    tag "$gold_standard.name"
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/python:3.11' :
        'quay.io/biocontainers/python:3.11' }"

    input:
    path gold_standard
    val  sample_ids          // list of sample IDs that must be present as @SampleID blocks
    path taxdump             // optional: extracted taxdump directory from PREPARE_TAXDUMP, or []

    output:
    path gold_standard        , emit: gold_standard   // the same file, emitted after successful validation
    path "*_validation.txt"   , emit: report
    tuple val("${task.process}"), val('python'), eval('python --version | sed "s/Python //"'), topic: versions, emit: versions_python
    tuple val("${task.process}"), val('validate_bioboxes'), eval('validate_bioboxes.py --version | sed "s/validate_bioboxes.py //"'), topic: versions, emit: versions_validate_bioboxes

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    // baseName is a plain string: unlike the path, it is not escaped for the shell
    def prefix = task.ext.prefix ?: gold_standard.baseName.replaceAll(/[^A-Za-z0-9._-]|^-/, '_')
    def ids = sample_ids instanceof List ? sample_ids : [sample_ids]
    def sample_args = ids.collect { id -> "--sample-id '${id}'" }.join(' ')
    def taxdump_arg = taxdump ? "--taxdump ${taxdump}" : ''
    """
    # Validate the CAMI profiling format (per-rank sums, TAXPATH structure, required headers)
    # and make sure every sample of the samplesheet has a gold standard block.
    # With a taxdump, merged taxonomy IDs are errors and unknown ones are warnings.
    # The exit status of the validator is kept (1 for an invalid file, 137 after an out-of-memory kill).
    status=0
    validate_bioboxes.py --strict ${sample_args} ${taxdump_arg} ${args} ${gold_standard} > ${prefix}_validation.txt 2>&1 || status=\$?
    if [ "\$status" -ne 0 ]; then
        echo "ERROR: gold standard ${gold_standard} failed validation:" >&2
        cat ${prefix}_validation.txt >&2
        echo "" >&2
        echo "See docs/troubleshooting-gold-standard.md; bin/fix_gold_standard.py can repair most issues." >&2
        echo "Entries missing at higher ranks, such as the superkingdom of viruses, are only added with its option --fill-higher-ranks." >&2
        exit \$status
    fi
    echo "[VALIDATE_GOLD_STANDARD] ${gold_standard} is a valid CAMI profile for sample(s): ${ids.join(', ')}" >&2
    """

    stub:
    def prefix = task.ext.prefix ?: gold_standard.baseName.replaceAll(/[^A-Za-z0-9._-]|^-/, '_')
    """
    echo "stub validation" > ${prefix}_validation.txt
    """
}
