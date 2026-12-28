"""Unit tests for bin/taxbencher_taxonomy.py (taxopy-based lineage lookups)."""

import io
import shutil
import tarfile
import zipfile

import pytest

from conftest import ECOLI, OUTDATED_ECOLI, TAXDUMP, read_profile


def test_lineage_is_root_first(taxonomy, taxonomy_dir):
    lineage = taxonomy.TaxonomyResolver(taxonomy_dir).resolve(ECOLI)
    assert lineage.taxids[0] == 1
    assert lineage.taxids[-1] == ECOLI
    assert lineage.ranks[-1] == "species"
    assert lineage.names[-1] == "Escherichia coli"
    assert len(lineage.taxids) == len(lineage.ranks) == len(lineage.names)


def test_unknown_taxid_resolves_to_none(taxonomy, taxonomy_dir):
    assert taxonomy.TaxonomyResolver(taxonomy_dir).resolve(999999999) is None


def test_merged_taxid_resolves_to_current_node(taxonomy, merged_taxonomy):
    resolver = taxonomy.TaxonomyResolver(merged_taxonomy)
    assert resolver.current_taxid(OUTDATED_ECOLI) == ECOLI
    lineage = resolver.resolve(OUTDATED_ECOLI)
    # taxopy on its own keeps the outdated ID as the leaf; it must be the current node
    assert lineage.taxids == resolver.resolve(ECOLI).taxids


def test_archive_and_directory_give_same_lineage(taxonomy, taxdump, taxonomy_dir, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from_archive = taxonomy.TaxonomyResolver(taxdump).resolve(ECOLI)
    from_dir = taxonomy.TaxonomyResolver(taxonomy_dir).resolve(ECOLI)
    assert from_archive.taxids == from_dir.taxids
    assert not list(tmp_path.iterdir())  # the archive is extracted to a temporary directory


def test_extract_zip_with_subdirectory_and_without_merged(taxonomy, taxonomy_dir, tmp_path):
    archive = tmp_path / "taxdmp_2025-01-01.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for name in ("nodes.dmp", "names.dmp"):
            zf.write(taxonomy_dir / name, f"taxdmp/{name}")
    out = taxonomy.extract_taxdump(archive, tmp_path / "out")
    assert sorted(p.name for p in out.iterdir()) == ["merged.dmp", "names.dmp", "nodes.dmp"]
    assert (out / "merged.dmp").stat().st_size == 0
    assert taxonomy.TaxonomyResolver(out).resolve(ECOLI).taxids[-1] == ECOLI


def test_extract_rejects_archive_without_names(taxonomy, taxonomy_dir, tmp_path):
    archive = tmp_path / "broken.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(taxonomy_dir / "nodes.dmp", arcname="nodes.dmp")
    with pytest.raises(ValueError, match="names.dmp"):
        taxonomy.extract_taxdump(archive, tmp_path / "out")


def test_directory_without_dmp_files_is_rejected(taxonomy, tmp_path):
    with pytest.raises(FileNotFoundError, match="nodes.dmp"):
        taxonomy.TaxonomyResolver(tmp_path)


def test_cli_extract(taxonomy, taxdump, tmp_path, capsys):
    assert taxonomy.main(["extract", str(taxdump), str(tmp_path / "td")]) == 0
    assert (tmp_path / "td" / "names.dmp").is_file()
    assert taxonomy.main(["extract", str(tmp_path / "missing.tar.gz"), str(tmp_path / "x")]) == 1


def test_download_extracts_and_removes_the_archive(taxonomy, tmp_path, monkeypatch):
    monkeypatch.setattr(taxonomy, "NCBI_TAXDUMP_URL", TAXDUMP.as_uri())
    dest = tmp_path / "taxdump"
    assert taxonomy.main(["download", str(dest)]) == 0
    assert sorted(p.name for p in dest.iterdir()) == ["merged.dmp", "names.dmp", "nodes.dmp"]
    assert [p.name for p in tmp_path.iterdir()] == ["taxdump"]
    assert taxonomy.TaxonomyResolver(dest).resolve(ECOLI).taxids[-1] == ECOLI


def test_download_reports_failure(taxonomy, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(taxonomy, "NCBI_TAXDUMP_URL", (tmp_path / "missing.tar.gz").as_uri())
    assert taxonomy.main(["download", str(tmp_path / "taxdump")]) == 1
    assert "--taxdump" in capsys.readouterr().err


class FakeResponse(io.BytesIO):
    def __init__(self, data, length):
        super().__init__(data)
        self.headers = {} if length is None else {"Content-Length": str(length)}


@pytest.mark.parametrize("length_known", [True, False])
def test_incomplete_download_is_reported(taxonomy, tmp_path, monkeypatch, capsys, length_known):
    data = TAXDUMP.read_bytes()
    timeouts = []

    def urlopen(url, timeout=None):
        timeouts.append(timeout)
        return FakeResponse(data[: len(data) // 2], len(data) if length_known else None)

    monkeypatch.setattr(taxonomy.urllib.request, "urlopen", urlopen)
    assert taxonomy.main(["download", str(tmp_path / "taxdump")]) == 1
    message = capsys.readouterr().err
    assert "could not download" in message and "--taxdump" in message
    assert ("incomplete" in message) or not length_known
    assert timeouts and timeouts[0]


def test_stalled_download_is_reported(taxonomy, tmp_path, monkeypatch, capsys):
    def urlopen(url, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr(taxonomy.urllib.request, "urlopen", urlopen)
    assert taxonomy.main(["download", str(tmp_path / "taxdump")]) == 1
    assert "timed out" in capsys.readouterr().err


def test_converter_places_merged_taxid_on_current_node(converter, merged_taxonomy, tmp_path):
    src = tmp_path / "merged.tsv"
    src.write_text(f"taxonomy_id\tcount\n{OUTDATED_ECOLI}\t10\n")
    out = tmp_path / "merged.bioboxes"
    converter.convert_taxpasta_to_bioboxes(input_file=src, output_file=out, sample_id="s1",
                                           ranks=converter.parse_ranks(converter.DEFAULT_RANKS),
                                           taxdump=merged_taxonomy)
    _, rows = read_profile(out)
    species = [row for row in rows if row["RANK"] == "species"]
    assert [row["TAXID"] for row in species] == [str(ECOLI)]


def test_fixer_replaces_merged_taxid(fixer, merged_taxonomy, tmp_path):
    src = tmp_path / "truth.tsv"
    src.write_text(f"{OUTDATED_ECOLI}\tspecies\t100\n")
    out = tmp_path / "gold.bioboxes"
    fixer.fix_gold_standard(src, out, "s", fixer.DEFAULT_RANKS, merged_taxonomy,
                            True, False, "NCBI", "0.9.1")
    _, rows = read_profile(out)
    assert {row["TAXID"] for row in rows if row["RANK"] == "species"} == {str(ECOLI)}


VIRUSES = 10239
PHAGE_T4 = 10665


@pytest.fixture
def viral_taxonomy(taxonomy_dir, tmp_path):
    """Copy of the reduced taxdump with Viruses ranked "acellular root", as in current NCBI dumps."""
    directory = tmp_path / "taxdump_viral"
    shutil.copytree(taxonomy_dir, directory)
    with open(directory / "nodes.dmp", "a") as handle:
        handle.write(f"{VIRUSES}\t|\t1\t|\tacellular root\t|\n")
        handle.write(f"{PHAGE_T4}\t|\t{VIRUSES}\t|\tspecies\t|\n")
    with open(directory / "names.dmp", "a") as handle:
        handle.write(f"{VIRUSES}\t|\tViruses\t|\t\t|\tscientific name\t|\n")
        handle.write(f"{PHAGE_T4}\t|\tEscherichia phage T4\t|\t\t|\tscientific name\t|\n")
    return directory


def test_acellular_root_is_the_superkingdom_of_viruses(taxonomy):
    lineage = taxonomy.Lineage([1, 10239, 2559587], ["no rank", "acellular root", "realm"],
                               ["root", "Viruses", "Riboviria"])
    assert taxonomy.select_rank_nodes(lineage, ["superkingdom", "phylum"]) == {"superkingdom": (10239, "Viruses")}


def test_cellular_root_and_kingdom_are_not_superkingdom(taxonomy):
    assert taxonomy.normalise_rank("cellular root") == "cellular root"
    assert taxonomy.normalise_rank("kingdom") == "kingdom"


def test_converter_and_fixer_share_rank_rules(converter, fixer, taxonomy):
    assert converter.normalise_rank("acellular root") == fixer.normalise_rank("acellular root") == "superkingdom"


def superkingdoms(rows):
    return {int(row["TAXID"]): float(row["PERCENTAGE"]) for row in rows if row["RANK"] == "superkingdom"}


def test_converter_keeps_viral_abundance_at_superkingdom(converter, viral_taxonomy, tmp_path):
    src = tmp_path / "viral.tsv"
    src.write_text(f"taxonomy_id\tcount\n{ECOLI}\t50\n{PHAGE_T4}\t50\n")
    out = tmp_path / "viral.bioboxes"
    converter.convert_taxpasta_to_bioboxes(input_file=src, output_file=out, sample_id="s1",
                                           ranks=converter.parse_ranks(converter.DEFAULT_RANKS),
                                           taxdump=viral_taxonomy)
    _, rows = read_profile(out)
    assert superkingdoms(rows) == {2: 50.0, VIRUSES: 50.0}


def test_converter_maps_acellular_root_from_lineage_columns(converter, tmp_path):
    src = tmp_path / "lineage.tsv"
    src.write_text("taxonomy_id\tcount\tid_lineage\trank_lineage\tlineage\n"
                   f"{PHAGE_T4}\t10\t1;{VIRUSES};{PHAGE_T4}\tno rank;acellular root;species\t"
                   "root;Viruses;Escherichia phage T4\n")
    out = tmp_path / "lineage.bioboxes"
    converter.convert_taxpasta_to_bioboxes(input_file=src, output_file=out, sample_id="s1",
                                           ranks=converter.parse_ranks(converter.DEFAULT_RANKS),
                                           use_taxonomy=False)
    _, rows = read_profile(out)
    assert superkingdoms(rows) == {VIRUSES: 100.0}


def test_fixer_keeps_viral_abundance_at_superkingdom(fixer, viral_taxonomy, tmp_path):
    src = tmp_path / "truth.tsv"
    src.write_text(f"{ECOLI}\tspecies\t50\n{PHAGE_T4}\tspecies\t50\n")
    out = tmp_path / "gold.bioboxes"
    fixer.fix_gold_standard(src, out, "s", fixer.DEFAULT_RANKS, viral_taxonomy,
                            True, False, "NCBI", "0.9.1")
    _, rows = read_profile(out)
    assert superkingdoms(rows) == {2: 50.0, VIRUSES: 50.0}


@pytest.fixture
def gold_without_viruses(tmp_path):
    """Gold standard as written by fix_gold_standard.py --fill-higher-ranks 1.5.0: no superkingdom for viruses."""
    path = tmp_path / "gold_1.5.0.bioboxes"
    path.write_text("@SampleID:s\n@Version:0.9.1\n@Ranks:superkingdom|phylum|class|order|family|genus|species|strain\n"
                    "@TaxonomyID:NCBI\n@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n"
                    "2\tsuperkingdom\t2\tBacteria\t60\n"
                    f"{ECOLI}\tspecies\t2|1224|1236|91347|543|561|{ECOLI}\tB|P|G|E|E|E|E. coli\t60\n"
                    f"{PHAGE_T4}\tspecies\t||||||{PHAGE_T4}\t||||||Escherichia phage T4\t40\n")
    return path


def test_validator_names_the_option_that_adds_the_superkingdom_of_viruses(validator, gold_without_viruses):
    ok, errors, warnings, _ = validator.validate_bioboxes(gold_without_viruses)
    assert ok, errors  # legitimate for some taxa, so not an error
    found = [warning for warning in warnings if "empty first TAXPATH element" in warning]
    assert len(found) == 1
    assert "[s] 1 row(s)" in found[0] and str(PHAGE_T4) in found[0] and "--fill-higher-ranks" in found[0]


@pytest.mark.parametrize("fill, expected", [(True, {2: 60.0, VIRUSES: 40.0}), (False, {2: 60.0})])
def test_only_fill_higher_ranks_adds_the_superkingdom_of_viruses(fixer, validator, viral_taxonomy, gold_without_viruses,
                                                                 tmp_path, fill, expected):
    out = tmp_path / "gold.bioboxes"
    fixer.fix_gold_standard(gold_without_viruses, out, None, fixer.DEFAULT_RANKS, viral_taxonomy,
                            fill, False, "NCBI", "0.9.1")
    _, rows = read_profile(out)
    assert superkingdoms(rows) == expected
    _, _, warnings, _ = validator.validate_bioboxes(out)
    assert not any("empty first TAXPATH element" in warning for warning in warnings)
