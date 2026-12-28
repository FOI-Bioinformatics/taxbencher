process TAXPASTA_STANDARDISE {
    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/taxpasta:0.7.0--pyhdfd78af_0':
        'quay.io/biocontainers/taxpasta:0.7.0--pyhdfd78af_0' }"

    input:
    tuple val(meta), path(profiler_output)

    output:
    tuple val(meta), path("*.taxpasta.tsv"), emit: standardised
    tuple val("${task.process}"), val('taxpasta'), eval('taxpasta --version | sed "s/taxpasta, version //"'), topic: versions, emit: versions_taxpasta

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    // meta.profiler is the normalised taxpasta name; meta.classifier keeps the samplesheet spelling
    def profiler = meta.profiler ?: meta.classifier
    // SUPPORTED_PROFILERS below must list the same names as taxpastaProfilers() in
    // subworkflows/local/utils_nfcore_taxbencher_pipeline/main.nf, which checks the samplesheet
    """
    # Log processing information
    echo "[TAXPASTA_STANDARDISE] Processing ${meta.id} with classifier: ${meta.classifier}" >&2
    echo "[TAXPASTA_STANDARDISE] Input file: $profiler_output" >&2
    echo "[TAXPASTA_STANDARDISE] File extension: \$(echo $profiler_output | sed 's/.*\\.//')" >&2

    # Validate classifier is supported by taxpasta
    SUPPORTED_PROFILERS="bracken centrifuge diamond ganon kaiju kmcp kraken2 krakenuniq megan6 metaphlan motus"
    if ! echo "\$SUPPORTED_PROFILERS" | grep -qw "${profiler}"; then
        echo "ERROR: Classifier '${profiler}' is not supported by taxpasta." >&2
        echo "Supported profilers: \$SUPPORTED_PROFILERS" >&2
        exit 1
    fi

    # Run taxpasta standardisation and keep its exit status, so that retries work
    status=0
    taxpasta standardise \\
        --profiler ${profiler} \\
        --output ${prefix}.taxpasta.tsv \\
        $args \\
        $profiler_output 2>&1 | tee taxpasta.log || status=\$?
    if [ "\$status" -ne 0 ]; then
        # the log goes first: Nextflow reports only the last lines of the error output
        cat taxpasta.log >&2
        echo "" >&2
        echo "ERROR: taxpasta standardisation failed for ${meta.id}" >&2
        echo "Classifier: ${meta.classifier}" >&2
        echo "Input file: $profiler_output" >&2
        echo "" >&2
        echo "Common issues:" >&2
        echo "  1. The file is not the output that taxpasta reads for this classifier" >&2
        echo "     (see the table of accepted files in docs/raw-inputs.md)" >&2
        echo "  2. Gzipped MetaPhlAn profile (taxpasta reads only uncompressed ones)" >&2
        echo "  3. Malformed input file (missing columns, wrong delimiter)" >&2
        echo "" >&2
        echo "See taxpasta.log for detailed error messages" >&2
        exit \$status
    fi

    # Verify output was created
    if [ ! -s ${prefix}.taxpasta.tsv ]; then
        echo "ERROR: Output file ${prefix}.taxpasta.tsv was not created or is empty" >&2
        exit 1
    fi

    echo "[TAXPASTA_STANDARDISE] Successfully standardised ${meta.id}" >&2
    echo "[TAXPASTA_STANDARDISE] Output: ${prefix}.taxpasta.tsv (\$(wc -l < ${prefix}.taxpasta.tsv) lines)" >&2
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.taxpasta.tsv
    """
}
