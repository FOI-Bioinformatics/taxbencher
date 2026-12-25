// Shared by the pipeline tests that read benchmark_summary.tsv
class BenchmarkSummary {

    // Rows (as maps) for Completeness at species rank
    static List speciesCompleteness(List lines) {
        def header = lines[0].split('\t').toList()
        return lines.drop(1)
            .collect { line -> [header, line.split('\t', -1).toList()].transpose().collectEntries() }
            .findAll { row -> row.rank == 'species' && row.metric == 'Completeness' }
    }
}
