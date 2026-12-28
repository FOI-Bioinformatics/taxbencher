#!/usr/bin/env python3
"""
NCBI-format taxonomy lookups shared by taxbencher's scripts.

Lineages are resolved with taxopy (the library taxpasta itself uses) from the
``nodes.dmp``/``names.dmp``/``merged.dmp`` files of an NCBI taxdump. A taxdump can be
given as an extracted directory or as an archive (``taxdump.tar.gz``, ``.tgz``, ``.tar``
or a dated ``taxdmp_YYYY-MM-DD.zip``); archives are extracted once.

Merged taxonomy IDs (``merged.dmp``) are translated to their current ID before the
lineage is built, so an outdated ID in a profile ends up on the same node as the
current ID in the gold standard. taxopy itself keeps the old ID as the leaf of the
lineage, which would make OPAL count the taxon as a false positive.

The rules that place a lineage on the CAMI ranks (``normalise_rank``,
``select_rank_nodes``) are defined here, so that predictions and gold standards are
treated alike.

Command line (used by the PREPARE_TAXDUMP module)::

    taxbencher_taxonomy.py extract taxdump.tar.gz taxdump/
    taxbencher_taxonomy.py download taxdump/
"""

import argparse
import contextlib
import http.client
import logging
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple, Union

__version__ = "1.1.0"

NCBI_TAXDUMP_URL = "https://ftp.ncbi.nlm.nih.gov/pub/taxonomy/taxdump.tar.gz"
DOWNLOAD_TIMEOUT = 60  # seconds without data

REQUIRED_DMP = ("nodes.dmp", "names.dmp")
OPTIONAL_DMP = ("merged.dmp",)

# Non-standard rank names that map onto CAMI ranks.
# NCBI (2025+) uses "domain" for Bacteria/Archaea/Eukaryota and "acellular root" for
# Viruses; older dumps use "superkingdom" for both.  "cellular root" and "kingdom"
# (e.g. Pseudomonadati) are deliberately NOT mapped: they are levels above and below
# superkingdom and would double count.
RANK_ALIASES = {
    "domain": "superkingdom",
    "acellular root": "superkingdom",
    "subspecies": "strain",
}

# Ranks that may hold strain-level entries below species in NCBI
BELOW_SPECIES_RANKS = {"strain", "subspecies", "no rank", "isolate", "serotype",
                       "serogroup", "biotype", "genotype", "pathogroup",
                       "forma specialis", "varietas", "forma", "clade"}

PathLike = Union[str, Path]


class Lineage:
    """Ordered lineage from the root to the taxon itself: lists of taxids, ranks, names."""

    __slots__ = ("taxids", "ranks", "names")

    def __init__(self, taxids: Sequence[int], ranks: Sequence[str], names: Sequence[str]):
        self.taxids = list(taxids)
        self.ranks = list(ranks)
        self.names = list(names)


def normalise_rank(rank: str) -> str:
    rank = (rank or "").strip().lower()
    return RANK_ALIASES.get(rank, rank)


def select_rank_nodes(lineage: Lineage, ranks: List[str]) -> Dict[str, Tuple[int, str]]:
    """
    Pick, for every requested rank, the single lineage node representing it.

    Returns mapping rank -> (taxid, name).  For ``strain`` the deepest node
    below the species node is used when no node carries an explicit
    strain/subspecies rank (CAMI convention for NCBI "no rank" strains).
    """
    selected: Dict[str, Tuple[int, str]] = {}
    species_index = None
    for idx, (tid, rank, name) in enumerate(zip(lineage.taxids, lineage.ranks, lineage.names)):
        nrank = normalise_rank(rank)
        if nrank in ranks and nrank not in selected:
            selected[nrank] = (tid, name)
        if nrank == "species":
            species_index = idx

    if "strain" in ranks and "strain" not in selected and species_index is not None:
        # deepest node below species whose rank is a strain-like rank
        for idx in range(len(lineage.taxids) - 1, species_index, -1):
            if normalise_rank(lineage.ranks[idx]) in BELOW_SPECIES_RANKS:
                selected["strain"] = (lineage.taxids[idx], lineage.names[idx])
                break
    return selected


def extract_taxdump(archive: PathLike, dest: PathLike) -> Path:
    """Extract nodes.dmp, names.dmp and (if present) merged.dmp from a taxdump archive.

    Members are matched by file name, so archives with a top-level directory work too.
    A missing merged.dmp is written as an empty file. Returns the destination directory.
    """
    archive, dest = Path(archive), Path(dest)
    if not archive.is_file():
        raise FileNotFoundError(f"taxdump archive not found: {archive}")
    dest.mkdir(parents=True, exist_ok=True)
    wanted = set(REQUIRED_DMP + OPTIONAL_DMP)
    found = set()
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                name = Path(member.filename).name
                if member.is_dir() or name not in wanted or name in found:
                    continue
                with zf.open(member) as src, open(dest / name, "wb") as out:
                    shutil.copyfileobj(src, out)
                found.add(name)
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tf:
            for member in tf:
                name = Path(member.name).name
                if not member.isfile() or name not in wanted or name in found:
                    continue
                src = tf.extractfile(member)
                with src, open(dest / name, "wb") as out:
                    shutil.copyfileobj(src, out)
                found.add(name)
    else:
        raise ValueError(f"{archive} is neither a tar nor a zip archive")
    missing = [name for name in REQUIRED_DMP if name not in found]
    if missing:
        raise ValueError(f"{archive} does not contain {', '.join(missing)}")
    for name in OPTIONAL_DMP:
        if name not in found:
            (dest / name).touch()
    return dest


def download_taxdump(dest: PathLike) -> Path:
    """Download the current NCBI taxdump and extract it to ``dest``; the archive is not kept."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        archive = Path(tmp) / "taxdump.tar.gz"
        logging.info(f"Downloading {NCBI_TAXDUMP_URL}")
        try:
            with urllib.request.urlopen(NCBI_TAXDUMP_URL, timeout=DOWNLOAD_TIMEOUT) as response, \
                    open(archive, "wb") as out:
                shutil.copyfileobj(response, out)
                expected = response.headers.get("Content-Length")
                received = out.tell()
            if expected is not None and received != int(expected):
                raise ValueError(f"incomplete transfer: {received} of {expected} bytes")
            return extract_taxdump(archive, dest)
        except (OSError, ValueError, EOFError, http.client.HTTPException, tarfile.TarError, zlib.error) as exc:
            raise RuntimeError(
                f"could not download {NCBI_TAXDUMP_URL} ({exc}); download it separately and pass it with --taxdump"
            ) from exc


@contextlib.contextmanager
def taxdump_dir(taxdump: PathLike) -> Iterator[Path]:
    """Directory holding the .dmp files: the path itself, or a temporary one for an archive."""
    taxdump = Path(taxdump)
    if taxdump.is_dir():
        missing = [name for name in REQUIRED_DMP if not (taxdump / name).is_file()]
        if missing:
            raise FileNotFoundError(f"taxdump directory {taxdump} lacks {', '.join(missing)}")
        yield taxdump
        return
    with tempfile.TemporaryDirectory(prefix="taxdump_") as tmp:
        logging.info(f"Extracting {taxdump}")
        yield extract_taxdump(taxdump, tmp)


class TaxonomyResolver:
    """Resolve taxonomy IDs to root-first lineages with taxopy."""

    def __init__(self, taxdump: Optional[PathLike] = None, workdir: Optional[PathLike] = None):
        try:
            import taxopy  # noqa: WPS433
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise RuntimeError(
                "taxopy is required for taxonomy lookups (conda install -c bioconda taxopy)"
            ) from exc
        self._taxopy = taxopy
        if taxdump is None:
            target = Path(workdir or Path.cwd()) / "taxdump_download"
            logging.warning(
                "No taxdump given: downloading the current NCBI taxonomy to %s. "
                "Results then depend on the download date; pass --taxdump for reproducible runs.",
                target,
            )
            self._db = taxopy.TaxDb(taxdb_dir=str(target), keep_files=True)
        else:
            # taxopy reads the files at once, so a temporary directory is no longer needed afterwards
            with taxdump_dir(taxdump) as directory:
                merged = directory / "merged.dmp"
                logging.info(f"Loading NCBI taxonomy from {taxdump}")
                self._db = taxopy.TaxDb(
                    nodes_dmp=str(directory / "nodes.dmp"),
                    names_dmp=str(directory / "names.dmp"),
                    merged_dmp=str(merged) if merged.is_file() and merged.stat().st_size else None,
                    keep_files=True,
                )
        self._merged: Dict[int, int] = dict(getattr(self._db, "oldtaxid2newtaxid", None) or {})
        self._cache: Dict[int, Optional[Lineage]] = {}

    def current_taxid(self, taxid: int) -> int:
        """Translate a merged (outdated) taxonomy ID to its current ID."""
        return self._merged.get(taxid, taxid)

    def resolve(self, taxid: int) -> Optional[Lineage]:
        """Lineage of ``taxid`` (root first), or None for unknown or deleted IDs."""
        if taxid in self._cache:
            return self._cache[taxid]
        current = self.current_taxid(taxid)
        if current != taxid:
            logging.info(f"taxid {taxid} was merged into {current}; using {current}")
        try:
            taxon = self._taxopy.Taxon(current, self._db)
        except self._taxopy.exceptions.TaxidError as exc:
            logging.debug(f"taxid {taxid} not found in taxonomy: {exc}")
            self._cache[taxid] = None
            return None
        # taxopy lineages run from the taxon to the root
        lineage = Lineage(
            list(reversed(taxon.taxid_lineage)),
            list(reversed(taxon.rank_lineage)),
            list(reversed(taxon.name_lineage)),
        )
        self._cache[taxid] = lineage
        return lineage


def _format_lineage(lineage: Lineage) -> List[str]:
    return [f"{t}:{r}:{n}" for t, r, n in zip(lineage.taxids, lineage.ranks, lineage.names)]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="taxbencher taxonomy helpers")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    extract = sub.add_parser("extract", help="Extract nodes/names/merged.dmp from a taxdump archive")
    extract.add_argument("archive", type=Path, help="taxdump.tar.gz, .tgz, .tar or taxdmp_*.zip")
    extract.add_argument("outdir", type=Path, help="Directory to write the .dmp files to")
    download = sub.add_parser("download", help="Download and extract the current NCBI taxdump")
    download.add_argument("outdir", type=Path, help="Directory to write the .dmp files to")
    lookup = sub.add_parser("lineage", help="Print the lineage of taxonomy IDs")
    lookup.add_argument("taxdump", type=Path, help="Extracted taxdump directory or archive")
    lookup.add_argument("taxids", type=int, nargs="+")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")

    try:
        if args.command in ("extract", "download"):
            directory = (extract_taxdump(args.archive, args.outdir) if args.command == "extract"
                         else download_taxdump(args.outdir))
            print(f"Extracted {', '.join(sorted(p.name for p in directory.glob('*.dmp')))} to {directory}")
        else:
            resolver = TaxonomyResolver(args.taxdump)
            for taxid in args.taxids:
                lineage = resolver.resolve(taxid)
                print(f"{taxid}\t" + ("NA" if lineage is None else " > ".join(_format_lineage(lineage))))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
