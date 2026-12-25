#!/usr/bin/env python3
"""
Check the layout of raw profiler output before running the pipeline.

The checks follow the readers of taxpasta 0.7.0 (number of columns, column names, taxonomy IDs and
counts), without running taxpasta. A file that passes can still be rejected by taxpasta, e.g. for
values out of range. File extensions are not checked, except that .gz marks a gzipped file.

Usage:
    python3 validate_profiler_format.py <profiler> <file>

Examples:
    python3 validate_profiler_format.py kraken2 sample1.kreport
    python3 validate_profiler_format.py metaphlan sample1.profile
    python3 validate_profiler_format.py kaiju --show-spec
"""

from __future__ import annotations

import argparse
import gzip
import re
import sys
from itertools import islice
from pathlib import Path

MAX_ROWS = 10_000  # rows read; DIAMOND output has one row per read
MAX_ISSUES = 5     # rows reported

INTEGER = r"\d+"
INTEGER_OR_NA = r"\d+|NA|"
NUMBER = r"\d+(\.\d*)?([eE][+-]?\d+)?"

KREPORT = ["percent", "clade reads", "direct reads", "rank", "taxonomy ID", "name"]

# columns:  layouts accepted, one list of column names per layout
# header:   the first row holds these column names
# comments: lines at the start that taxpasta skips: "#" any number up to 10, or a fixed number of lines
# optional: number of columns at the end that a row may lack
# taxid, count: position of the column in every layout, and the pattern of its values
PROFILER_SPECS = {
    "bracken": {
        "source": "bracken -o (not the Kraken-style report of -w)",
        "columns": [["name", "taxonomy_id", "taxonomy_lvl", "kraken_assigned_reads", "added_reads", "new_est_reads",
                     "fraction_total_reads"]],
        "header": True,
        "taxid": (1, INTEGER),
        "count": (5, INTEGER),
    },
    "centrifuge": {
        "source": "centrifuge-kreport (not the output or the --report-file of centrifuge itself)",
        "columns": [KREPORT],
        "taxid": (-2, INTEGER),
        "count": (2, INTEGER),
    },
    "diamond": {
        "source": "diamond blastx --outfmt 102",
        "columns": [["query", "taxonomy ID", "e-value"]],
        "taxid": (1, INTEGER),
        "count": (2, NUMBER),
    },
    "ganon": {
        "source": "ganon report (.tre)",
        "columns": [["rank", "target", "lineage", "name", "unique", "shared", "children", "cumulative",
                     "cumulative percent"]],
        "taxid": (1, r"\d+(\.\d+)?|-"),
        "count": (4, INTEGER),
    },
    "kaiju": {
        "source": "kaiju2table (not the output per read of kaiju itself)",
        "columns": [["file", "percent", "reads", "taxon_id", "taxon_name"]],
        "header": True,
        "taxid": (3, INTEGER_OR_NA),
        "count": (2, INTEGER),
    },
    "kmcp": {
        "source": "kmcp profile",
        "columns": [["ref", "percentage", "coverage", "score", "chunksFrac", "chunksRelDepth", "chunksRelDepthStd",
                     "reads", "ureads", "hicureads", "refsize", "refname", "taxid", "rank", "taxname", "taxpath",
                     "taxpathsn"]],
        "header": True,
        "optional": 4,
        "taxid": (12, INTEGER),
        "count": (7, INTEGER),
    },
    "kraken2": {
        "source": "kraken2 --report",
        "columns": [KREPORT, KREPORT[:3] + ["minimizers", "distinct minimizers"] + KREPORT[3:]],
        "taxid": (-2, INTEGER),
        "count": (2, INTEGER),
    },
    "krakenuniq": {
        "source": "krakenuniq --report-file",
        "columns": [["%", "reads", "taxReads", "kmers", "dup", "cov", "taxID", "rank", "taxName"]],
        "header": True,
        "comments": 2,
        "taxid": (6, INTEGER),
        "count": (2, INTEGER),
    },
    "megan6": {
        "source": "MEGAN rma2info with taxonomic counts (-c2c Taxonomy)",
        "columns": [["taxonomy ID", "count"]],
        "taxid": (0, INTEGER),
        "count": (1, NUMBER),
    },
    "metaphlan": {
        "source": "metaphlan -o",
        "columns": [["clade_name", "NCBI_tax_id", "relative_abundance", "additional_species"]],
        "comments": "#",
        "taxid": (1, r"-?\d*(\|\d*)*"),
        "count": (2, NUMBER),
    },
    "motus": {
        "source": "motus profile -p -c -o",
        "columns": [["consensus_taxonomy", "NCBI_tax_id", "read count"]],
        "comments": 3,
        "taxid": (1, INTEGER_OR_NA),
        "count": (2, INTEGER),
    },
}


def profiler_name(name: str) -> str:
    """Name used by taxpasta, as taxpastaProfiler() in the pipeline."""
    name = name.lower()
    return "metaphlan" if name.startswith("metaphlan") else name


def check_comments(lines: list[tuple[int, str]], comments: str | int) -> tuple[list[tuple[int, str]], list[str]]:
    """Remove the lines at the start that taxpasta skips, or say why it would skip the wrong ones."""
    count = next((i for i, (_, line) in enumerate(lines) if not line.startswith("#")), len(lines))
    if comments == "#":
        issues = ["More than 10 comment lines at the start"] if count > 10 else []
    else:
        number = {2: "two", 3: "three"}[comments]
        issues = [] if count == comments else [
            f"Expected {number} lines starting with '#' at the start, found {count}; taxpasta skips the first {number} lines"]
    return lines[count:], issues


def validate_file_format(profiler: str, file_path: Path) -> tuple[bool, list[str]]:
    """
    Check whether a file has the layout that taxpasta expects for a profiler.

    Args:
        profiler: Profiler name (e.g., 'kraken2', 'metaphlan')
        file_path: Path to the profiler output file

    Returns:
        Tuple of (is_valid, list_of_issues)
    """
    if profiler not in PROFILER_SPECS:
        return False, [f"Unknown profiler '{profiler}'", f"Supported profilers: {', '.join(sorted(PROFILER_SPECS))}"]
    if not file_path.exists():
        return False, [f"File does not exist: {file_path}"]

    if profiler == "metaphlan" and file_path.suffix == ".gz":
        return False, ["taxpasta 0.7.0 cannot read gzipped MetaPhlAn profiles; decompress the file first"]

    spec = PROFILER_SPECS[profiler]
    try:
        with (gzip.open if file_path.suffix == ".gz" else open)(file_path, "rt") as handle:
            numbered = ((number, line.rstrip("\r\n")) for number, line in enumerate(handle, 1))
            lines = list(islice((entry for entry in numbered if entry[1].strip()), MAX_ROWS))
    except (OSError, EOFError, UnicodeDecodeError) as exc:
        return False, [f"Error reading file: {exc}"]
    if not lines:
        return False, ["File is empty"]

    issues = []
    if "comments" in spec:
        lines, issues = check_comments(lines, spec["comments"])
    if spec.get("header") and lines:
        names = lines.pop(0)[1].split("\t")
        if names != spec["columns"][0]:
            issues.append(f"Unexpected header with {len(names)} columns: {', '.join(names)}")
            issues.append(f"Expected columns: {', '.join(spec['columns'][0])}")
            return False, issues
    if not lines:
        return False, issues + ["File contains no data rows"]

    expected = " or ".join(str(len(columns)) for columns in spec["columns"])
    widths = {len(columns) - missing for columns in spec["columns"] for missing in range(spec.get("optional", 0) + 1)}
    problems = []
    for number, line in lines:
        # the percentages of Kraken-style reports are padded with blanks
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) not in widths:
            problems.append(f"Line {number}: {len(cells)} column{'s' if len(cells) != 1 else ''}, expected {expected}")
            continue
        for name, key in (("taxonomy ID", "taxid"), ("e-value" if profiler == "diamond" else "count", "count")):
            position, pattern = spec[key]
            if not re.fullmatch(pattern, cells[position]):
                problems.append(f"Line {number}: '{cells[position]}' is not a valid {name}")
    if problems:
        issues += problems[:MAX_ISSUES]
        if len(problems) > MAX_ISSUES:
            issues.append(f"... and {len(problems) - MAX_ISSUES} more")
        issues.append(f"Expected output of: {spec['source']}")
    return not issues, issues


def main():
    parser = argparse.ArgumentParser(
        description="Check the layout of raw profiler output for the taxbencher pipeline",
        epilog=f"Supported profilers: {', '.join(sorted(PROFILER_SPECS))}",
    )
    parser.add_argument("profiler", help="Profiler name (e.g., kraken2, metaphlan, centrifuge)")
    parser.add_argument("file", type=Path, nargs="?", help="Profiler output file (not needed with --show-spec)")
    parser.add_argument("--show-spec", action="store_true", help="Show the expected layout for the profiler")
    args = parser.parse_args()
    if not args.show_spec and args.file is None:
        parser.error("the following arguments are required: file")

    profiler = profiler_name(args.profiler)

    if args.show_spec:
        if profiler not in PROFILER_SPECS:
            print(f"ERROR: Unknown profiler '{profiler}'", file=sys.stderr)
            print(f"Supported profilers: {', '.join(sorted(PROFILER_SPECS))}", file=sys.stderr)
            sys.exit(1)
        spec = PROFILER_SPECS[profiler]
        print(f"Format specification for {profiler} (tab-separated):")
        print(f"  Written by: {spec['source']}")
        print(f"  Comment lines at the start: {spec.get('comments', 'none')}")
        print(f"  Header row: {'yes' if spec.get('header') else 'no'}")
        for columns in spec["columns"]:
            print(f"  Columns ({len(columns)}): {', '.join(columns)}")
        sys.exit(0)

    print(f"Validating {args.file} as {profiler} format...")
    is_valid, issues = validate_file_format(profiler, args.file)
    if is_valid:
        print(f"✓ File has the layout expected for {profiler}")
        sys.exit(0)

    print(f"\n✗ File does not have the layout expected for {profiler}\n", file=sys.stderr)
    for issue in issues:
        print(f"  • {issue}", file=sys.stderr)
    print(f"\nFor the expected layout, run: {sys.argv[0]} {profiler} --show-spec", file=sys.stderr)
    print("See docs/raw-inputs.md for the commands that write the accepted files", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
