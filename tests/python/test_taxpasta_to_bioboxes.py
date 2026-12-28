"""Unit tests for bin/taxpasta_to_bioboxes.py (CAMI profile conversion)."""

import argparse
import gzip
import re
import shutil

import pytest

from conftest import OUTDATED_ECOLI, rank_sums, read_profile


def convert(converter, tmp_path, src, **kwargs):
    out = tmp_path / "out.bioboxes"
    defaults = dict(sample_id="s1", ranks=converter.parse_ranks(converter.DEFAULT_RANKS))
    defaults.update(kwargs)
    n = converter.convert_taxpasta_to_bioboxes(input_file=src, output_file=out, **defaults)
    return n, out


def test_direct_counts_accumulate_and_sum_per_rank(converter, test_data, taxonomy_dir, tmp_path):
    n, out = convert(converter, tmp_path, test_data / "taxpasta" / "sample1_kraken2.tsv", taxdump=taxonomy_dir)
    headers, rows = read_profile(out)
    assert n == len(rows) > 0
    assert headers["SampleID"] == "s1"
    sums = rank_sums(rows)
    # all classified reads of this profile are placed at superkingdom
    assert sums["superkingdom"] == pytest.approx(100.0, abs=1e-3)
    # no rank may exceed 100 %
    assert all(v <= 100.0 + 1e-6 for v in sums.values())
    # genus Francisella includes its species and strains
    francisella = [r for r in rows if r["TAXID"] == "262"][0]
    tularensis = [r for r in rows if r["TAXID"] == "263"][0]
    assert float(francisella["PERCENTAGE"]) >= float(tularensis["PERCENTAGE"])
    # TAXPATH is one element per rank of @Ranks
    assert tularensis["TAXPATH"] == "2|1224|1236|72273|34064|262|263"
    assert tularensis["TAXPATHSN"].split("|")[-1] == "Francisella tularensis"


def test_clade_mode_does_not_double_count(converter, test_data, taxonomy_dir, tmp_path):
    src = test_data / "taxpasta" / "sample1_metaphlan.tsv"
    n, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")
    _, rows = read_profile(out)
    sums = rank_sums(rows)
    # the top level carries everything; deeper ranks may be incomplete but never exceed it
    assert sums["superkingdom"] == pytest.approx(100.0, abs=1e-3)
    assert all(v <= 100.0 + 1e-6 for v in sums.values())
    # values are used as they are: genus Francisella (262) relative to Bacteria (2) in the input
    counts = {int(row.split("\t")[0]): float(row.split("\t")[1]) for row in src.read_text().splitlines()[1:]}
    francisella = [r for r in rows if r["TAXID"] == "262"][0]
    assert float(francisella["PERCENTAGE"]) == pytest.approx(counts[262] / counts[2] * 100, abs=1e-3)


def test_clade_mode_on_direct_counts_is_rejected(converter, test_data, taxonomy_dir, tmp_path):
    with pytest.raises(RuntimeError, match="exceed 100"):
        convert(converter, tmp_path, test_data / "taxpasta" / "sample1_kraken2.tsv",
                taxdump=taxonomy_dir, abundance_mode="clade")


def test_lineage_columns_without_taxonomy(converter, tmp_path, test_data):
    src = test_data.parent.parent / "modules" / "local" / "taxpasta_to_bioboxes" / "testdata" / "test_kraken2_lineage.tsv"
    n, out = convert(converter, tmp_path, src, use_taxonomy=False)
    _, rows = read_profile(out)
    sums = rank_sums(rows)
    assert sums["superkingdom"] == pytest.approx(100.0, abs=1e-6)
    assert sums["genus"] == pytest.approx(100.0, abs=1e-6)
    escherichia = [r for r in rows if r["TAXID"] == "561"][0]
    assert escherichia["TAXPATH"] == "2|1224|1236|91347|543|561"


def test_no_lineage_and_no_taxonomy_fails(converter, test_data, tmp_path):
    with pytest.raises(RuntimeError, match="lineage columns"):
        convert(converter, tmp_path, test_data / "taxpasta" / "sample1_kraken2.tsv", use_taxonomy=False)


def test_unknown_taxids_only_fails_instead_of_empty_profile(converter, taxonomy_dir, tmp_path):
    src = tmp_path / "unknown.tsv"
    src.write_text("taxonomy_id\tcount\n999999\t10\n888888\t5\n")
    with pytest.raises(RuntimeError, match=r"100\.0 %.*999999, 888888"):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    with pytest.raises(RuntimeError, match="empty profile"):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir, max_unresolved_pct=100)
    # allow_empty writes a header-only file
    n, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir, allow_empty=True)
    assert n == 0
    assert all(line.startswith("@") for line in out.read_text().splitlines())


def test_include_unclassified_lowers_percentages(converter, taxonomy_dir, tmp_path):
    src = tmp_path / "unc.tsv"
    src.write_text("taxonomy_id\tcount\n0\t100\n562\t100\n")
    _, out_excl = convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    _, rows_excl = read_profile(out_excl)
    assert rank_sums(rows_excl)["species"] == pytest.approx(100.0)
    out2 = tmp_path / "incl.bioboxes"
    converter.convert_taxpasta_to_bioboxes(input_file=src, output_file=out2, sample_id="s",
                                           ranks=converter.parse_ranks(converter.DEFAULT_RANKS),
                                           taxdump=taxonomy_dir, include_unclassified=True)
    _, rows_incl = read_profile(out2)
    assert rank_sums(rows_incl)["species"] == pytest.approx(50.0)


def test_kingdom_is_not_mapped_to_superkingdom(converter, taxonomy_dir, tmp_path):
    # 3379134 (Pseudomonadati) has rank 'kingdom' in the reduced taxonomy
    src = tmp_path / "k.tsv"
    src.write_text("taxonomy_id\tcount\n3379134\t10\n562\t90\n")
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    _, rows = read_profile(out)
    sk = [r for r in rows if r["RANK"] == "superkingdom"]
    assert [r["TAXID"] for r in sk] == ["2"]
    assert float(sk[0]["PERCENTAGE"]) == pytest.approx(100.0)


def test_strain_from_no_rank_below_species(converter, taxonomy_dir, tmp_path):
    # 272631 is a strain of Burkholderia pseudomallei (28450)
    src = tmp_path / "strain.tsv"
    src.write_text("taxonomy_id\tcount\n272631\t10\n")
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    _, rows = read_profile(out)
    by_rank = {r["RANK"]: r for r in rows}
    assert by_rank["species"]["TAXID"] == "28450"
    assert by_rank["strain"]["TAXID"] == "272631"
    assert by_rank["strain"]["TAXPATH"].endswith("|28450|272631")


def test_missing_columns_exit(converter, tmp_path):
    src = tmp_path / "bad.tsv"
    src.write_text("foo\tbar\n1\t2\n")
    with pytest.raises(SystemExit):
        converter.read_profile(src)


def test_parse_ranks_accepts_pipe_and_comma():
    import conftest  # noqa: F401
    from conftest import load_script
    conv = load_script("taxpasta_to_bioboxes")
    assert conv.parse_ranks("superkingdom|phylum") == ["superkingdom", "phylum"]
    assert conv.parse_ranks("domain,species") == ["superkingdom", "species"]
    with pytest.raises(argparse.ArgumentTypeError):
        conv.parse_ranks("species|species")


FRANCISELLA = ["2", "1224", "1236", "72273", "34064", "262", "263"]


def write_counts(path, rows, extra_header=""):
    path.write_text("taxonomy_id\tcount" + extra_header + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return path


def test_clade_mode_nested_strains_are_counted_once(converter, test_data, taxonomy_dir, validator, tmp_path):
    # 119857 (subsp. holarctica) and its strains 1432652/393011: one strain-rank entry, own TAXPATH
    src = write_counts(tmp_path / "in.tsv", [(t, 100) for t in FRANCISELLA] + [(119857, 100), (393011, 60)])
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")
    _, rows = read_profile(out)
    strains = [r for r in rows if r["RANK"] == "strain"]
    assert [(r["TAXID"], float(r["PERCENTAGE"])) for r in strains] == [("119857", pytest.approx(100.0))]
    assert strains[0]["TAXPATH"].split("|")[-1] == "119857"
    # without the parent, the listed strains are summed onto it
    src = write_counts(tmp_path / "in2.tsv", [(t, 100) for t in FRANCISELLA] + [(393011, 60), (1432652, 30)])
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")
    _, rows = read_profile(out)
    assert rank_sums(rows)["strain"] == pytest.approx(90.0)
    # the bundled realistic MetaPhlAn fixture converts to a valid profile
    _, out = convert(converter, tmp_path, test_data / "taxpasta" / "realistic_metaphlan.tsv",
                     taxdump=taxonomy_dir, abundance_mode="clade")
    ok, errors, _, _ = validator.validate_bioboxes(out)
    assert ok, errors


def test_tiny_abundances_are_not_rounded_to_zero(converter, taxonomy_dir, tmp_path):
    src = write_counts(tmp_path / "in.tsv", [(562, 300_000_000), (263, 1)])
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    _, rows = read_profile(out)
    tiny = [r for r in rows if r["TAXID"] == "263"][0]
    assert 0 < float(tiny["PERCENTAGE"]) < 1e-6


def test_clade_mode_include_unclassified_caps_merged_taxid0(converter, taxonomy_dir, tmp_path):
    # MetaPhlAn 4 via taxpasta: taxid 0 holds UNCLASSIFIED (10 %) plus an unmappable t__SGB row (90 %)
    lineage = ["2", "1224", "1236", "91347", "543", "561", "562"]
    src = write_counts(tmp_path / "in.tsv", [(0, 100_000_000)] + [(t, 90_000_000) for t in lineage])
    _, out = convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade", include_unclassified=True)
    _, rows = read_profile(out)
    assert rank_sums(rows)["superkingdom"] == pytest.approx(90.0)


def test_multi_sample_long_table_is_rejected(converter, taxonomy_dir, tmp_path):
    src = write_counts(tmp_path / "in.tsv", [(562, 10, "a"), (263, 5, "b")], extra_header="\tsample")
    with pytest.raises(SystemExit):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir)


# --------------------------------------------------------------------------- lineage columns and a taxdump
RANK_LINEAGE = "superkingdom;phylum;class;order;family;genus;species"


def lineage_profile(path, *entries, ranks=RANK_LINEAGE):
    """Profile with lineage columns; entries are (taxid, count, id_lineage)."""
    path.write_text("taxonomy_id\tcount\tid_lineage\trank_lineage\n" +
                    "".join(f"{taxid}\t{count}\t{ids}\t{ranks}\n" for taxid, count, ids in entries))
    return path


def species_rows(path):
    return {r["TAXID"]: r["TAXPATH"] for r in read_profile(path)[1] if r["RANK"] == "species"}


OUTDATED_LINEAGE = f"2;1224;1236;91347;543;561;{OUTDATED_ECOLI}"
ABSENT = 88888888


def test_taxdump_takes_precedence_over_lineage_columns(converter, merged_taxonomy, tmp_path):
    src = lineage_profile(tmp_path / "in.tsv", (OUTDATED_ECOLI, 10, OUTDATED_LINEAGE))
    _, out = convert(converter, tmp_path, src, taxdump=merged_taxonomy)
    assert species_rows(out) == {"562": "2|1224|1236|91347|543|561|562"}


def test_id_absent_from_taxdump_keeps_its_column_lineage(converter, merged_taxonomy, tmp_path, caplog):
    # its genus is an outdated ID in this example, which is translated
    src = lineage_profile(tmp_path / "in.tsv", (562, 10, "2;1224;1236;91347;543;561;562"),
                          (ABSENT, 10, f"2;1224;1236;91347;543;{OUTDATED_ECOLI};{ABSENT}"))
    with caplog.at_level("WARNING"):
        _, out = convert(converter, tmp_path, src, taxdump=merged_taxonomy)
    assert species_rows(out) == {"562": "2|1224|1236|91347|543|561|562",
                                 str(ABSENT): f"2|1224|1236|91347|543|562|{ABSENT}"}
    messages = [r.getMessage() for r in caplog.records if str(ABSENT) in r.getMessage()]
    assert len(messages) == 1 and messages[0].startswith("1 taxonomy IDs not found in the taxdump") and "lineage columns" in messages[0]


@pytest.mark.parametrize("options", [{}, {"use_taxonomy": False}])
def test_lineage_columns_are_used_as_they_are_without_a_taxdump(converter, merged_taxonomy, tmp_path, options):
    if options:
        options = {**options, "taxdump": merged_taxonomy}  # --no-taxonomy disables the lookups
    src = lineage_profile(tmp_path / "in.tsv", (OUTDATED_ECOLI, 10, OUTDATED_LINEAGE))
    _, out = convert(converter, tmp_path, src, **options)
    assert species_rows(out) == {str(OUTDATED_ECOLI): OUTDATED_LINEAGE.replace(";", "|")}


def test_gtdb_profiles_ignore_an_ncbi_taxdump(converter, merged_taxonomy, tmp_path):
    src = lineage_profile(tmp_path / "in.tsv", (OUTDATED_ECOLI, 10, OUTDATED_LINEAGE))
    _, out = convert(converter, tmp_path, src, taxdump=merged_taxonomy, taxonomy_db="GTDB")
    assert species_rows(out) == {str(OUTDATED_ECOLI): OUTDATED_LINEAGE.replace(";", "|")}


def test_converted_profile_matches_the_repaired_gold_standard(converter, fixer, validator, merged_taxonomy, tmp_path):
    src = lineage_profile(tmp_path / "in.tsv", (OUTDATED_ECOLI, 10, OUTDATED_LINEAGE))
    gold = tmp_path / "gold.tsv"
    gold.write_text(f"@SampleID:s\n@@TAXID\tRANK\tPERCENTAGE\n{OUTDATED_ECOLI}\tspecies\t100\n")
    fixed = tmp_path / "gold_fixed.bioboxes"
    fixer.fix_gold_standard(gold, fixed, None, fixer.DEFAULT_RANKS, merged_taxonomy, True, False, "NCBI", "0.9.1")
    ok, errors, _, _ = validator.validate_bioboxes(fixed, taxdump=merged_taxonomy)
    assert ok, errors
    _, out = convert(converter, tmp_path, src, taxdump=merged_taxonomy)
    keys = [{(r["TAXID"], r["RANK"], r["TAXPATH"]) for r in read_profile(path)[1]} for path in (out, fixed)]
    assert keys[0] == keys[1]


def test_clade_mode_sums_strain_ids_that_translate_to_the_same_taxon(converter, taxonomy_dir, tmp_path):
    directory = tmp_path / "taxdump"
    shutil.copytree(taxonomy_dir, directory)
    (directory / "merged.dmp").write_text("99999264\t|\t264\t|\n")
    src = write_counts(tmp_path / "in.tsv", [(2, 100), (263, 100), (264, 60), (99999264, 40)])
    _, out = convert(converter, tmp_path, src, taxdump=directory, abundance_mode="clade")
    assert rank_sums(read_profile(out)[1])["strain"] == pytest.approx(100.0)


# --------------------------------------------------------------------------- conversion quality
M = 1_000_000  # taxpasta stores MetaPhlAn values as percent x 1e6
UNKNOWN = 999999
UNKNOWN_CHILD = 888888
ECOLI_LINEAGE = ["2", "1224", "1236", "91347", "543", "561", "562"]


def convert_qc(converter, tmp_path, rows, **kwargs):
    """Convert (taxid, count) rows; return the per-rank sums and the QC row with numbers as floats."""
    src = write_counts(tmp_path / "in.tsv", rows)
    return convert_file_qc(converter, tmp_path, src, **kwargs)


def convert_file_qc(converter, tmp_path, src, **kwargs):
    qc = tmp_path / "qc.tsv"
    _, out = convert(converter, tmp_path, src, qc_file=qc, label="profile_1", **kwargs)
    header, *lines = qc.read_text().splitlines()
    assert header == "label\tclassified\tunclassified_pct\tunresolved_pct\tabove_rank_pct"
    assert len(lines) == 1
    label, *values = lines[0].split("\t")
    assert label == "profile_1"
    values = [float(v) for v in values]
    assert sum(values) == pytest.approx(100.0, abs=1e-3)
    return rank_sums(read_profile(out)[1]), values


def test_unresolved_share_above_the_limit_fails(converter, taxonomy_dir, tmp_path):
    rows = [(562, 100), (UNKNOWN, 700), (UNKNOWN_CHILD, 200)]
    src = write_counts(tmp_path / "in.tsv", rows)
    with pytest.raises(RuntimeError) as error:
        convert(converter, tmp_path, src, taxdump=taxonomy_dir)
    for text in ("90.0", "50", str(UNKNOWN), str(UNKNOWN_CHILD), "taxonomy version", "--max_unresolved_pct"):
        assert text in str(error.value)
    assert not (tmp_path / "out.bioboxes").exists()
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, max_unresolved_pct=100)
    assert sums["species"] == pytest.approx(10.0)
    assert qc == [10, 0, 90, 0]


def test_unresolved_share_equal_to_the_limit_passes(converter, taxonomy_dir, tmp_path):
    _, qc = convert_qc(converter, tmp_path, [(562, 50), (UNKNOWN, 50)], taxdump=taxonomy_dir)
    assert qc == [50, 0, 50, 0]


@pytest.mark.parametrize("include", [False, True])
def test_unclassified_reads_are_reported_and_are_not_unresolved(converter, taxonomy_dir, tmp_path, include):
    sums, qc = convert_qc(converter, tmp_path, [(562, 100), (0, 900)], taxdump=taxonomy_dir,
                          include_unclassified=include)
    assert qc == [10, 90, 0, 0]
    assert sums["species"] == pytest.approx(10.0 if include else 100.0)


def test_direct_mode_reports_all_shares_of_the_total_input(converter, taxonomy_dir, tmp_path):
    rows = [(562, 40), (0, 30), (UNKNOWN, 20), (1, 6), (131567, 4)]
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir)
    assert qc == [40, 30, 20, 10]
    assert sums["superkingdom"] == pytest.approx(40 / 70 * 100)


@pytest.mark.parametrize("taxid0, resolved, unresolved, expected", [
    (0, 40, 60, [40, 0, 60, 0]),      # nothing but the unresolved taxon can explain the missing 60 %
    (0, 60, 40, [60, 0, 40, 0]),
    (20, 50, 30, [50, 20, 30, 0]),
    (100, 40, 60, [40, 0, 60, 0]),    # taxid 0 also holds unmappable rows and says nothing about the free part
    (100, 60, 40, [60, 0, 40, 0]),
    (60, 40, 60, [40, 0, 60, 0]),     # 60 cannot be part of a taxon of 40, whatever taxid 0 holds
    (30, 40, 60, [40, 0, 60, 0]),
    (100, 40, 50, [40, 10, 50, 0]),
])
def test_clade_mode_keeps_unresolved_top_level_in_the_denominator(converter, taxonomy_dir, tmp_path, taxid0,
                                                                  resolved, unresolved, expected):
    # the child of the unresolved taxon is unresolved too and must not count twice
    rows = [(t, resolved * M) for t in ECOLI_LINEAGE] + [(UNKNOWN, unresolved * M), (UNKNOWN_CHILD, unresolved * M)]
    sums, qc = convert_qc(converter, tmp_path, rows + [(0, taxid0 * M)], taxdump=taxonomy_dir,
                          abundance_mode="clade", max_unresolved_pct=100)
    assert qc == pytest.approx(expected)
    share = resolved / (resolved + unresolved) * 100
    assert sums["superkingdom"] == pytest.approx(share) and sums["species"] == pytest.approx(share)
    sums, _ = convert_qc(converter, tmp_path, rows + [(0, taxid0 * M)], taxdump=taxonomy_dir,
                         abundance_mode="clade", max_unresolved_pct=100, include_unclassified=True)
    assert sums["superkingdom"] == pytest.approx(resolved)


def test_clade_mode_unresolved_top_level_fails_above_the_limit(converter, taxonomy_dir, tmp_path):
    src = write_counts(tmp_path / "in.tsv", [(2, 40 * M), (UNKNOWN, 60 * M), (UNKNOWN_CHILD, 60 * M)])
    with pytest.raises(RuntimeError, match=r"60\.0 %"):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")


def test_clade_mode_unresolved_under_a_resolved_parent_is_not_lost(converter, taxonomy_dir, tmp_path, caplog):
    rows = [(0, 20 * M), (2, 80 * M), (1224, 80 * M), (UNKNOWN, 60 * M), (UNKNOWN_CHILD, 60 * M)]
    with caplog.at_level("WARNING"):
        sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade")
    assert qc == pytest.approx([80, 20, 0, 0])
    assert sums == {"superkingdom": pytest.approx(100.0), "phylum": pytest.approx(100.0)}
    assert str(UNKNOWN) in caplog.text


def test_clade_mode_unresolved_parent_of_resolved_taxa(converter, taxonomy_dir, tmp_path):
    # the superkingdom is unresolved, its phyla are not: nothing is lost
    rows = [(UNKNOWN, 100 * M), (1224, 70 * M), (1236, 70 * M), (1239, 30 * M)]
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade")
    assert qc == pytest.approx([100, 0, 0, 0])
    assert sums == {"phylum": pytest.approx(100.0), "class": pytest.approx(70.0)}


def test_clade_mode_abundance_above_the_reported_ranks(converter, taxonomy_dir, tmp_path):
    rows = [(1, 100 * M), (131567, 95 * M), (2, 90 * M), (1224, 90 * M)]
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade")
    assert qc == pytest.approx([90, 0, 0, 10])
    assert sums["superkingdom"] == pytest.approx(100.0)


def test_clade_mode_certain_unresolved_share_applies_to_the_limit(converter, taxonomy_dir, tmp_path):
    src = write_counts(tmp_path / "in.tsv", [(0, 60 * M), (2, 40 * M), (UNKNOWN, 60 * M)])
    with pytest.raises(RuntimeError, match=r"60\.0 %"):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")


def test_clade_mode_two_unresolved_top_level_taxa_and_inflated_taxid0(converter, taxonomy_dir, tmp_path):
    rows = [(0, 100 * M), (2, 40 * M), (UNKNOWN, 30 * M), (UNKNOWN_CHILD, 30 * M)]
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade",
                          max_unresolved_pct=100)
    assert qc == pytest.approx([40, 0, 60, 0])
    assert sums["superkingdom"] == pytest.approx(40.0)


@pytest.mark.parametrize("resolved, unresolved, taxid0, upper", [
    (45, [30, 30], None, "55.00"),    # genus and its species
    (40, [20] * 4, None, "60.00"),
    (92, [1] * 10, None, "8.00"),
    (92, [1] * 10, 0, "8.00"),
    (70, [5, 3], 30, None),           # nothing is free
    (70, [5, 3], 100, "8.00"),        # inflated taxid 0
    (60, [25, 10], 20, "20.00"),
    (100, [40, 40, 30], None, None),
])
def test_clade_mode_unresolved_taxa_that_may_be_nested(converter, taxonomy_dir, tmp_path, caplog, resolved, unresolved,
                                                       taxid0, upper):
    # the profile is the same as without the unresolved rows, and the log gives the possible range
    rows = [(2, resolved * M), (1224, resolved * M)] + ([] if taxid0 is None else [(0, taxid0 * M)])
    expected, _ = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade")
    rows += [(UNKNOWN + i, value * M) for i, value in enumerate(unresolved)]
    with caplog.at_level("WARNING"):
        sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade")
    assert sums == expected and sums["superkingdom"] == pytest.approx(100.0)
    assert qc[2] == 0
    assert len(caplog.records) == 1 and "estimate" in caplog.text
    assert (f"0.00 to {upper} %" in caplog.text) if upper else (" to " not in caplog.text)


@pytest.mark.parametrize("taxid0", [0, 100])
def test_clade_mode_uses_id_lineage_of_unresolved_taxa(converter, taxonomy_dir, tmp_path, caplog, taxid0):
    # without rank_lineage the taxa stay unresolved, but their position is known
    nested = [(2, 50 * M, "2"), (0, taxid0 * M, ""), (UNKNOWN, 20 * M, f"2;{UNKNOWN}"),
              (UNKNOWN_CHILD, 20 * M, f"2;{UNKNOWN};{UNKNOWN_CHILD}")]
    outside = [(777777, 30 * M, "777777"), (777778, 25 * M, "777777;777778"), (777779, 5 * M, "777777;777779")]
    src = write_counts(tmp_path / "in.tsv", nested + outside, extra_header="\tid_lineage")
    with caplog.at_level("WARNING"):
        sums, qc = convert_file_qc(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")
    total = 100 if taxid0 else 80
    assert qc == pytest.approx([50 / total * 100, 20 if taxid0 else 0, 30 / total * 100, 0], abs=1e-3)
    assert sums["superkingdom"] == pytest.approx(50 / 80 * 100)
    assert "estimate" not in caplog.text


def test_clade_mode_known_unresolved_parent_of_placed_taxa(converter, taxonomy_dir, tmp_path):
    rows = [(UNKNOWN, 100 * M, UNKNOWN), (1224, 70 * M, f"{UNKNOWN};1224"), (1236, 70 * M, f"{UNKNOWN};1224;1236")]
    src = write_counts(tmp_path / "in.tsv", rows, extra_header="\tid_lineage")
    sums, qc = convert_file_qc(converter, tmp_path, src, taxdump=taxonomy_dir, abundance_mode="clade")
    assert qc == pytest.approx([70, 0, 30, 0])
    assert sums["phylum"] == pytest.approx(70.0)


@pytest.mark.parametrize("placed, above, taxid0, unresolved, free", [
    (40, 0, 0, 60, 60),
    (40, 0, 20, 60, 40),
    (40, 0, 60, 60, 0),
    (40, 0, 100, 60, 60),             # inflated taxid 0 carries no information
    (40, 60, 0, 60, 60),              # a listed root
])
def test_free_part_on_the_metaphlan_scale(converter, placed, above, taxid0, unresolved, free):
    result, room, tolerance = converter.free_part(placed * M, above * M, taxid0 * M, unresolved * M)
    assert result == pytest.approx(free * M) and room == pytest.approx(60 * M) and tolerance == pytest.approx(0.01 * M)


def test_free_part_on_another_scale(converter):
    assert converter.free_part(400, 600, 0, 600)[0] == 600        # root 1000
    assert converter.free_part(400, 0, 10, 600)[0] == float("inf")  # total not known


@pytest.mark.parametrize("values, free, expected", [
    ([], 60, 0), ([60], 60, 60), ([30, 30], 60, 60), ([60, 60, 60], 60, 60),
    ([30, 20], 60, 0), ([50, 50], 60, 50), ([70], 60, 60), ([5], 0, 0),
    ([50], 0, 50), ([50], 20, 50), ([70], 0, 60),
])
def test_estimate_outside(converter, values, free, expected):
    assert converter.estimate_outside(values, free, room=60, tolerance=0.01, placed_max=40, orphans=0) == expected


@pytest.mark.parametrize("unknown, limit, share", [(2, 0.01, "0.02 %"), (5001, 50, "50.01 %")])
def test_limit_message_shows_enough_digits_and_all_shares(converter, taxonomy_dir, tmp_path, unknown, limit, share):
    src = write_counts(tmp_path / "in.tsv", [(562, 9000 - unknown), (0, 900), (1, 100), (UNKNOWN, unknown)])
    with pytest.raises(RuntimeError) as error:
        convert(converter, tmp_path, src, taxdump=taxonomy_dir, max_unresolved_pct=limit)
    for text in (share, f"{(9000 - unknown) / 100:g} % classified", "9 % unclassified", "1 % above"):
        assert text in str(error.value)


@pytest.mark.parametrize("scale", [M, 10])  # MetaPhlAn values and cumulative counts
@pytest.mark.parametrize("resolved, unresolved", [(40, 60), (60, 40)])
def test_clade_mode_unresolved_taxon_below_a_listed_root(converter, taxonomy_dir, tmp_path, scale, resolved, unresolved):
    rows = [(1, 100 * scale), (2, resolved * scale), (UNKNOWN, unresolved * scale)]
    sums, qc = convert_qc(converter, tmp_path, rows, taxdump=taxonomy_dir, abundance_mode="clade",
                          max_unresolved_pct=100)
    assert qc == pytest.approx([resolved, 0, unresolved, 0])
    assert sums["superkingdom"] == pytest.approx(resolved)


def test_clade_mode_values_on_another_scale(converter, taxonomy_dir, tmp_path):
    # cumulative read counts: the 1e8 scale does not apply
    chain = [(t, 1000) for t in ECOLI_LINEAGE]
    sums, qc = convert_qc(converter, tmp_path, chain + [(UNKNOWN, 5), (0, 1000)], taxdump=taxonomy_dir,
                          abundance_mode="clade")
    assert qc == pytest.approx([50, 50, 0, 0])
    assert sums["superkingdom"] == pytest.approx(100.0)
    sums, qc = convert_qc(converter, tmp_path, [(2, 40), (UNKNOWN, 60)], taxdump=taxonomy_dir,
                          abundance_mode="clade", max_unresolved_pct=100)
    assert qc == pytest.approx([40, 0, 60, 0])
    assert sums["superkingdom"] == pytest.approx(40.0)


# --------------------------------------------------------------------------- merged IDs in clade mode
OLD_A, OLD_B = 99999001, 99999002


def merged_dump(taxonomy_dir, tmp_path, pairs):
    directory = tmp_path / "taxdump"
    shutil.copytree(taxonomy_dir, directory)
    (directory / "merged.dmp").write_text("".join(f"{old}\t|\t{new}\t|\n" for old, new in pairs))
    return directory


@pytest.mark.parametrize("target, rank", [("562", "species"), ("119857", "strain")])
def test_taxon_merged_into_its_listed_ancestor_is_counted_once(converter, taxonomy_dir, tmp_path, target, rank):
    taxdump = merged_dump(taxonomy_dir, tmp_path, pairs=[(OLD_A, target)])
    chain = ECOLI_LINEAGE if target == "562" else FRANCISELLA + [target]
    rows = [(t, 40 * M, ";".join(chain[: i + 1])) for i, t in enumerate(chain)]
    rows += [("2157", 60 * M, "2157"), (OLD_A, 25 * M, ";".join(chain + [str(OLD_A)]))]
    src = write_counts(tmp_path / "in.tsv", rows, extra_header="\tid_lineage")
    sums, qc = convert_file_qc(converter, tmp_path, src, taxdump=taxdump, abundance_mode="clade")
    assert sums["superkingdom"] == pytest.approx(100.0)
    assert sums[rank] == pytest.approx(40.0)
    assert qc == pytest.approx([100, 0, 0, 0])


def test_siblings_merged_into_one_id_are_summed(converter, taxonomy_dir, tmp_path, caplog):
    taxdump = merged_dump(taxonomy_dir, tmp_path, pairs=[(OLD_A, 562), (OLD_B, 562)])
    genus = ";".join(ECOLI_LINEAGE[:-1])
    rows = [(t, 100 * M, ";".join(ECOLI_LINEAGE[: i + 1])) for i, t in enumerate(ECOLI_LINEAGE[:-1])]
    rows += [(OLD_A, 60 * M, f"{genus};{OLD_A}"), (OLD_B, 30 * M, f"{genus};{OLD_B}")]
    src = write_counts(tmp_path / "in.tsv", rows, extra_header="\tid_lineage")
    with caplog.at_level("WARNING"):
        sums, _ = convert_file_qc(converter, tmp_path, src, taxdump=taxdump, abundance_mode="clade")
    assert sums["species"] == pytest.approx(90.0)
    assert not caplog.records


def test_merged_ids_without_id_lineage_give_a_warning(converter, taxonomy_dir, tmp_path, caplog):
    taxdump = merged_dump(taxonomy_dir, tmp_path, pairs=[(OLD_A, 562)])
    rows = [(t, 40 * M) for t in ECOLI_LINEAGE] + [(2157, 60 * M), (OLD_A, 25 * M)]
    with caplog.at_level("WARNING"):
        sums, _ = convert_qc(converter, tmp_path, rows, taxdump=taxdump, abundance_mode="clade")
    assert sums["species"] == pytest.approx(65.0)
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 1 and str(OLD_A) in messages[0] and "562" in messages[0]
    # above 100 %, the error points to the merged IDs
    src = write_counts(tmp_path / "in.tsv", [(t, 100 * M) for t in ECOLI_LINEAGE] + [(OLD_A, 25 * M)])
    with pytest.raises(RuntimeError, match=f"exceed 100.*{OLD_A}"):
        convert(converter, tmp_path, src, taxdump=taxdump, abundance_mode="clade")


@pytest.mark.parametrize("value", ["-1", "101", "nan", "half"])
def test_max_unresolved_pct_option_is_a_percentage(converter, value):
    with pytest.raises(argparse.ArgumentTypeError):
        converter.parse_percentage(value)


def test_command_line_writes_the_qc_file(converter, taxonomy_dir, tmp_path, monkeypatch):
    src = write_counts(tmp_path / "in.tsv", [(562, 100), (UNKNOWN, 300)])
    qc = tmp_path / "x_conversion_qc.tsv"
    argv = ["taxpasta_to_bioboxes.py", "-i", str(src), "-o", str(tmp_path / "x.bioboxes"), "-s", "s1",
            "--taxdump", str(taxonomy_dir), "--qc-output", str(qc), "--label", "x"]
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit):
        converter.main()
    monkeypatch.setattr("sys.argv", argv + ["--max-unresolved-pct", "80"])
    converter.main()
    assert qc.read_text().splitlines()[1] == "x\t25\t0\t75\t0"


@pytest.mark.parametrize("options, genus, species", [
    ([], 100.0, 75.0),                                          # direct: 100 + 300 reads in the genus
    (["--abundance-mode", "direct"], 100.0, 75.0),
    (["--abundance-mode", "clade"], 100.0, 75.0),
    (["--include-unclassified"], 80.0, 60.0),                   # 100 more reads in the denominator
    (["--abundance-mode", "clade", "--include-unclassified"], 80.0, 60.0),
])
def test_command_line_options_reach_the_conversion(converter, taxonomy_dir, tmp_path, monkeypatch, options, genus,
                                                   species):
    clade = "clade" in options
    # the same profile as reads per taxon and as cumulative values
    rows = [(2, 400), (561, 400), (562, 300)] if clade else [(561, 100), (562, 300)]
    src = write_counts(tmp_path / "in.tsv", [(0, 100)] + rows)
    out = tmp_path / "x.bioboxes"
    monkeypatch.setattr("sys.argv", ["taxpasta_to_bioboxes.py", "-i", str(src), "-o", str(out), "-s", "s1",
                                     "--taxdump", str(taxonomy_dir), *options])
    converter.main()
    sums = rank_sums(read_profile(out)[1])
    assert sums["genus"] == pytest.approx(genus) and sums["species"] == pytest.approx(species)


# Table with one count column per sample ('taxpasta merge', nf-core/taxprofiler). 1280 and 999999, which is not
# in the taxonomy, are found only in s1.
WIDE = "taxonomy_id\ts1\ts2\n0\t5\t10\n561\t0\t100\n562\t7\t300\n1280\t40\t0\n999999\t3\t\n"


def write_text(path, text):
    if path.suffix.lower() == ".gz":
        path.write_bytes(gzip.compress(text.encode()))
    else:
        path.write_text(text)
    return path


def test_count_column_gives_the_profile_of_the_single_sample_file(converter, taxonomy_dir, tmp_path, caplog):
    single = write_counts(tmp_path / "s2.tsv", [(0, 10), (561, 100), (562, 300)])
    expected = convert(converter, tmp_path, single, taxdump=taxonomy_dir)[1].read_text()
    qc = tmp_path / "qc.tsv"
    caplog.clear()
    out = convert(converter, tmp_path, write_text(tmp_path / "wide.tsv", WIDE), taxdump=taxonomy_dir,
                  count_column="s2", qc_file=qc)[1]
    assert out.read_text() == expected
    # taxa of other samples (0 or empty) give no rows, no warnings and no unresolved share
    assert not [record for record in caplog.records if record.levelname != "INFO"]
    assert dict(zip(*(line.split("\t") for line in qc.read_text().splitlines())))["unresolved_pct"] == "0"


@pytest.mark.parametrize("name", ["wide.tsv.gz", "wide.TSV.GZ"])
def test_gzipped_table_gives_the_same_profile(converter, taxonomy_dir, tmp_path, name):
    plain, zipped = tmp_path / "plain", tmp_path / "zipped"
    plain.mkdir()
    zipped.mkdir()
    options = dict(taxdump=taxonomy_dir, count_column="s2")
    expected = convert(converter, plain, write_text(plain / "wide.tsv", WIDE), **options)[1]
    assert convert(converter, zipped, write_text(zipped / name, WIDE), **options)[1].read_text() == expected.read_text()


@pytest.mark.parametrize("count_column, message", [
    ("s3", "no count column 's3' (count columns: s1, s2)"),
    ("rank", "no count column 'rank' (count columns: s1, s2)"),   # an annotation, not a sample
    ("count", "name the column of the sample in the samplesheet column count_column"),
])
def test_missing_count_column_lists_the_available_ones(converter, tmp_path, caplog, count_column, message):
    header, *rows = [line.split("\t", 1) for line in WIDE.splitlines()]
    text = "\n".join([f"{header[0]}\trank\t{header[1]}"] + [f"{taxid}\t\t{counts}" for taxid, counts in rows])
    src = write_text(tmp_path / "wide.tsv", text)
    with pytest.raises(SystemExit):
        converter.read_profile(src, count_column)
    assert message in caplog.text
    assert "s1, s2" in caplog.text


def test_named_column_is_used_in_a_table_with_a_count_column(converter, tmp_path):
    src = write_text(tmp_path / "both.tsv", "taxonomy_id\tcount\ts2\n562\t1\t2\n")
    assert converter.read_profile(src)["count"].tolist() == [1]
    assert converter.read_profile(src, "s2")["count"].tolist() == [2]


@pytest.mark.parametrize("header", [
    '"taxonomy_id"\t"id_lineage"\t"S2"', " Taxonomy_ID \tID_lineage\ts2 ", "\ufefftaxonomy_id\tid_lineage\ts2",
    '\ufeff"TAXONOMY_ID"\t id_lineage\t" s2"',
])
def test_column_names_are_compared_without_case_quotes_and_blanks(converter, tmp_path, header):
    src = write_text(tmp_path / "wide.tsv", f"{header}\r\n562\t1;562\t3\r\n")
    df = converter.read_profile(src, "s2")
    assert df.to_dict("list") == {"taxonomy_id": [562], "id_lineage": ["1;562"], "count": [3]}


def test_exact_column_name_is_preferred_and_ambiguous_names_are_rejected(converter, tmp_path, caplog):
    src = write_text(tmp_path / "wide.tsv", "taxonomy_id\tS2\ts2\tx\tx\n562\t1\t2\t3\t4\n")
    assert converter.read_profile(src, "s2")["count"].tolist() == [2]
    assert converter.read_profile(src, "S2")["count"].tolist() == [1]
    with pytest.raises(SystemExit):
        converter.read_profile(src, "x")
    assert "more than one column 'x'" in caplog.text


@pytest.mark.parametrize("cells", ["0\n1280\t0", "\n1280\t0.0", "abc\n1280\t"])
def test_column_without_counts_fails_and_is_named(converter, taxonomy_dir, tmp_path, cells):
    src = write_text(tmp_path / "wide.tsv", f"taxonomy_id\ts2\n562\t{cells}\n")
    with pytest.raises(RuntimeError, match="column 's2' of .*wide.tsv has no taxonomy ID with a count above zero"):
        convert(converter, tmp_path, src, taxdump=taxonomy_dir, count_column="s2")
    assert convert(converter, tmp_path, src, taxdump=taxonomy_dir, count_column="s2", allow_empty=True)[0] == 0


def test_rows_with_a_trailing_tab_keep_their_columns(converter, tmp_path):
    src = write_text(tmp_path / "wide.tsv", "taxonomy_id\ts1\ts2\n562\t1\t2\t\n1280\t3\t4\t\n")
    df = converter.read_profile(src, "s2")
    assert df["taxonomy_id"].tolist() == [562, 1280] and df["count"].tolist() == [2, 4]


def test_count_column_option(converter, taxonomy_dir, tmp_path, monkeypatch):
    src = write_text(tmp_path / "wide.tsv", WIDE)
    out = tmp_path / "x.bioboxes"
    monkeypatch.setattr("sys.argv", ["taxpasta_to_bioboxes.py", "-i", str(src), "-o", str(out), "-s", "s1",
                                     "--taxdump", str(taxonomy_dir), "--count-column", "s2"])
    converter.main()
    assert {row["TAXID"] for row in read_profile(out)[1] if row["RANK"] == "species"} == {"562"}


@pytest.mark.parametrize("name", ["table.tsv", "table.tsv.gz"])
@pytest.mark.parametrize("text, message", [
    # an additional tab in a name shifts the count
    ("taxonomy_id\tname\tcount\n1280\tS. aureus\t5\n562\tE\tcoli\t300\n", "Line 3 .* 4 fields.*3 columns"),
    ("taxonomy_id\tcount\n562\t7\t300\n", "Line 2 .* 3 fields.*2 columns"),
    ("taxonomy_id\tcount\n562\t7\t\t300\n", "Line 2 .* 4 fields.*2 columns"),
    # a lost field: the count is missing, or that of another sample
    ("taxonomy_id\tname\tcount\n\n562\t300\n", "Line 3 .* no cell for column 'count'"),
    ("taxonomy_id\tcount\ts2\n562\t300\n", "Line 2 .* no cell for column 's2'"),
    ("taxonomy_id\tcount\n562\n", "Line 2 .* no cell for column 'count'"),
])
def test_rows_that_do_not_match_the_header_stop_with_the_line(converter, tmp_path, caplog, name, text, message):
    with pytest.raises(SystemExit):
        converter.read_profile(write_text(tmp_path / name, text))
    assert re.search(message, caplog.text)


@pytest.mark.parametrize("text", [
    "taxonomy_id\tcount\n562\t300\t\t\n\n",                         # empty surplus fields and an empty line
    "taxonomy_id\tcount\tid_lineage\trank_lineage\n562\t300\n",     # only lineage cells are missing at the end
    'taxonomy_id\tname\tcount\n562\t"E\tcoli"\t300\n',              # a tab inside quotes is no separator
])
def test_harmless_differences_in_row_length_are_accepted(converter, tmp_path, caplog, text):
    df = converter.read_profile(write_text(tmp_path / "table.tsv", text))
    assert df["taxonomy_id"].tolist() == [562] and df["count"].tolist() == [300]
    assert not caplog.records


def test_counts_that_are_not_numbers_give_a_warning(converter, tmp_path, caplog):
    src = write_text(tmp_path / "table.tsv", "taxonomy_id\tcount\n562\t3\n561\tabc\n1280\t\n1279\t1,000\n")
    assert converter.read_profile(src)["count"].tolist() == [3]
    assert "Skipping 2 rows whose value in column 'count' is not a number: 'abc', '1,000'" in caplog.text


def test_count_column_in_clade_mode(converter, test_data, taxonomy_dir, tmp_path, caplog):
    single = test_data / "taxpasta" / "sample1_metaphlan.tsv"
    options = dict(taxdump=taxonomy_dir, abundance_mode="clade")
    expected = convert(converter, tmp_path, single, **options)[1].read_text()
    # the same values next to a sample with other values and a taxon that is not in the taxonomy
    rows = [line.split("\t") for line in single.read_text().splitlines()[1:]]
    wide = "taxonomy_id\ts1\ts2\n" + "".join(f"{taxid}\t100000000\t{value}\n" for taxid, value in rows) + "999999\t100000000\t0\n"
    caplog.clear()
    out = convert(converter, tmp_path, write_text(tmp_path / "wide.tsv", wide), count_column="s2", **options)[1]
    assert out.read_text() == expected
    assert not [record for record in caplog.records if record.levelname != "INFO"]
