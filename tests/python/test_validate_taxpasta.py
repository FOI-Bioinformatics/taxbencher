"""Unit tests for bin/validate_taxpasta.py."""

import subprocess
import sys

import pytest

from conftest import BIN, load_script

WIDE_COLUMN = "sA_run1_db1.kraken2.kraken2.report"


@pytest.fixture(scope="module")
def checker():
    return load_script("validate_taxpasta")


@pytest.fixture
def table(tmp_path):
    def write(text):
        path = tmp_path / "profile.tsv"
        path.write_text(text)
        return path
    return write


def test_repository_profiles_are_valid(checker, test_data):
    for path in (test_data / "taxpasta").glob("*.tsv"):
        if not path.name.startswith("multisample"):
            ok, errors, _ = checker.validate_taxpasta(path)
            assert ok, (path.name, errors)


@pytest.mark.parametrize("name", ["multisample_kraken2.tsv", "multisample_kraken2.tsv.gz"])
def test_count_column_selects_one_sample(checker, test_data, name):
    path = test_data / "taxpasta" / name
    ok, errors, stats = checker.validate_taxpasta(path, WIDE_COLUMN)
    assert ok, errors
    single = checker.validate_taxpasta(test_data / "taxpasta" / "realistic_kraken2.tsv")[2]
    assert stats["total_reads"] == single["total_reads"]

    ok, errors, _ = checker.validate_taxpasta(path)
    assert not ok and WIDE_COLUMN in " ".join(errors)


@pytest.mark.parametrize("rows, reason", [
    ("562\t5\n562\t6\n", "duplicate"),
    ("562\tmany\n1280\t5\n", "not numeric"),
    ("coli\t5\n", "invalid taxonomy_id"),
    ("562\t-5\n1280\t5\n", "negative count"),
    ("562\t0\n1280\t\n", "No row has a positive count"),
    ("562\t5\t6\n", "Line 2"),
])
def test_errors_are_reported(checker, table, rows, reason):
    ok, errors, _ = checker.validate_taxpasta(table("taxonomy_id\tcount\n" + rows))
    assert not ok
    assert reason in " ".join(errors)


def test_empty_cells_are_ignored(checker, table):
    # an empty cell stands for a taxon found only in other samples
    ok, errors, stats = checker.validate_taxpasta(table("taxonomy_id\ts1\ts2\n562\t5\t\n1280\t\t7\n"), "s1")
    assert ok, errors
    assert stats["valid_rows"] == 1


def test_command_line(test_data, table):
    def run(*args):
        return subprocess.run([sys.executable, str(BIN / "validate_taxpasta.py"), *map(str, args)],
                              capture_output=True, text=True)
    wide = test_data / "taxpasta" / "multisample_kraken2.tsv"
    assert run("--strict", "--count-column", WIDE_COLUMN, wide).returncode == 0
    assert run("--strict", wide).returncode == 1
    assert run(wide).returncode == 0  # problems are only listed without --strict
