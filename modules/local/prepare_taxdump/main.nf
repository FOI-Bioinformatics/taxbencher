process PREPARE_TAXDUMP {
    tag "${taxdump ? taxdump.name : 'NCBI download'}"
    label 'process_single'

    // Same biocontainer as TAXPASTA_STANDARDISE and TAXPASTA_TO_BIOBOXES (python + taxopy)
    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/taxpasta:0.7.0--pyhdfd78af_0':
        'quay.io/biocontainers/taxpasta:0.7.0--pyhdfd78af_0' }"

    input:
    path taxdump                            // taxdump.tar.gz / .tgz or a dated taxdmp_YYYY-MM-DD.zip; [] downloads the current one

    output:
    path "taxdump", emit: taxdump           // directory with nodes.dmp, names.dmp and merged.dmp
    tuple val("${task.process}"), val('python'), eval('python --version | sed "s/Python //"'), topic: versions, emit: versions_python
    // Record which taxonomy was used (archive name, md5 of the extracted nodes.dmp) alongside the software versions
    tuple val("${task.process}"), val("taxdump (${taxdump ? taxdump.name : 'NCBI download'}) nodes.dmp md5"), eval("md5sum taxdump/nodes.dmp | cut -d' ' -f1"), topic: versions, emit: versions_taxdump

    when:
    task.ext.when == null || task.ext.when

    script:
    def command = taxdump ? "extract ${taxdump}" : 'download'
    """
    # Prepare the taxonomy once so that the gold standard check and every TAXPASTA_TO_BIOBOXES
    # task read the same taxdump (a missing merged.dmp becomes an empty file). Network access is
    # only needed when no archive is given.
    taxbencher_taxonomy.py ${command} taxdump
    """

    stub:
    """
    mkdir taxdump
    touch taxdump/nodes.dmp taxdump/names.dmp taxdump/merged.dmp
    """
}
