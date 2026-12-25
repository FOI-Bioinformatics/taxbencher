"""Unit tests for bin/validate_bioboxes.py and bin/fix_gold_standard.py."""

import re
import shlex
import subprocess
import sys

import pytest

from conftest import BIN, OUTDATED_ECOLI, rank_sums, read_profile

HEADER = "@SampleID:{sid}\n@Version:0.9.1\n@Ranks:superkingdom|phylum|class|order|family|genus|species|strain\n@TaxonomyID:NCBI\n"


def write(path, text):
    path.write_text(text)
    return path


# --------------------------------------------------------------------------- validator
def test_valid_gold_standards_pass(validator, test_data):
    names = sorted(path.name for path in test_data.glob("gold_standard*.bioboxes"))
    assert "gold_standard_realistic.bioboxes" in names
    for name in names:
        ok, errors, warnings, stats = validator.validate_bioboxes(test_data / name)
        assert ok, (name, errors)
        assert stats["samples"]
        assert not any("empty first TAXPATH element" in warning for warning in warnings), name


def test_rank_sum_above_100_is_error(validator, tmp_path):
    f = write(tmp_path / "bad.bioboxes", HEADER.format(sid="s") +
              "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n2\tsuperkingdom\t2\tBacteria\t80\n2157\tsuperkingdom\t2157\tArchaea\t40\n")
    ok, errors, _w, _s = validator.validate_bioboxes(f)
    assert not ok
    assert any("> 100%" in e for e in errors)


def test_strict_gives_a_non_zero_status_for_an_invalid_file(test_data, tmp_path):
    def status(*args):
        return subprocess.run([sys.executable, str(BIN / "validate_bioboxes.py"), *map(str, args)],
                              capture_output=True).returncode

    invalid = write(tmp_path / "bad.bioboxes", HEADER.format(sid="s") +
                    "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n2\tsuperkingdom\t2\tBacteria\t140\n")
    assert status("--strict", invalid) == 1
    assert status(invalid) == 0                     # without --strict, errors are only printed
    assert status("--strict", test_data / "gold_standard.bioboxes") == 0


def test_rank_sum_below_100_is_only_warning(validator, tmp_path):
    f = write(tmp_path / "partial.bioboxes", HEADER.format(sid="s") +
              "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n2\tsuperkingdom\t2\tBacteria\t60\n")
    ok, errors, warnings, _s = validator.validate_bioboxes(f)
    assert ok and not errors
    assert any("< 100%" in w for w in warnings)


def test_empty_taxpath_elements_allowed_but_last_must_match(validator, tmp_path):
    f = write(tmp_path / "gap.bioboxes", HEADER.format(sid="s") +
              "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n1236\tclass\t2||1236\tBacteria||Gammaproteobacteria\t100\n")
    ok, errors, _w, _s = validator.validate_bioboxes(f)
    assert ok, errors
    f2 = write(tmp_path / "mismatch.bioboxes", HEADER.format(sid="s") +
               "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n1236\tclass\t2|1224|999\tBacteria|P|G\t100\n")
    ok, errors, _w, _s = validator.validate_bioboxes(f2)
    assert not ok and any("does not match TAXID" in e for e in errors)


def test_empty_superkingdom_is_one_warning_per_sample(validator, tmp_path):
    columns = "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n"
    rows = "".join(f"{taxid}\tclass\t||{taxid}\t||x\t10\n" for taxid in range(11, 16))
    f = write(tmp_path / "gold.bioboxes", HEADER.format(sid="a") + columns + rows +
              HEADER.format(sid="b") + columns + rows)
    _, _, warnings, _ = validator.validate_bioboxes(f)
    found = [warning for warning in warnings if "empty first TAXPATH element" in warning]
    assert len(found) == 2 and all("5 row(s)" in warning for warning in found)
    # an @Ranks line that starts lower has no element for the superkingdom
    f = write(tmp_path / "low.bioboxes", HEADER.format(sid="a").replace("superkingdom|", "") + columns +
              "11\tclass\t|11\t|x\t10\n12\torder\t||12\t||x\t10\n")
    _, _, warnings, _ = validator.validate_bioboxes(f)
    assert not any("empty first TAXPATH element" in warning for warning in warnings)


def test_two_element_path_error_names_the_option_for_missing_superkingdoms(validator, tmp_path):
    f = write(tmp_path / "gold.bioboxes", HEADER.format(sid="s") + "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n"
              "2732396\tphylum\t|2732396\t|x\t10\n1224\tphylum\t1224|1224\tx|x\t10\n")
    _, errors, _, _ = validator.validate_bioboxes(f)
    found = [error for error in errors if "OPAL cannot read" in error]
    assert len(found) == 2
    assert "--fill-higher-ranks" in found[0] and "--fill-higher-ranks" not in found[1]


def test_multi_sample_and_expected_sample_ids(validator, tmp_path):
    block = "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n2\tsuperkingdom\t2\tBacteria\t100\n"
    f = write(tmp_path / "multi.bioboxes", HEADER.format(sid="a") + block + "\n" + HEADER.format(sid="b") + block)
    ok, errors, _w, stats = validator.validate_bioboxes(f, expected_samples=["a", "b"])
    assert ok, errors
    assert stats["samples"] == ["a", "b"]
    ok, errors, _w, _s = validator.validate_bioboxes(f, expected_samples=["c"])
    assert not ok and any("not present" in e for e in errors)


def test_unsupported_rank_and_duplicate_taxid(validator, tmp_path):
    f = write(tmp_path / "ranks.bioboxes", HEADER.format(sid="s") +
              "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n1\tno rank\t1\troot\t50\n2\tsuperkingdom\t2\tBacteria\t25\n2\tsuperkingdom\t2\tBacteria\t25\n")
    ok, errors, _w, _s = validator.validate_bioboxes(f)
    assert not ok
    assert any("unsupported by OPAL" in e for e in errors)
    assert any("more than once" in e for e in errors)


# --------------------------------------------------------------------------- fixer
def test_fill_higher_ranks_from_species_and_strain(fixer, taxonomy_dir, tmp_path):
    truth = write(tmp_path / "truth.tsv", HEADER.format(sid="demo") +
                  "@@TAXID\tRANK\tPERCENTAGE\n264\tstrain\t30\n119857\tstrain\t45\n622488\tspecies\t20\n2173\tspecies\t5\n")
    out = tmp_path / "gs.bioboxes"
    fixer.fix_gold_standard(truth, out, None, fixer.DEFAULT_RANKS, taxonomy_dir,
                            fill_higher=True, renormalise=False, taxonomy_db="NCBI", version="0.9.1")
    headers, rows = read_profile(out)
    assert headers["SampleID"] == "demo"
    sums = rank_sums(rows)
    # strains of F. tularensis (263) fill the species level: 30 + 45 + 20 + 5 = 100
    assert sums["species"] == pytest.approx(100.0)
    assert sums["superkingdom"] == pytest.approx(100.0)
    species = {r["TAXID"]: float(r["PERCENTAGE"]) for r in rows if r["RANK"] == "species"}
    assert species["263"] == pytest.approx(75.0)
    # strain rank only partially covered
    assert sums["strain"] == pytest.approx(75.0)
    sk = {r["TAXID"]: float(r["PERCENTAGE"]) for r in rows if r["RANK"] == "superkingdom"}
    assert sk == {"2": pytest.approx(95.0), "2157": pytest.approx(5.0)}


def test_renormalise_is_per_rank(fixer, taxonomy_dir, tmp_path):
    src = write(tmp_path / "scaled.tsv", HEADER.format(sid="s") +
                "@@TAXID\tRANK\tPERCENTAGE\n2\tsuperkingdom\t50\n562\tspecies\t10\n1280\tspecies\t30\n")
    out = tmp_path / "gs.bioboxes"
    fixer.fix_gold_standard(src, out, "s", fixer.DEFAULT_RANKS, taxonomy_dir,
                            fill_higher=False, renormalise=True, taxonomy_db="NCBI", version="0.9.1")
    _, rows = read_profile(out)
    sums = rank_sums(rows)
    assert sums["superkingdom"] == pytest.approx(100.0)
    assert sums["species"] == pytest.approx(100.0)
    species = {r["TAXID"]: float(r["PERCENTAGE"]) for r in rows if r["RANK"] == "species"}
    assert species["562"] == pytest.approx(25.0) and species["1280"] == pytest.approx(75.0)


def test_substrain_is_aggregated_into_strain_and_unknown_dropped(fixer, taxonomy_dir, tmp_path):
    # 401614 is a sub-strain under strain 264 in the reduced taxonomy; 999999 is unknown
    src = write(tmp_path / "sub.tsv", HEADER.format(sid="s") +
                "@@TAXID\tRANK\tPERCENTAGE\n401614\tstrain\t60\n264\tstrain\t40\n999999\tspecies\t5\n")
    out = tmp_path / "gs.bioboxes"
    fixer.fix_gold_standard(src, out, "s", fixer.DEFAULT_RANKS, taxonomy_dir,
                            fill_higher=False, renormalise=False, taxonomy_db="NCBI", version="0.9.1")
    _, rows = read_profile(out)
    strains = {r["TAXID"]: float(r["PERCENTAGE"]) for r in rows if r["RANK"] == "strain"}
    assert strains == {"264": pytest.approx(100.0)}
    assert not any(r["TAXID"] == "999999" for r in rows)


def test_fixed_file_passes_validator(fixer, validator, taxonomy_dir, tmp_path):
    src = write(tmp_path / "t.tsv", HEADER.format(sid="s") + "@@TAXID\tRANK\tPERCENTAGE\n562\tspecies\t70\n1280\tspecies\t30\n")
    out = tmp_path / "gs.bioboxes"
    fixer.fix_gold_standard(src, out, "s", fixer.DEFAULT_RANKS, taxonomy_dir,
                            fill_higher=True, renormalise=False, taxonomy_db="NCBI", version="0.9.1")
    ok, errors, _w, _s = validator.validate_bioboxes(out, expected_samples=["s"])
    assert ok, errors


GOOD_ROW = "2\tsuperkingdom\t2\tBacteria\t{pct}\n"
ONE_RANK_HEADER = "@SampleID:{sid}\n@Version:0.9.1\n@Ranks:superkingdom\n@TaxonomyID:NCBI\n@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n"


def test_nan_percentage_is_an_error(validator, tmp_path):
    f = tmp_path / "nan.bb"
    f.write_text(ONE_RANK_HEADER.format(sid="s1") + GOOD_ROW.format(pct="nan"))
    ok, errors, _, _ = validator.validate_bioboxes(f)
    assert not ok and any("finite" in e for e in errors)


def test_header_after_column_line_is_an_error(validator, tmp_path):
    f = tmp_path / "order.bb"
    f.write_text(ONE_RANK_HEADER.format(sid="s1") + "@Extra:x\n" + GOOD_ROW.format(pct="100"))
    ok, errors, _, _ = validator.validate_bioboxes(f)
    assert not ok and any("after the @@" in e for e in errors)


def test_header_keys_are_case_insensitive(validator, tmp_path):
    f = tmp_path / "case.bb"
    f.write_text(ONE_RANK_HEADER.format(sid="s1").replace("@SampleID", "@SampleId") + GOOD_ROW.format(pct="100"))
    ok, errors, _, _ = validator.validate_bioboxes(f, ["s1"])
    assert ok, errors


def test_fix_keeps_samples_of_multi_sample_files_apart(fixer, validator, taxonomy_dir, tmp_path):
    src = tmp_path / "multi.bb"
    src.write_text("@SampleID:sA\n@@TAXID\tRANK\tPERCENTAGE\n263\tspecies\t100\n"
                   "@SampleID:sB\n@@TAXID\tRANK\tPERCENTAGE\n562\tspecies\t100\n")
    out = tmp_path / "fixed.bb"
    fixer.fix_gold_standard(src, out, None, fixer.DEFAULT_RANKS, taxonomy_dir,
                            True, False, "NCBI", "0.9.1")
    ok, errors, _, stats = validator.validate_bioboxes(out, ["sA", "sB"])
    assert ok, errors
    text = out.read_text()
    block_a, block_b = text.split("@SampleID:sB")
    assert "\t263\t" not in block_b and "562\tspecies" not in block_a
    assert "2\tsuperkingdom" in block_a and "2\tsuperkingdom" in block_b


def test_fix_rejects_nan_and_negative_percentages(fixer, tmp_path):
    src = tmp_path / "bad.bb"
    src.write_text("@SampleID:s\n@@TAXID\tRANK\tPERCENTAGE\n263\tspecies\tnan\n562\tspecies\t-5\n561\tgenus\t50\n")
    blocks = fixer.parse_input(src)
    assert [row for _, rows in blocks for row in rows] == [(561, "genus", 50.0)]


def test_validate_taxpasta_accepts_unclassified_and_zero_counts(test_data):
    result = subprocess.run([sys.executable, str(BIN / "validate_taxpasta.py"), "--strict",
                             str(test_data / "taxpasta" / "realistic_kraken2.tsv")], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


# --------------------------------------------------------------------------- taxonomy IDs of the gold standard
COLUMNS = "@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n"


def gold_with_taxid(tmp_path, taxid, taxonomy_id="NCBI"):
    text = HEADER.format(sid="s").replace("@TaxonomyID:NCBI", f"@TaxonomyID:{taxonomy_id}")
    return write(tmp_path / "gold.bioboxes", text + COLUMNS +
                 f"{taxid}\tspecies\t2|1224|1236|91347|543|561|{taxid}\t\t100\n")


def test_merged_gold_taxid_is_an_error_naming_the_current_id(validator, merged_taxonomy, tmp_path):
    ok, errors, _, _ = validator.validate_bioboxes(gold_with_taxid(tmp_path, OUTDATED_ECOLI), taxdump=merged_taxonomy)
    assert not ok
    assert len(errors) == 1  # one message, although the ID is both TAXID and TAXPATH element
    assert "99999562 -> 562" in errors[0] and "fix_gold_standard.py" in errors[0]


def test_unknown_gold_taxid_is_a_warning(validator, merged_taxonomy, tmp_path):
    ok, _, warnings, _ = validator.validate_bioboxes(gold_with_taxid(tmp_path, 999999999), taxdump=merged_taxonomy)
    assert ok
    assert sum("999999999" in w for w in warnings) == 1
    # printed first: the report shows a limited number of warnings
    assert "999999999" in warnings[0]


def test_gold_is_not_checked_without_taxdump(validator, tmp_path):
    ok, *_ = validator.validate_bioboxes(gold_with_taxid(tmp_path, OUTDATED_ECOLI))
    assert ok


@pytest.mark.parametrize("taxonomy_id, checked", [("NCBI_2024-01-01", True), ("ncbi", True), ("GTDB", False)])
def test_only_ncbi_gold_standards_are_checked(validator, merged_taxonomy, tmp_path, taxonomy_id, checked):
    gold = gold_with_taxid(tmp_path, OUTDATED_ECOLI, taxonomy_id)
    _, errors, _, _ = validator.validate_bioboxes(gold, taxdump=merged_taxonomy)
    assert any("99999562 -> 562" in e for e in errors) is checked


def test_gold_without_taxonomy_header_is_checked(validator, merged_taxonomy, tmp_path):
    gold = gold_with_taxid(tmp_path, OUTDATED_ECOLI)
    gold.write_text(gold.read_text().replace("@TaxonomyID:NCBI\n", ""))
    _, errors, _, _ = validator.validate_bioboxes(gold, taxdump=merged_taxonomy)
    assert any("99999562 -> 562" in e for e in errors)


def test_merged_id_in_taxpath_only_is_an_error(validator, merged_taxonomy, tmp_path):
    gold = write(tmp_path / "gold.bioboxes", HEADER.format(sid="s") + COLUMNS +
                 f"83333\tstrain\t2|1224|1236|91347|543|561|{OUTDATED_ECOLI}|83333\t\t100\n")
    ok, errors, _, _ = validator.validate_bioboxes(gold, taxdump=merged_taxonomy)
    assert not ok and any("99999562 -> 562" in e for e in errors)


def test_cami_strain_identifiers_are_not_reported_as_unknown(validator, merged_taxonomy, tmp_path):
    gold = write(tmp_path / "gold.bioboxes", HEADER.format(sid="s") + COLUMNS +
                 "562.1\tstrain\t2|1224|1236|91347|543|561|562|562.1\t\t100\n")
    _, errors, warnings, _ = validator.validate_bioboxes(gold, taxdump=merged_taxonomy)
    assert not any("not found in the taxdump" in m or "merged" in m for m in errors + warnings)


def test_incomplete_taxdump_is_an_error(validator, tmp_path):
    ok, errors, _, _ = validator.validate_bioboxes(gold_with_taxid(tmp_path, 562), taxdump=tmp_path)
    assert not ok and any("nodes.dmp" in e for e in errors)


def test_printed_repair_command_repairs_the_file(merged_taxonomy, tmp_path):
    """Run the command from the error message and validate its output against the same taxdump."""
    folder = tmp_path / "with space"
    folder.mkdir()
    gold = gold_with_taxid(folder, OUTDATED_ECOLI)

    def validate(path):
        return subprocess.run([sys.executable, "-S", str(BIN / "validate_bioboxes.py"), "--strict", str(path),
                               "--taxdump", str(merged_taxonomy)], capture_output=True, text=True)

    first = validate(gold)
    assert first.returncode == 1
    command = shlex.split(re.search(r"python3 (.*fix_gold_standard\.py .*)", first.stdout).group(1))
    repair = subprocess.run([sys.executable, *command], cwd=tmp_path, capture_output=True, text=True)
    assert repair.returncode == 0, repair.stdout + repair.stderr
    fixed = tmp_path / "gold_fixed.bioboxes"
    second = validate(fixed)
    assert second.returncode == 0, second.stdout
    _, rows = read_profile(fixed)
    assert [(r["TAXID"], r["TAXPATH"]) for r in rows] == [("562", "2|1224|1236|91347|543|561|562")]
