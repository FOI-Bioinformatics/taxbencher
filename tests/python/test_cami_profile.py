"""Unit tests for bin/cami_profile.py and for CAMI-style gold standards in the scripts that use it."""

import subprocess
import sys

import pytest

from conftest import BIN, OUTDATED_ECOLI, rank_sums, read_profile

RANKS = ["superkingdom", "phylum", "class", "order", "family", "genus", "species", "strain"]
# No @TaxonomyID and a space before the values, as in the gold standards distributed with OPAL
HEADER = "@SampleID: {sid}\n@Version: 0.9.1\n@Ranks:" + "|".join(RANKS) + "\n"
COLUMNS = "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\t_CAMI_GENOMEID\n\n"
ECOLI_IDS = ["2", "1224", "1236", "91347", "543", "561", "562"]
ECOLI_NAMES = ["Bacteria", "Pseudomonadota", "Gammaproteobacteria", "Enterobacterales", "Enterobacteriaceae",
               "Escherichia", "Escherichia coli"]


def ecoli_row(rank, pct=100.0):
    n = RANKS.index(rank) + 1
    return f"{ECOLI_IDS[n - 1]}\t{rank}\t{'|'.join(ECOLI_IDS[:n])}\t{'|'.join(ECOLI_NAMES[:n])}\t{pct}\n"


def strain_row(taxid, pct, genome="genome1"):
    return (f"{taxid}\tstrain\t{'|'.join(ECOLI_IDS)}|{taxid}\t{'|'.join(ECOLI_NAMES)}|Escherichia coli strain\t"
            f"{pct}\t{genome}\n")


# Rows above strain rank lack the last, optional column
CAMI_LIKE = (HEADER.format(sid="0") + COLUMNS + "".join(ecoli_row(r) for r in RANKS[:-1])
             + strain_row("562.1", "60.123456789") + strain_row("562.2", "39.5", "genome2"))


@pytest.fixture(scope="session")
def cami():
    from conftest import load_script
    return load_script("cami_profile")


@pytest.fixture
def write(tmp_path):
    def _write(text, name="gold.profile"):
        path = tmp_path / name
        path.write_text(text)
        return path
    return _write


@pytest.fixture
def cami_like(write):
    return write(CAMI_LIKE)


def fix(fixer, source, taxdump, fill_higher=False, renormalise=False):
    out = source.parent / "fixed.profile"
    fixer.fix_gold_standard(source, out, None, fixer.DEFAULT_RANKS, taxdump, fill_higher=fill_higher,
                            renormalise=renormalise, taxonomy_db="NCBI", version="0.9.1")
    return read_profile(out)[1]


# --------------------------------------------------------------------------- reader
def test_reader_returns_blocks_with_canonical_header_keys(cami, write):
    text = "# comment\n" + CAMI_LIKE.replace("@SampleID", "@sampleid") + "\n" + CAMI_LIKE.replace(" 0\n", " b\n", 1)
    first, second = cami.read_blocks(write(text))
    assert (first.headers["SampleID"], second.headers["SampleID"]) == ("0", "b")
    assert first.columns[-1] == "_CAMI_GENOMEID"
    assert first.rows[0]["TAXID"] == "2" and first.rows[0]["_CAMI_GENOMEID"] == ""
    assert first.rows[-1]["_CAMI_GENOMEID"] == "genome2"
    assert not first.errors and not second.errors


def test_reader_accepts_windows_line_ends(cami, write, tmp_path):
    path = tmp_path / "crlf.profile"
    path.write_bytes(CAMI_LIKE.replace("\n", "\r\n").encode())
    assert cami.read_blocks(path) == cami.read_blocks(write(CAMI_LIKE))


def test_reader_uses_the_last_of_duplicate_columns_like_opal(cami, write):
    block, = cami.read_blocks(write("@SampleID:s\n@@TAXID\tRANK\tTAXPATH\tPERCENTAGE\tPERCENTAGE\n2\tsuperkingdom\t2\t1\t99\n"))
    assert block.rows[0]["PERCENTAGE"] == "99"


@pytest.mark.parametrize("old, new, message", [
    ("@SampleID:", "@SampleID :", "whitespace"),
    ("\tRANK\t", "\trank\t", "RANK"),
    ("@Version: 0.9.1", "@Version 0.9.1", "Invalid header format"),
    (COLUMNS, "", "before the @@"),
    (COLUMNS, COLUMNS + ecoli_row("superkingdom") + COLUMNS, "second @@"),
])
def test_layouts_that_opal_misreads_are_errors(validator, write, old, new, message):
    ok, errors, _, _ = validator.validate_bioboxes(write(CAMI_LIKE.replace(old, new, 1)))
    assert not ok and any(message in e for e in errors), errors


# --------------------------------------------------------------------------- validator
def test_cami_layout_is_valid(validator, cami_like):
    ok, errors, warnings, _ = validator.validate_bioboxes(cami_like, ["0"])
    assert ok, errors
    assert any("TaxonomyID" in w for w in warnings)


def test_validator_runs_without_third_party_packages(cami_like):
    result = subprocess.run([sys.executable, "-S", str(BIN / "validate_bioboxes.py"), "--strict", str(cami_like)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_short_row_missing_a_required_column_is_an_error(validator, write):
    text = CAMI_LIKE.replace("Bacteria\t100.0\n", "Bacteria\n", 1)
    ok, errors, _, _ = validator.validate_bioboxes(write(text))
    assert not ok and any("PERCENTAGE" in e and "Line 6" in e for e in errors), errors


def test_missing_name_column_after_percentage_is_an_error(validator, write):
    """OPAL 1.0.13 stops on such a row, although TAXPATHSN itself is optional."""
    ok, errors, _, _ = validator.validate_bioboxes(write(
        HEADER.format(sid="s") + "@@TAXID\tRANK\tTAXPATH\tPERCENTAGE\tTAXPATHSN\n2\tsuperkingdom\t2\t100\n"))
    assert not ok and any("TAXPATHSN" in e for e in errors)


def test_n_m_taxid_above_strain_rank_is_an_error(validator, write):
    ok, errors, _, _ = validator.validate_bioboxes(write(CAMI_LIKE.replace("562\tspecies", "562.1\tspecies")
                                                         .replace("561|562\tBacteria", "561|562.1\tBacteria", 1)))
    assert not ok and any("strain rank" in e for e in errors)


@pytest.mark.parametrize("taxid", ["562.x", "x.1", "562.1.2", ".1", "562."])
def test_other_non_integer_strain_ids_are_errors(validator, write, taxid):
    ok, errors, _, _ = validator.validate_bioboxes(write(CAMI_LIKE.replace("562.1", taxid)))
    assert not ok and any("not an integer" in e for e in errors)


def test_n_m_element_must_be_last_in_taxpath(validator, write):
    ok, errors, _, _ = validator.validate_bioboxes(write(CAMI_LIKE.replace("|561|562|562.1", "|561|562.3|562.1")))
    assert not ok and any("TAXPATH contains" in e for e in errors)


def test_short_name_path_is_a_warning(validator, write):
    """OPAL uses TAXPATHSN only for plot labels; CAMI II strain rows omit the strain name."""
    ok, errors, warnings, _ = validator.validate_bioboxes(write(CAMI_LIKE.replace("|Escherichia coli strain", "")))
    assert ok, errors
    assert sum("TAXPATHSN" in w for w in warnings) == 1  # one message per sample


@pytest.mark.parametrize("rows, message", [
    (ecoli_row("superkingdom", 0.0), "above zero"),            # OPAL: no profile could be evaluated
    (strain_row("562.1", 100), "only at strain rank"),         # OPAL: no metrics for its ranking
    (ecoli_row("superkingdom") + "1224\tphylum\t|1224\t|P\t100\n", "empty first element"),  # OPAL: IndexError
    (ecoli_row("superkingdom").replace("\tsuperkingdom\t", "\tsuperkingdom \t"), "whitespace"),  # OPAL: KeyError
])
def test_content_that_stops_opal_is_an_error(validator, write, rows, message):
    ok, errors, _, _ = validator.validate_bioboxes(write(HEADER.format(sid="s") + COLUMNS + rows))
    assert not ok and any(message in e for e in errors), errors


def test_outdated_ids_in_n_m_rows_are_only_a_warning(validator, merged_taxonomy, write):
    """The fixer leaves these rows unchanged, so an error could not be repaired."""
    text = CAMI_LIKE.replace("|562|562.1\t", f"|{OUTDATED_ECOLI}|562.1\t").replace("562.2", "999999999.2")
    ok, errors, warnings, _ = validator.validate_bioboxes(write(text), taxdump=merged_taxonomy)
    assert ok, errors
    message, = [w for w in warnings if "N.M" in w]
    assert "99999562 -> 562" in message and "999999999" in message


# --------------------------------------------------------------------------- fixer
def test_fixer_passes_n_m_rows_through(fixer, validator, taxonomy_dir, cami_like, capsys):
    rows = fix(fixer, cami_like, taxonomy_dir, fill_higher=True)
    strains = [r for r in rows if r["RANK"] == "strain"]
    expected = [line.split("\t")[:5] for line in CAMI_LIKE.splitlines() if "\tstrain\t" in line]
    assert [list(r.values()) for r in strains] == expected
    assert rank_sums(rows)["species"] == pytest.approx(100)  # listed species: not counted again
    assert "Warning" in capsys.readouterr().out
    ok, errors, _, _ = validator.validate_bioboxes(cami_like.parent / "fixed.profile", ["0"], taxonomy_dir)
    assert ok, errors


def test_fixer_counts_n_m_strains_once_in_higher_ranks(fixer, taxonomy_dir, write):
    source = write(HEADER.format(sid="s") + COLUMNS + strain_row("562.1", 30) + strain_row("562.2", 20)
                   + "264\tstrain\t2|264\tB|F\t40\n" + ecoli_row("genus", 60.0))
    sums = rank_sums(fix(fixer, source, taxonomy_dir, fill_higher=True))
    assert sums["strain"] == pytest.approx(90)
    assert sums["species"] == pytest.approx(90)
    # Escherichia (60) is listed: its value stands and covers the ranks above it; Francisella adds 40
    assert sums["genus"] == pytest.approx(100) and sums["superkingdom"] == pytest.approx(100)


def test_fixer_builds_a_taxpath_for_n_m_rows_without_one(fixer, taxonomy_dir, write):
    source = write("@SampleID:s\n@@TAXID\tRANK\tPERCENTAGE\n562.1\tstrain\t100\n")
    rows = fix(fixer, source, taxonomy_dir, fill_higher=True)
    assert rows[-1]["TAXPATH"] == "|".join(ECOLI_IDS) + "|562.1"
    assert rank_sums(rows)["superkingdom"] == pytest.approx(100)


def test_fixer_does_not_rescale_a_rank_with_n_m_rows(fixer, taxonomy_dir, write, capsys):
    source = write(HEADER.format(sid="s") + COLUMNS + ecoli_row("species", 50.0) + strain_row("562.1", 30)
                   + "264\tstrain\t2|264\tB|F\t10\n")
    sums = rank_sums(fix(fixer, source, taxonomy_dir, renormalise=True))
    assert sums == {"species": pytest.approx(100), "strain": pytest.approx(40)}
    assert "not renormalised" in capsys.readouterr().out


def test_fixer_drops_n_m_ids_above_strain_rank(fixer, taxonomy_dir, write):
    source = write("@SampleID:s\n@@TAXID\tRANK\tPERCENTAGE\n562.1\tspecies\t50\n562\tspecies\t50\n")
    assert rank_sums(fix(fixer, source, taxonomy_dir)) == {"species": pytest.approx(50)}


def test_fixer_reads_tables_without_column_line(fixer, write):
    source = write("562\tspecies\t60\n1280\tspecies\t2|1280\tBacteria|S. aureus\t40\n")
    (_, rows), = fixer.parse_input(source)
    assert rows == [(562, "species", 60.0), (1280, "species", 40.0)]


# --------------------------------------------------------------------------- comparison
def test_comparison_keeps_short_rows(comparer, cami_like):
    table = comparer.read_bioboxes(cami_like, "0")
    assert table["RANK"].tolist() == RANKS + ["strain"]
    assert table.loc[table["RANK"] == "superkingdom", "PERCENTAGE"].item() == 100


def test_ranks_absent_from_the_gold_standard_are_skipped(comparer, write, tmp_path, capsys):
    text = HEADER.format(sid="s") + COLUMNS
    # a zero abundance does not make a rank evaluable, as in OPAL
    gold = comparer.read_bioboxes(write(text + ecoli_row("phylum", 0) + ecoli_row("species"), "gold"), "s")
    prediction = comparer.read_bioboxes(write(text + "".join(ecoli_row(r) for r in RANKS[:-1]), "pred"))
    diff = comparer.perform_differential_abundance(gold, {"k2": prediction}, tmp_path / "diff.tsv")
    assert list(zip(diff["rank"], diff["taxid"], diff["status"])) == [("species", "562", "TP")]
    log = capsys.readouterr().err
    assert "superkingdom, phylum, class, order, family, genus" in log and "k2" in log


def test_species_only_gold_standard_keeps_fp_and_fn(comparer, write, tmp_path):
    text = HEADER.format(sid="s") + COLUMNS
    gold = comparer.read_bioboxes(write(text + ecoli_row("species", 60.0) + "1280\tspecies\t2|1280\tB|S\t40\n", "gold"), "s")
    prediction = comparer.read_bioboxes(write(text + ecoli_row("genus") + ecoli_row("species", 70.0)
                                              + "263\tspecies\t2|263\tB|F\t30\n", "pred"))
    diff = comparer.perform_differential_abundance(gold, {"k2": prediction}, tmp_path / "diff.tsv")
    assert dict(zip(diff["taxid"], diff["status"])) == {"562": "TP", "1280": "FN", "263": "FP"}


def test_ranks_are_judged_per_sample_block(comparer, write):
    path = write(HEADER.format(sid="a") + COLUMNS + ecoli_row("species") + HEADER.format(sid="b") + COLUMNS
                 + ecoli_row("genus"))
    assert set(comparer.read_bioboxes(path, "a")["RANK"]) == {"species"}
    assert set(comparer.read_bioboxes(path, "b")["RANK"]) == {"genus"}


def test_report_states_that_opal_settings_do_not_apply(comparer, tmp_path):
    out = tmp_path / "report.html"
    comparer.create_comparison_report("s", ["k2"], None, None, tmp_path / "p", tmp_path / "d", out)
    text = " ".join(out.read_text().split())
    assert "unfiltered, unnormalised" in text and "--opal_filter" in text


def test_samples_of_another_name_are_not_pooled(write, tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("plotly")
    block = HEADER + COLUMNS + ecoli_row("species")
    gold = write(block.format(sid="a") + block.format(sid="b"))
    subprocess.run([sys.executable, str(BIN / "comparative_analysis.py"), "--opal-dir", str(tmp_path), "--gold-standard",
                    str(gold), "--sample-id", "c", "--labels", "k2", "--bioboxes", str(gold), "--output-prefix", "out"],
                   cwd=tmp_path, check=True, capture_output=True)
    assert "# gold standard or profiles could not be parsed" in (tmp_path / "out_diff_taxa.tsv").read_text()
