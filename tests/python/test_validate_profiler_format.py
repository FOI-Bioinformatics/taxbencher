"""Unit tests for bin/validate_profiler_format.py (raw profiler output checks)."""

import gzip
import subprocess
import sys

import pytest

from conftest import BIN, load_script

SCRIPT = BIN / "validate_profiler_format.py"


@pytest.fixture(scope="module")
def checker():
    return load_script("validate_profiler_format")


MODULE_FIXTURES = BIN.parent / "modules" / "local" / "taxpasta_standardise" / "testdata"
RAW_OUTPUTS = BIN.parent / "assets" / "test_data" / "profiler_outputs"
ACCEPTED = [
    *((path.stem.split("_")[1], path) for path in sorted(RAW_OUTPUTS.iterdir()) if path.name != "sample1_centrifuge.out"),
    *((name.split(".")[0].split("_")[1], MODULE_FIXTURES / name) for name in (
        "test_bracken.bracken", "test_centrifuge.report", "test_diamond.txt", "test_ganon.tre", "test_kaiju.out",
        "test_kmcp.profile", "test_kraken2.kreport", "test_krakenuniq.report", "test_megan6.txt",
        "test_metaphlan_fixed.profile", "test_motus.out")),
]


@pytest.mark.parametrize("profiler, path", ACCEPTED, ids=lambda value: getattr(value, "name", value))
def test_repository_raw_outputs_are_valid(checker, profiler, path):
    ok, issues = checker.validate_file_format(profiler, path)
    assert ok, issues


@pytest.mark.parametrize("profiler, path", ACCEPTED, ids=lambda value: getattr(value, "name", value))
def test_outputs_of_other_profilers_are_rejected(checker, profiler, path):
    accepting = {other for other in checker.PROFILER_SPECS if checker.validate_file_format(other, path)[0]}
    # kraken2 and centrifuge-kreport reports have the same layout
    kraken_style = {"kraken2", "centrifuge"}
    assert accepting == (kraken_style if profiler in kraken_style else {profiler})


@pytest.mark.parametrize("profiler, path, reason", [
    # output per read instead of the report of centrifuge-kreport
    ("centrifuge", RAW_OUTPUTS / "sample1_centrifuge.out", "8 columns"),
    ("centrifuge", MODULE_FIXTURES / "test_centrifuge.out", "8 columns"),
    ("metaphlan", MODULE_FIXTURES / "test_metaphlan.profile", "3 columns"),
    ("kraken2", MODULE_FIXTURES / "test_malformed.kreport", "1 column"),
    ("kraken2", MODULE_FIXTURES / "test_empty.kreport", "File is empty"),
], ids=lambda value: getattr(value, "name", value))
def test_outputs_that_taxpasta_rejects_are_invalid(checker, profiler, path, reason):
    ok, issues = checker.validate_file_format(profiler, path)
    assert not ok
    assert reason in " ".join(issues)


@pytest.mark.parametrize("profiler, text, reason", [
    # raw Kaiju output per read instead of the table of kaiju2table
    ("kaiju", "C\tread1\t562\nU\tread2\t0\n", "3 columns"),
    ("bracken", "50.00\t5\t5\tS\t562\tEscherichia coli\n", "6 columns"),
    ("bracken", "a\tb\tc\td\te\tf\tg\nE. coli\t562\tS\t5\t0\t5\t1.0\n", "header"),
    ("diamond", "read1\tWP_000000001.1\t1e-10\n", "taxonomy ID"),
    ("megan6", "Escherichia coli\t50.0\n", "taxonomy ID"),
    ("kraken2", "50.00\t5\tmany\tS\t562\tEscherichia coli\n", "count"),
    # taxpasta skips the first three lines of mOTUs output, whatever they contain
    ("motus", "#consensus_taxonomy\tNCBI_tax_id\ts1\nEscherichia coli\t562\t5\nEscherichia sp.\tNA\t0\n", "three"),
])
def test_wrong_layout_is_rejected(checker, tmp_path, profiler, text, reason):
    path = tmp_path / "profile.txt"
    path.write_text(text)
    ok, issues = checker.validate_file_format(profiler, path)
    assert not ok
    assert reason in " ".join(issues)


def test_missing_taxonomy_ids_are_accepted_where_taxpasta_does(checker, tmp_path):
    kaiju = tmp_path / "kaiju.tsv"
    kaiju.write_text("file\tpercent\treads\ttaxon_id\ttaxon_name\nk.out\t60.0\t6\t562\tEscherichia coli\n"
                     "k.out\t40.0\t4\tNA\tunclassified\n")
    assert checker.validate_file_format("kaiju", kaiju) == (True, [])
    # MetaPhlAn 4: clades without a taxonomy ID, and the row of unclassified reads
    metaphlan = tmp_path / "metaphlan.txt"
    metaphlan.write_text("#clade_name\tNCBI_tax_id\trelative_abundance\tadditional_species\n"
                         "UNCLASSIFIED\t-1\t10.0\t\nk__Bacteria\t2\t90.0\t\nk__Bacteria|p__GGB1\t2|\t90.0\t\n")
    assert checker.validate_file_format("metaphlan", metaphlan) == (True, [])


def test_kraken2_report_with_minimizer_columns_is_valid(checker, tmp_path):
    # kraken2 --report-minimizer-data adds two columns (8 in total)
    report = tmp_path / "sample.report"
    report.write_text(" 100.00\t10\t10\t1000\t900\tS\t562\tEscherichia coli\n")
    ok, issues = checker.validate_file_format("kraken2", report)
    assert ok, issues


def test_unknown_profiler_is_rejected(checker, test_data):
    ok, issues = checker.validate_file_format("blast", test_data / "profiler_outputs" / "sample1_kraken2.kreport")
    assert not ok
    assert "Unknown profiler 'blast'" in issues[0]


def test_missing_and_empty_files_are_rejected(checker, tmp_path):
    ok, issues = checker.validate_file_format("kraken2", tmp_path / "missing.kreport")
    assert not ok and "does not exist" in issues[0]
    empty = tmp_path / "empty.kreport"
    empty.write_text("\n")
    ok, issues = checker.validate_file_format("kraken2", empty)
    assert not ok and issues == ["File is empty"]


def test_header_only_metaphlan_profile_is_rejected(checker, tmp_path):
    profile = tmp_path / "only_header.profile"
    profile.write_text("#mpa_vJan21\n#clade_name\tNCBI_tax_id\trelative_abundance\n")
    ok, issues = checker.validate_file_format("metaphlan", profile)
    assert not ok
    assert "no data rows" in issues[0]


def test_gzipped_output_is_read(checker, tmp_path):
    path = tmp_path / "megan.txt.gz"  # as written by nf-core/taxprofiler for MALT
    path.write_bytes(gzip.compress(b"562\t50.0\n"))
    assert checker.validate_file_format("megan6", path) == (True, [])


def test_gzipped_metaphlan_profile_is_rejected(checker, test_data, tmp_path):
    # taxpasta 0.7.0 opens MetaPhlAn profiles as plain text
    path = tmp_path / "sample.profile.gz"
    path.write_bytes(gzip.compress((test_data / "profiler_outputs" / "sample1_metaphlan.profile").read_bytes()))
    ok, issues = checker.validate_file_format("metaphlan", path)
    assert not ok
    assert "gzipped" in issues[0]


def test_extension_is_not_checked_and_line_numbers_are_given(checker, tmp_path):
    report = tmp_path / "sample.csv"
    report.write_text("50.0\t5\t5\tS\t562\tEscherichia coli\n")
    assert checker.validate_file_format("centrifuge", report) == (True, [])
    report.write_text("50.0\t5\t5\tS\t562\tEscherichia coli\n50.0\t5\t562\n")
    ok, issues = checker.validate_file_format("centrifuge", report)
    assert not ok
    assert issues[0].startswith("Line 2: 3 columns")


def run_cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def test_cli_exit_codes(test_data, tmp_path):
    assert run_cli("kraken2", str(test_data / "profiler_outputs" / "sample1_kraken2.kreport")).returncode == 0
    bad = tmp_path / "bad.kreport"
    bad.write_text("only\ttwo\n")
    assert run_cli("kraken2", str(bad)).returncode == 1
    # the file argument is only optional together with --show-spec
    assert run_cli("kraken2").returncode == 2
    spec = run_cli("metaphlan", "--show-spec")
    assert spec.returncode == 0
    assert "Format specification for metaphlan" in spec.stdout
    assert "metaphlan" in spec.stdout
    assert run_cli("blast", "--show-spec").returncode == 1
    # names as in the samplesheet
    assert run_cli("MetaPhlAn4", str(test_data / "profiler_outputs" / "sample1_metaphlan.profile")).returncode == 0
