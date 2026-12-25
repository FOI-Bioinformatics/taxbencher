// Shared by the tests that read OPAL's results.tsv (tool, rank, metric, sample, value)
class OpalResults {

    static List rows(List lines) {
        def header = lines[0].split('\t').toList()
        return lines.drop(1).collect { line -> [header, line.split('\t', -1).toList()].transpose().collectEntries() }
    }

    static Double value(List lines, String tool, String rank, String metric) {
        def found = rows(lines).findAll { row -> row.tool == tool && row.rank == rank && row.metric == metric }
        assert found.size() == 1 : "${found.size()} rows for ${tool}, ${rank}, ${metric}"
        return found[0].value as Double
    }
}
