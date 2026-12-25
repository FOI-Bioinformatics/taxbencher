#!/usr/bin/env python3
"""
Convert a taxpasta standardised profile to the CAMI profiling (Bioboxes) format.

The CAMI profiling format used by OPAL describes, for every taxonomic rank
listed in the ``@Ranks`` header, the relative abundance of each taxon at that
rank.  Abundances within one rank therefore sum to (at most) 100 %.

taxpasta profiles contain one ``count`` per taxonomy ID; in a table with one
column per sample, ``--count-column`` names the column to use.  Depending on the
profiler these counts have different semantics, which this script handles via
``--abundance-mode``:

* ``direct`` (default; Kraken2, Centrifuge, Kaiju, KrakenUniq, Bracken, ganon,
  KMCP, DIAMOND, MEGAN6, mOTUs): the count is the number of reads assigned
  *directly* to that taxon.  Clade abundances are obtained by summing the
  counts of a taxon and all of its descendants.
* ``clade`` (MetaPhlAn): the value already is the cumulative clade abundance
  of the taxon (MetaPhlAn reports every level of the lineage), so values are
  used as-is and must not be summed again.

Percentages are expressed relative to all *classified* reads (taxonomy ID 0 is
treated as unclassified and excluded from the denominator unless
``--include-unclassified`` is given).

Lineage information is taken from

* the NCBI taxonomy via taxopy, if a local taxdump is given (``--taxdump``: an
  extracted directory or a ``taxdump.tar.gz``/``taxdmp_*.zip`` archive,
  recommended for reproducibility). Merged taxonomy IDs are translated to their
  current ID. This also applies to profiles with lineage columns, so that all
  profiles and the gold standard refer to one taxonomy; the columns are then used
  only for IDs that are absent from the taxdump;
* taxpasta lineage columns (``id_lineage`` and ``rank_lineage``, optionally
  ``lineage``), without a taxdump, with ``--no-taxonomy`` and for taxonomies other
  than NCBI. They are produced with
  ``taxpasta standardise --add-id-lineage --add-rank-lineage --add-lineage``;
* a copy of the current NCBI taxdump downloaded at run time, if neither is given.

TAXPATH/TAXPATHSN are restricted to the ranks in ``@Ranks`` (empty fields for
ranks missing from a lineage), which is what OPAL expects for its tree based
metrics.

Conversion quality (``--qc-output``) is a table with one row and the columns ``label``,
``classified``, ``unclassified_pct``, ``unresolved_pct`` and ``above_rank_pct``. The last four
are percentages of the total input, including unclassified, and add up to 100:

* ``classified``: abundance placed at one or more of the reported ranks, i.e. used in the profile
  (before ``--min-percentage``);
* ``unclassified_pct``: abundance in taxonomy ID 0;
* ``unresolved_pct``: abundance on taxonomy IDs without a lineage, which is missing from the profile;
* ``above_rank_pct``: abundance on resolved taxa that cannot be placed at a reported rank, because
  they are above the highest one (e.g. root or "cellular organisms").

In ``direct`` mode the counts are disjoint: the total is the sum of all counts, and each count belongs to
one of the four. In ``clade`` mode a value includes those of its listed descendants, so rows are not
summed. Only taxa without a listed ancestor count, and an unresolved taxon counts only as far as its
abundance is not part of a taxon in the profile (otherwise it is missing at the lower ranks only). This is
known if the profile has an ``id_lineage`` column. Otherwise it is estimated (``free_part`` and
``estimate_outside``), usually as a lower bound, and the log gives the possible range. This part is also
included in the denominator of the profile, as in ``direct`` mode.

The conversion fails if ``unresolved_pct`` exceeds ``--max-unresolved-pct``.

Author: taxbencher pipeline
"""

import argparse
import csv
import gzip
import logging
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

import pandas as pd

# shared taxonomy helpers live next to this script in bin/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxbencher_taxonomy import (  # noqa: E402
    BELOW_SPECIES_RANKS,
    Lineage,
    TaxonomyResolver,
    normalise_rank,
    select_rank_nodes,
)

__version__ = "2.2.0"

DEFAULT_RANKS = "superkingdom|phylum|class|order|family|genus|species|strain"

UNCLASSIFIED_TAXID = 0
# taxpasta stores MetaPhlAn relative abundances as percent x 1e6, so 100 % == 1e8.
CLADE_MODE_TOTAL = 100 * 1_000_000
CLADE_MODE_TOLERANCE = 1e-4  # relative; allows for rounding of the reported values
DEFAULT_MAX_UNRESOLVED_PCT = 50.0
DEFAULT_COUNT_COLUMN = "count"
LINEAGE_COLUMNS = ("id_lineage", "rank_lineage", "lineage")
# columns of taxpasta tables that do not hold counts; keep in step with inspectProfile() in workflows/taxbencher.nf
ANNOTATION_COLUMNS = ("taxonomy_id", "name", "rank", *LINEAGE_COLUMNS)
BLANKS = "".join(map(chr, range(33)))  # the characters removed by trim() in Groovy
QC_COLUMNS = ("label", "classified", "unclassified_pct", "unresolved_pct", "above_rank_pct")


def format_percentage(pct: float) -> str:
    """Six decimals like before, but never round a non-zero abundance to 0 (OPAL drops 0.0 rows)."""
    text = f"{pct:.6f}"
    if pct > 0 and float(text) == 0.0:
        text = f"{pct:.6e}"
    return text


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


class LineageColumnResolver:
    """Resolve lineages from taxpasta ``id_lineage``/``rank_lineage``/``lineage`` columns."""

    SEP = ";"

    def __init__(self, df: pd.DataFrame):
        self._cache: Dict[int, Optional[Lineage]] = {}
        has_names = "lineage" in df.columns
        for _, row in df.iterrows():
            try:
                taxid = int(row["taxonomy_id"])
            except (TypeError, ValueError):
                continue
            ids = str(row["id_lineage"]) if pd.notna(row["id_lineage"]) else ""
            ranks = str(row["rank_lineage"]) if pd.notna(row["rank_lineage"]) else ""
            if not ids or not ranks:
                self._cache[taxid] = None
                continue
            id_list = [int(x) for x in ids.split(self.SEP) if x != ""]
            rank_list = ranks.split(self.SEP)
            if has_names and pd.notna(row["lineage"]):
                name_list = str(row["lineage"]).split(self.SEP)
            else:
                name_list = [f"taxid_{t}" for t in id_list]
            if not (len(id_list) == len(rank_list) == len(name_list)):
                logging.warning(f"Inconsistent lineage columns for taxid {taxid}; ignoring entry")
                self._cache[taxid] = None
                continue
            self._cache[taxid] = Lineage(id_list, rank_list, name_list)

    def resolve(self, taxid: int) -> Optional[Lineage]:
        return self._cache.get(taxid)

    @staticmethod
    def available(df: pd.DataFrame) -> bool:
        return {"id_lineage", "rank_lineage"}.issubset(df.columns)


class TaxdumpFirstResolver:
    """Resolve lineages from a taxdump, and from the lineage columns for IDs absent from it."""

    def __init__(self, taxonomy: TaxonomyResolver, columns: LineageColumnResolver):
        self._taxonomy = taxonomy
        self._columns = columns
        self.from_columns: List[int] = []

    def resolve(self, taxid: int) -> Optional[Lineage]:
        lineage = self._taxonomy.resolve(taxid)
        if lineage is not None:
            return lineage
        lineage = self._columns.resolve(taxid)
        if lineage is None:
            return None
        self.from_columns.append(taxid)
        return Lineage([self._taxonomy.current_taxid(t) for t in lineage.taxids], lineage.ranks, lineage.names)


def column_name(text: str) -> str:
    """Column name without byte order mark, surrounding blanks and quotes, as columnName() in workflows/taxbencher.nf."""
    return re.sub(r'^"|"$', "", text.replace("\ufeff", "").strip(BLANKS)).strip(BLANKS)


def find_column(names: List[str], wanted: str, input_file: Path) -> Optional[int]:
    """Position of a column. An exact match is preferred to one that differs in upper and lower case."""
    for key in (str, str.lower):
        matches = [i for i, name in enumerate(names) if key(name) == key(wanted)]
        if len(matches) > 1:
            logging.error(f"{input_file} has more than one column '{wanted}'")
            sys.exit(1)
        if matches:
            return matches[0]
    return None


def select_columns(names: List[str], count_column: str, input_file: Path) -> Dict[int, str]:
    """Columns to read as position -> name used in this script. The selected count column is named ``count``."""
    taxonomy_id = find_column(names, "taxonomy_id", input_file)
    # an annotation cannot be selected as the counts of a sample
    samples = ["" if name.lower() in ANNOTATION_COLUMNS else name for name in names]
    count = find_column(samples, count_column, input_file)
    if taxonomy_id is None:
        missing = "taxonomy_id" if count is not None else f"{count_column}, taxonomy_id"
        logging.error(
            f"Input file must contain 'taxonomy_id' and '{count_column}' columns "
            f"(missing: {missing}; found: {', '.join(names)})"
        )
        sys.exit(1)
    if count is None:
        message = (f"{input_file} has no count column '{count_column}' "
                   f"(count columns: {', '.join(name for name in samples if name) or 'none'})")
        if count_column == DEFAULT_COUNT_COLUMN:
            message += (". If it has one column per sample, name the column of the sample in the samplesheet column "
                        "count_column (script option --count-column)")
        logging.error(message)
        sys.exit(1)

    columns = {taxonomy_id: "taxonomy_id", count: "count"}
    optional = list(LINEAGE_COLUMNS)
    if names[count].lower() == DEFAULT_COUNT_COLUMN:
        optional.append("sample")  # 'taxpasta merge --output-format long'
    for name in optional:
        position = find_column(names, name, input_file)
        if position is not None:
            columns[position] = name
    return columns


def read_header(input_file: Path) -> List[str]:
    """
    Column names, after a check that every row has the cells that the header announces.

    pandas ignores surplus cells when only some columns are read, and fills up short rows. A name with an additional
    tab, or a lost cell, would then move a value to another column. Empty cells at the end of a row are harmless,
    and so are missing ones that belong to annotation columns.
    """
    is_gzipped = input_file.name.lower().endswith(".gz")
    names: List[str] = []
    with (gzip.open if is_gzipped else open)(input_file, "rt", encoding="utf-8-sig", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t")
        for row in rows:
            if len(row) <= 1 and not "".join(row).strip():
                continue  # empty line
            if not names:
                names = [column_name(name) for name in row]
                continue
            problem = ""
            if any(cell.strip() for cell in row[len(names):]):
                problem = f"has {len(row)} fields, but the header has {len(names)} columns"
            elif len(row) < len(names):
                lost = [name for name in names[len(row):] if name and name.lower() not in ANNOTATION_COLUMNS[1:]]
                if lost:
                    problem = f"has no cell for column '{lost[0]}'"
            if problem:
                logging.error(f"Line {rows.line_num} of {input_file} {problem}. Values may be in the wrong column, e.g. "
                              f"because of an additional or a missing tab; correct the file")
                sys.exit(1)
    if not names:
        raise pd.errors.EmptyDataError
    return names


def read_profile(input_file: Path, count_column: str = DEFAULT_COUNT_COLUMN) -> pd.DataFrame:
    """
    Rows with a count other than zero, with the columns taxonomy_id, count and, if present, the lineage columns.

    In a table of several samples, zero or empty cells stand for taxa found only in the other samples.
    """
    try:
        columns = select_columns(read_header(input_file), count_column, input_file)
        # index_col=False: a tab at the end of the rows must not shift the columns
        df = pd.read_csv(input_file, sep="\t", usecols=sorted(columns), index_col=False, dtype=str)
        df.columns = [columns[position] for position in sorted(columns)]
    except pd.errors.EmptyDataError:
        logging.error(f"Input file is empty: {input_file}")
        sys.exit(1)
    except Exception as exc:
        logging.error(f"Error reading input file: {exc}")
        sys.exit(1)
    if "sample" in df.columns:
        if df["sample"].nunique(dropna=True) > 1:
            logging.error(
                f"{input_file} holds {df['sample'].nunique()} samples (a 'taxpasta merge --output-format long' "
                f"table?); use the wide format and name the column of the sample (samplesheet column count_column, "
                f"script option --count-column), or provide one file per sample"
            )
            sys.exit(1)
        df = df.drop(columns="sample")

    counts = pd.to_numeric(df["count"], errors="coerce")
    invalid = df.loc[counts.isna() & df["count"].notna(), "count"]
    if len(invalid):
        logging.warning(f"Skipping {len(invalid)} rows whose value in column '{count_column}' is not a number: "
                        f"{', '.join(repr(value) for value in invalid[:5])}{', ...' if len(invalid) > 5 else ''}")
    df["count"] = counts
    df = df.dropna(subset=["taxonomy_id", "count"])
    df = df[df["count"] != 0].copy()
    df["taxonomy_id"] = pd.to_numeric(df["taxonomy_id"], errors="coerce")
    bad = df["taxonomy_id"].isna().sum()
    if bad:
        logging.warning(f"Skipping {bad} rows with non-integer taxonomy_id")
    df = df.dropna(subset=["taxonomy_id"])
    df["taxonomy_id"] = df["taxonomy_id"].astype(int)
    negative = (df["count"] < 0).sum()
    if negative:
        logging.warning(f"Skipping {negative} rows with negative counts")
    df = df[df["count"] >= 0]
    return df


def listed_ancestors(df: pd.DataFrame) -> Dict[int, Set[int]]:
    """Ancestors of each taxon according to the ``id_lineage`` column, where it can be read."""
    ancestors: Dict[int, Set[int]] = {}
    if "id_lineage" not in df.columns:
        return ancestors
    for taxid, value in zip(df["taxonomy_id"], df["id_lineage"]):
        try:
            lineage = {int(x) for x in str(value).split(LineageColumnResolver.SEP) if x != ""}
        except ValueError:  # e.g. a missing value
            continue
        if lineage:
            ancestors[int(taxid)] = lineage - {int(taxid)}
    return ancestors


def outermost_sum(values: Dict[int, Tuple[float, List[int]]]) -> float:
    """Sum of cumulative values, given as taxid -> (value, lineage), without those of nested taxa."""
    return sum(value for taxid, (value, lineage) in values.items()
               if not any(other != taxid and other in values for other in lineage))


def drop_merged_descendants(
    resolved: List[Tuple[int, float, Lineage]], ancestors: Dict[int, Set[int]]
) -> Tuple[List[Tuple[int, float, Lineage]], List[Tuple[int, int, int]]]:
    """
    Clade mode: count a taxon once if NCBI has merged it into its own, also listed, ancestor.

    Rows with the same current ID are summed later, which is right for merged siblings. The value
    of an ancestor already includes the merged descendant, whose row is dropped. Returns the
    remaining rows, and (taxid, taxid, current taxid) for pairs whose relation is not known.
    """
    groups: Dict[int, List[int]] = defaultdict(list)
    for taxid, _, lineage in resolved:
        groups[lineage.taxids[-1]].append(taxid)
    dropped: Set[int] = set()
    unknown: List[Tuple[int, int, int]] = []
    for current, members in groups.items():
        for i, first in enumerate(members):
            for second in members[i + 1:]:
                if second in ancestors.get(first, ()):
                    dropped.add(first)
                elif first in ancestors.get(second, ()):
                    dropped.add(second)
                elif first not in ancestors or second not in ancestors:
                    unknown.append((first, second, current))
    return [row for row in resolved if row[0] not in dropped], unknown


def known_outside(unresolved: Dict[int, float], placed: Dict[int, Tuple[float, List[int]]],
                  placed_ids: Set[int], ancestors: Dict[int, Set[int]]) -> float:
    """Clade mode: abundance outside the placed taxa of unresolved taxa with a known ``id_lineage``."""
    outside = 0.0
    for taxid, value in unresolved.items():
        if taxid not in ancestors or ancestors[taxid] & (placed_ids | set(unresolved)):
            continue  # position not known, or part of a listed taxon
        inside = {t: entry for t, entry in placed.items() if taxid in ancestors.get(t, ())}
        outside += max(0.0, value - outermost_sum(inside))
    return outside


def free_part(placed_top: float, above_ranks: float, unclassified: float, unresolved_sum: float) -> Tuple[float, float, float]:
    """
    Clade mode: part of the total that neither the placed taxa nor taxid 0 account for, the part that the
    placed taxa alone leave, and the tolerance for comparisons with them.

    The total is 1e8 for MetaPhlAn profiles. A taxid 0 larger than what the placed taxa leave also holds
    rows without a taxonomy ID and carries no information, so it is ignored. If all values together do not
    reach 1e8, the scale is a different one and the total is known only from taxa above the
    reported ranks (``above_ranks``, e.g. root); without them the free part is unlimited.
    """
    tolerance = CLADE_MODE_TOTAL * CLADE_MODE_TOLERANCE
    known = placed_top + above_ranks + unclassified
    if placed_top <= CLADE_MODE_TOTAL + tolerance and known + unresolved_sum >= CLADE_MODE_TOTAL - tolerance:
        remainder = max(0.0, CLADE_MODE_TOTAL - placed_top)
        if unclassified > remainder + tolerance:
            return remainder, remainder, tolerance
        return max(0.0, remainder - unclassified), remainder, tolerance
    room = above_ranks if above_ranks > 0 else float("inf")
    return room, room, known * CLADE_MODE_TOLERANCE


def estimate_outside(values: List[float], free: float, room: float, tolerance: float, placed_max: float,
                     orphans: float) -> float:
    """
    Clade mode: estimated abundance outside the placed taxa of unresolved taxa with unknown ancestors.

    It is the free part, if the values explain it: their sum, or their sum with equal values (a taxon and
    its only child) counted once, equals it. Otherwise it is a lower bound: a value larger than every
    placed taxon cannot be part of one, but may include placed taxa whose top level is not listed
    (``orphans``). This holds whatever taxid 0 contains, so it is limited only by what the placed taxa
    leave (``room``).
    """
    if not values:
        return 0.0
    if free > tolerance and any(abs(total - free) <= tolerance for total in (sum(values), sum(set(values)))):
        return free
    lower = max(0.0, max(values) - orphans) if max(values) > placed_max else 0.0
    return min(lower, room)


def format_share(pct: float, limit: float) -> str:
    """One decimal, or more if the share is small or would look like the limit."""
    return f"{pct:.1f}" if pct >= 1 and round(pct, 1) > limit else f"{pct:.6g}"


def format_taxids(taxids: Iterable[int], shown: int = 10) -> str:
    taxids = list(taxids)
    more = f" (+{len(taxids) - shown} more)" if len(taxids) > shown else ""
    return ", ".join(str(t) for t in taxids[:shown]) + more


def convert_taxpasta_to_bioboxes(
    input_file: Path,
    output_file: Path,
    sample_id: str,
    ranks: List[str],
    taxonomy_db: str = "NCBI",
    version: str = "0.9.1",
    abundance_mode: str = "direct",
    include_unclassified: bool = False,
    use_taxonomy: bool = True,
    taxdump: Optional[Path] = None,
    allow_empty: bool = False,
    min_percentage: float = 0.0,
    max_unresolved_pct: float = DEFAULT_MAX_UNRESOLVED_PCT,
    qc_file: Optional[Path] = None,
    label: Optional[str] = None,
    count_column: str = DEFAULT_COUNT_COLUMN,
) -> int:
    """Convert and write the Bioboxes file (and the QC table). Returns the number of rows written."""
    logging.info(f"Reading taxpasta file: {input_file}")
    df = read_profile(input_file, count_column)
    if df.empty and not allow_empty:
        raise RuntimeError(f"column '{count_column}' of {input_file} has no taxonomy ID with a count above zero, so "
                           f"the output would be an empty profile")

    # Collapse duplicated taxonomy IDs (should not happen in taxpasta output)
    if df["taxonomy_id"].duplicated().any():
        dups = int(df["taxonomy_id"].duplicated().sum())
        logging.warning(f"Summing counts of {dups} duplicated taxonomy_id rows")
        agg = df.groupby("taxonomy_id", as_index=False)["count"].sum()
        df = df.drop(columns=["count"]).drop_duplicates("taxonomy_id").merge(agg, on="taxonomy_id")

    # Choose taxonomy source
    if LineageColumnResolver.available(df):
        resolver = LineageColumnResolver(df)
        if taxdump is not None and use_taxonomy and taxonomy_db.upper() == "NCBI":
            logging.info("Using the taxdump for taxonomy, and lineage columns for IDs absent from it")
            resolver = TaxdumpFirstResolver(TaxonomyResolver(taxdump=taxdump), resolver)
        else:
            logging.info("Using lineage columns from taxpasta output for taxonomy")
    else:
        if taxonomy_db.upper() != "NCBI":
            raise RuntimeError(
                f"taxonomy_db={taxonomy_db!r} requires taxpasta lineage columns "
                "(id_lineage/rank_lineage); only NCBI can be resolved from a taxdump"
            )
        if not use_taxonomy:
            raise RuntimeError(
                "No lineage columns in input and taxonomy lookups disabled (--no-taxonomy); "
                "cannot build a CAMI profile without taxonomy information"
            )
        resolver = TaxonomyResolver(taxdump=taxdump)

    unclassified = float(df.loc[df["taxonomy_id"] == UNCLASSIFIED_TAXID, "count"].sum())
    classified_df = df[(df["taxonomy_id"] != UNCLASSIFIED_TAXID) & (df["count"] > 0)]
    total_classified = float(classified_df["count"].sum())

    # rank -> taxid -> (abundance, name, taxpath, taxpathsn)
    abundance: Dict[str, Dict[int, float]] = defaultdict(lambda: defaultdict(float))
    node_info: Dict[Tuple[str, int], Tuple[str, str, str]] = {}
    above_rank_count = 0.0
    top_level_total = 0.0  # clade mode: nodes at the highest reported rank of their lineage
    # clade mode: current taxid -> (value, lineage taxids), for all resolved taxa and for those placed
    # at a reported rank
    resolved_values: Dict[int, Tuple[float, List[int]]] = {}
    placed_values: Dict[int, Tuple[float, List[int]]] = {}
    # clade mode, strain rank: selected strain node -> {member taxid: (value, lineage taxids)}
    strain_members: Dict[int, Dict[int, Tuple[float, List[int]]]] = defaultdict(dict)
    ignored_ranks: Dict[str, int] = defaultdict(int)

    resolved: List[Tuple[int, float, Lineage]] = []
    unresolved: Dict[int, float] = {}
    for taxid, count in zip(classified_df["taxonomy_id"], classified_df["count"]):
        lineage = resolver.resolve(int(taxid))
        if lineage is None:
            unresolved[int(taxid)] = float(count)
        else:
            resolved.append((int(taxid), float(count), lineage))

    ancestors = listed_ancestors(classified_df)
    merged_unknown: List[Tuple[int, int, int]] = []
    if abundance_mode == "clade":
        resolved, merged_unknown = drop_merged_descendants(resolved, ancestors)
        for first, second, current in merged_unknown:
            logging.warning(
                f"clade mode: taxonomy IDs {first} and {second} are one taxon ({current}) in the taxonomy and their "
                f"values were summed. If one was an ancestor of the other, its abundance is counted twice; "
                f"an id_lineage column in the profile would show this"
            )

    for _, count, lineage in resolved:
        selected = select_rank_nodes(lineage, ranks)

        def path_for(rank: str, selected: Dict[str, Tuple[int, str]] = selected) -> Tuple[str, str]:
            idx = ranks.index(rank)
            ids, names = [], []
            for r in ranks[: idx + 1]:
                if r in selected:
                    ids.append(str(selected[r][0]))
                    names.append(selected[r][1])
                else:
                    ids.append("")
                    names.append("")
            return "|".join(ids), "|".join(names)

        if abundance_mode == "direct":
            if not selected:
                above_rank_count += count  # e.g. root / cellular organisms
            for rank, (node_taxid, node_name) in selected.items():
                abundance[rank][node_taxid] += count
                if (rank, node_taxid) not in node_info:
                    node_info[(rank, node_taxid)] = (node_name, *path_for(rank))
        else:  # clade mode: use the taxon's own value only
            own_rank = normalise_rank(lineage.ranks[-1])
            own_taxid = lineage.taxids[-1]
            entry = (resolved_values.get(own_taxid, (0.0, []))[0] + count, lineage.taxids)
            resolved_values[own_taxid] = entry
            strain_node = selected.get("strain")
            below_strain_node = (
                strain_node is not None
                and own_taxid != strain_node[0]
                and strain_node[0] in lineage.taxids[:-1]
                and own_rank in BELOW_SPECIES_RANKS
            )
            if strain_node is not None and (own_taxid == strain_node[0] or below_strain_node):
                # Strain rank holds one node per lineage (the highest strain-like node below
                # the species, as in direct mode and in fix_gold_standard.py). Deeper strain-like
                # nodes are collected and resolved after the loop, so they are neither written
                # with their ancestor's TAXPATH nor counted twice.
                # (an outdated and a current ID of one taxon are summed, as at the other ranks)
                strain_members[strain_node[0]][own_taxid] = placed_values[own_taxid] = entry
                node_info[("strain", strain_node[0])] = (strain_node[1], *path_for("strain"))
                continue
            if own_rank not in ranks or own_rank not in selected:
                ignored_ranks[own_rank or "none"] += 1
                continue
            placed_values[own_taxid] = entry
            rank_idx = ranks.index(own_rank)
            if not any(r in selected for r in ranks[:rank_idx]):
                top_level_total += count
            abundance[own_rank][own_taxid] += count
            node_info[(own_rank, own_taxid)] = (selected[own_rank][1], *path_for(own_rank))

    # clade mode, strain rank: the node's own (cumulative) value when it is listed, otherwise the
    # sum of its top-most listed strain-like descendants (nested ones are already included in those)
    for strain_taxid, members in strain_members.items():
        abundance["strain"][strain_taxid] = outermost_sum(members)

    unresolved_note = ""
    if abundance_mode == "direct":
        unresolved_count = sum(unresolved.values())
        denominator = total_classified + (unclassified if include_unclassified else 0.0)
        used = total_classified - unresolved_count - above_rank_count
        unclassified_used = unclassified
    else:
        used = outermost_sum(placed_values)  # the resolved part of the denominator
        above_ranks = max(0.0, outermost_sum(resolved_values) - used)
        placed_ids = set(placed_values) | {t for t, _, lineage in resolved if lineage.taxids[-1] in placed_values}
        known = known_outside(unresolved, placed_values, placed_ids, ancestors)
        unknown_values = [value for taxid, value in unresolved.items() if taxid not in ancestors]
        free, room, tolerance = free_part(used, above_ranks, unclassified, sum(unresolved.values()))
        free, room = max(0.0, free - known), max(0.0, room - known)
        estimated = estimate_outside(
            unknown_values, free, room, tolerance,
            placed_max=max((value for value, _ in placed_values.values()), default=0.0),
            orphans=max(0.0, used - top_level_total),
        )
        unresolved_count = known + estimated
        # an estimate above the free part shows that taxid 0 holds abundance of unresolved taxa
        unresolved_upper = known + min(room if estimated > free else free, sum(unknown_values))

        def unclassified_part(outside: float) -> float:
            # taxpasta merges MetaPhlAn 4 rows it cannot map to a taxid (t__SGB...) into taxid 0
            # together with UNCLASSIFIED; on the MetaPhlAn scale (100 % == 1e8) the real
            # unclassified share is at most what the classified top level leaves free.
            if used > CLADE_MODE_TOTAL * (1 + 1e-9):
                return unclassified
            return min(unclassified, max(0.0, CLADE_MODE_TOTAL - used - outside))

        def outside_pct(outside: float) -> float:
            total = used + outside + unclassified_part(outside) + max(0.0, above_ranks - outside)
            return outside / total * 100.0 if total > 0 else 0.0

        above_rank_count = max(0.0, above_ranks - unresolved_count)
        unclassified_used = unclassified_part(unresolved_count)
        if unknown_values:
            unresolved_note = (
                "; this is an estimate, because it is not known whether they are part of other taxa in the profile"
            )
            if unresolved_upper > unresolved_count + tolerance:
                unresolved_note += (f"; possible range {outside_pct(unresolved_count):.2f} to "
                                    f"{outside_pct(unresolved_upper):.2f} %")
        elif unresolved:
            unresolved_note = "; not including those that are part of other taxa in the profile"
        if unclassified_used < unclassified:
            logging.info(
                f"clade mode: taxid 0 holds {unclassified:g}, more than the {unclassified_used:g} left "
                f"unclassified on the 100 % scale (taxpasta merges unmappable MetaPhlAn rows into taxid 0); "
                f"using {unclassified_used:g}"
            )
        denominator = used + unresolved_count + (unclassified_used if include_unclassified else 0.0)

    total_input = used + unclassified_used + unresolved_count + above_rank_count
    shares = {
        column: (value / total_input * 100.0 if total_input > 0 else 0.0)
        for column, value in zip(QC_COLUMNS[1:], (used, unclassified_used, unresolved_count, above_rank_count))
    }
    logging.info("Shares of the total input: " + ", ".join(f"{k}={v:.2f}%" for k, v in shares.items()))

    unresolved_taxa = sorted(unresolved, key=lambda t: (-unresolved[t], t))
    if unresolved_taxa:
        logging.warning(
            f"{len(unresolved_taxa)} taxonomy IDs not found in taxonomy and skipped "
            f"({shares['unresolved_pct']:.2f}% of the total input{unresolved_note}): {format_taxids(unresolved_taxa)}"
        )
    if isinstance(resolver, TaxdumpFirstResolver) and resolver.from_columns:
        absent = resolver.from_columns
        logging.warning(f"{len(absent)} taxonomy IDs not found in the taxdump; their lineage columns were used: "
                        f"{format_taxids(absent)}")
    if above_rank_count and abundance_mode == "direct":
        logging.info(
            f"{above_rank_count:g} counts assigned above the highest requested rank "
            f"(e.g. root) contribute to the denominator only"
        )
    if ignored_ranks:
        logging.info(f"clade mode: ignored entries with ranks outside @Ranks: {dict(ignored_ranks)}")
    if unclassified:
        logging.info(
            f"Unclassified (taxid 0) counts: {unclassified:g} "
            f"({'included in' if include_unclassified else 'excluded from'} denominator)"
        )

    # Assemble rows in @Ranks order, most abundant first within a rank
    rows = []
    for rank in ranks:
        for node_taxid, value in sorted(abundance[rank].items(), key=lambda kv: (-kv[1], kv[0])):
            pct = (value / denominator * 100.0) if denominator > 0 else 0.0
            if pct <= 0 or pct < min_percentage:
                continue
            name, taxpath, taxpathsn = node_info[(rank, node_taxid)]
            rows.append((node_taxid, rank, taxpath, taxpathsn, pct))

    # an empty profile that was asked for has no abundances that could mislead
    if shares["unresolved_pct"] > max_unresolved_pct and (rows or not allow_empty):
        raise RuntimeError(
            f"{format_share(shares['unresolved_pct'], max_unresolved_pct)} % of the total input is on taxonomy IDs that are "
            f"not in the taxonomy (limit: {max_unresolved_pct:g} %; other input: {shares['classified']:.4g} % classified, "
            f"{shares['unclassified_pct']:.4g} % unclassified, {shares['above_rank_pct']:.4g} % above the reported ranks), "
            f"e.g. {format_taxids(unresolved_taxa, 5)}. The likely cause is that the "
            f"profile was made with a different taxonomy version; use a matching taxdump (--taxdump), or raise the "
            f"limit with --max_unresolved_pct (script option --max-unresolved-pct)."
        )

    if not rows and not allow_empty:
        raise RuntimeError(
            "No taxa could be placed on the requested ranks; the output would be an empty profile. "
            "Check that the taxonomy database matches the profile (unresolved taxids above) "
            "or pass --allow-empty to write a header-only file."
        )

    rank_sums = defaultdict(float)
    for _, rank, _, _, pct in rows:
        rank_sums[rank] += pct
    logging.info("Per-rank abundance sums: " + ", ".join(f"{r}={rank_sums[r]:.2f}%" for r in ranks if r in rank_sums))
    too_high = {r: round(s, 3) for r, s in rank_sums.items() if s > 100.0 + 1e-3}
    if too_high:
        raise RuntimeError(
            f"Per-rank abundances exceed 100%: {too_high}. In '{abundance_mode}' mode this means the "
            f"input counts do not have the assumed semantics (clade mode expects cumulative clade values "
            f"as reported by MetaPhlAn; direct mode expects reads assigned directly to each taxon). "
            f"Re-run with the other --abundance-mode."
            + (f" Alternatively, values of merged taxonomy IDs were counted twice (see the warning above): "
               f"{'; '.join(f'{first} and {second}' for first, second, _ in merged_unknown[:5])}."
               if merged_unknown else "")
        )

    logging.info(f"Writing Bioboxes file: {output_file}")
    with open(output_file, "w") as handle:
        handle.write(f"@SampleID:{sample_id}\n")
        handle.write(f"@Version:{version}\n")
        handle.write(f"@Ranks:{'|'.join(ranks)}\n")
        handle.write(f"@TaxonomyID:{taxonomy_db}\n")
        handle.write("@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n")
        for node_taxid, rank, taxpath, taxpathsn, pct in rows:
            handle.write(f"{node_taxid}\t{rank}\t{taxpath}\t{taxpathsn}\t{format_percentage(pct)}\n")

    if qc_file is not None:
        with open(qc_file, "w") as handle:
            handle.write("\t".join(QC_COLUMNS) + "\n")
            handle.write("\t".join([label or sample_id] + [f"{shares[c]:.6g}" for c in QC_COLUMNS[1:]]) + "\n")

    logging.info(f"Successfully wrote {len(rows)} entries across {len(rank_sums)} ranks")
    return len(rows)


def parse_ranks(value: str) -> List[str]:
    sep = "|" if "|" in value else ","
    ranks = [normalise_rank(r) for r in value.split(sep) if r.strip()]
    if not ranks:
        raise argparse.ArgumentTypeError("At least one rank is required")
    if len(set(ranks)) != len(ranks):
        raise argparse.ArgumentTypeError(f"Duplicate ranks in {value!r}")
    return ranks


def parse_percentage(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        number = float("nan")
    if not 0 <= number <= 100:  # also false for nan
        raise argparse.ArgumentTypeError(f"{value!r} is not a number from 0 to 100")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a taxpasta standardised profile to CAMI Bioboxes profiling format",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Kraken2 profile (direct read counts), taxonomy from a pinned taxdump
  taxpasta_to_bioboxes.py -i kraken2.tsv -o kraken2.bioboxes -s sample_1 --taxdump taxdump.tar.gz

  # MetaPhlAn profile (clade-cumulative relative abundances)
  taxpasta_to_bioboxes.py -i metaphlan.tsv -o metaphlan.bioboxes -s sample_1 --abundance-mode clade

  # Table with one column per sample (taxpasta merge, nf-core/taxprofiler)
  taxpasta_to_bioboxes.py -i merged.tsv.gz --count-column sample_1 -o kraken2.bioboxes -s sample_1

  # Profile with taxpasta lineage columns (no taxonomy lookups needed)
  taxpasta standardise -p kraken2 --taxonomy taxdump_dir --add-id-lineage --add-rank-lineage --add-lineage ...
  taxpasta_to_bioboxes.py -i kraken2_lineage.tsv -o kraken2.bioboxes -s sample_1 --no-taxonomy
        """,
    )
    parser.add_argument("-i", "--input", type=Path, required=True, help="Input taxpasta TSV file, may be gzipped (.gz)")
    parser.add_argument("--count-column", type=str, default=DEFAULT_COUNT_COLUMN, metavar="NAME",
                        help="Column with the counts of the sample, for tables with one column per sample "
                             f"(taxpasta merge, nf-core/taxprofiler); default: {DEFAULT_COUNT_COLUMN}")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output Bioboxes file")
    parser.add_argument("-s", "--sample-id", type=str, required=True,
                        help="Sample identifier (must match the gold standard @SampleID)")
    parser.add_argument("-r", "--ranks", type=parse_ranks, default=parse_ranks(DEFAULT_RANKS),
                        help=f"Taxonomic ranks, pipe- or comma-separated (default: {DEFAULT_RANKS})")
    parser.add_argument("-d", "--taxonomy-db", type=str, default="NCBI",
                        help="Taxonomy database name written to @TaxonomyID (default: NCBI)")
    parser.add_argument("--version-bioboxes", type=str, default="0.9.1",
                        help="Bioboxes format version (default: 0.9.1)")
    parser.add_argument("--abundance-mode", choices=["direct", "clade"], default="direct",
                        help="'direct': counts are reads assigned directly to the taxon and are summed "
                             "over descendants (Kraken2, Centrifuge, ...); 'clade': values are already "
                             "cumulative clade abundances (MetaPhlAn). Default: direct")
    parser.add_argument("--include-unclassified", action="store_true",
                        help="Include unclassified counts (taxid 0) in the denominator so percentages "
                             "are relative to all reads instead of classified reads")
    parser.add_argument("--min-percentage", type=float, default=0.0,
                        help="Drop entries below this percentage (default: 0, keep all non-zero)")
    parser.add_argument("--max-unresolved-pct", type=parse_percentage, default=DEFAULT_MAX_UNRESOLVED_PCT,
                        help="Fail if more than this percentage of the total input is on taxonomy IDs that cannot "
                             "be resolved; unclassified counts do not count as unresolved "
                             f"(default: {DEFAULT_MAX_UNRESOLVED_PCT:g})")
    parser.add_argument("--qc-output", type=Path, default=None,
                        help="Write the classified, unclassified, unresolved and above-rank shares to this TSV file")
    parser.add_argument("--label", type=str, default=None,
                        help="Profile name in the QC table (default: the sample identifier)")
    parser.add_argument("--taxdump", type=Path, default=None,
                        help="NCBI taxdump: directory with nodes.dmp/names.dmp/merged.dmp, or a "
                             "taxdump.tar.gz / taxdmp_*.zip archive (recommended; without it the lineage "
                             "columns are used or, if there are none, the current taxonomy is downloaded)")
    parser.add_argument("--no-taxonomy", action="store_true",
                        help="Disable taxonomy lookups, also with --taxdump; requires taxpasta lineage columns in the input")
    parser.add_argument("--allow-empty", action="store_true",
                        help="Write a header-only file instead of failing when no taxa can be placed")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    args = parser.parse_args()
    setup_logging(args.verbose)

    if not args.input.exists():
        logging.error(f"Input file does not exist: {args.input}")
        sys.exit(1)

    try:
        convert_taxpasta_to_bioboxes(
            input_file=args.input,
            output_file=args.output,
            sample_id=args.sample_id,
            ranks=args.ranks,
            taxonomy_db=args.taxonomy_db,
            version=args.version_bioboxes,
            abundance_mode=args.abundance_mode,
            include_unclassified=args.include_unclassified,
            use_taxonomy=not args.no_taxonomy,
            taxdump=args.taxdump,
            allow_empty=args.allow_empty,
            min_percentage=args.min_percentage,
            max_unresolved_pct=args.max_unresolved_pct,
            qc_file=args.qc_output,
            label=args.label,
            count_column=args.count_column,
        )
        logging.info("Conversion completed successfully")
    except Exception as exc:
        logging.error(f"Conversion failed: {exc}")
        if args.verbose:
            raise
        sys.exit(1)


if __name__ == "__main__":
    main()
