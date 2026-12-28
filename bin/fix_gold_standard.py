#!/usr/bin/env python3
"""
Repair a gold standard (CAMI profiling / Bioboxes) file.

What it does
------------
* Reconstructs TAXPATH and TAXPATHSN from the NCBI taxonomy (taxopy) restricted
  to the CAMI ranks (one element per rank, empty for missing ranks).
* Drops or remaps ranks OPAL does not support (root, no rank, kingdom, ...).
* Optionally derives missing higher-rank entries from lower-rank ones
  (``--fill-higher-ranks``), e.g. when only species-level truth is available.
* Renormalises abundances *per rank* to 100 % (``--renormalise``), never
  across ranks: in the CAMI format every rank sums to 100 %.
* Accepts files with 3 (TAXID, RANK, PERCENTAGE), 4 or 5 columns and uses the
  @@ header when present.
* Multi-sample files (several @SampleID blocks) are repaired block by block and
  written back as separate blocks.
* Merged (outdated) taxonomy IDs are replaced by their current ID.
* Strain rows with a CAMI identifier N.M (e.g. 1121391.1) are no NCBI taxa and are passed
  through unchanged (rows with zero abundance and columns after PERCENTAGE are dropped, as
  for all rows). Their abundance still counts towards higher ranks that are filled in.

Usage:
    fix_gold_standard.py -i gold.bioboxes -o fixed.bioboxes -s sample_id \
        [--taxdump taxdump.tar.gz|taxdump_dir] [--fill-higher-ranks] [--renormalise]
"""

import argparse
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple, Union

# shared helpers live next to this script in bin/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cami_profile import OPAL_COLUMNS, is_strain_id, read_blocks  # noqa: E402
from taxbencher_taxonomy import TaxonomyResolver, normalise_rank, select_rank_nodes  # noqa: E402

DEFAULT_RANKS = ["superkingdom", "phylum", "class", "order", "family", "genus", "species", "strain"]


def load_taxonomy(taxdump: Optional[Path]) -> TaxonomyResolver:
    if taxdump and not Path(taxdump).exists():
        sys.exit(f"ERROR: taxdump not found: {taxdump}")
    print("Loading NCBI taxonomy..." + (f" from {taxdump}" if taxdump else " (downloading the current taxdump)"))
    try:
        return TaxonomyResolver(taxdump)
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"ERROR: {exc}")


Row = Tuple[int, str, float]


class StrainRow(NamedTuple):
    """Strain row with a CAMI identifier N.M, kept as text."""

    taxid: str
    taxpath: str
    taxpathsn: str
    percentage: str


def abundance_column(path: Path, columns: List[str]) -> str:
    """Name of the abundance column; stops if the columns cannot be identified."""
    if {"TAXID", "RANK", "PERCENTAGE"}.issubset(columns) or not columns:
        return "PERCENTAGE"
    unknown = [name for name in columns if name not in OPAL_COLUMNS]
    if {"TAXID", "RANK"}.issubset(columns) and len(unknown) == 1:
        print(f"Warning: column '{unknown[0]}' is read as PERCENTAGE")
        return unknown[0]
    sys.exit(f"ERROR: cannot identify the columns of {path} (found: {', '.join(columns)}); name them "
             f"TAXID, RANK and PERCENTAGE in the @@ line")


def parse_input(path: Path) -> List[Tuple[Dict[str, str], List[Union[Row, StrainRow]]]]:
    """Return one (headers, rows) block per @SampleID, rows being (taxid, rank, percentage) or StrainRow.

    A block without an own @SampleID, e.g. after a stray header line between data rows, belongs to
    the preceding sample. Files without @SampleID lines thus give a single block. Rows with a non-finite or negative
    percentage are reported and skipped.
    """
    blocks: List[Tuple[Dict[str, str], List[Union[Row, StrainRow]]]] = []
    columns: List[str] = []
    skipped = 0
    for block in read_blocks(path):
        for error in block.errors:
            print(f"Warning: {error}")
        continued = bool(blocks) and "SampleID" not in block.headers
        columns = block.columns or (columns if continued else [])
        abundance = abundance_column(path, columns)
        rows: List[Union[Row, StrainRow]] = []
        for lineno, row in zip(block.line_numbers, block.rows):
            try:
                taxid, rank, pct = (row.get(name, "").strip() for name in ("TAXID", "RANK", abundance))
                if not pct and abundance != "PERCENTAGE":
                    sys.exit(f"ERROR: line {lineno} of {path} has no value for '{abundance}'; complete the row and "
                             f"name the abundance column PERCENTAGE")
                value = float(pct)
                if not math.isfinite(value) or value < 0:
                    raise ValueError(f"percentage {pct!r} is not a finite non-negative number")
                if is_strain_id(taxid):
                    if normalise_rank(rank) != "strain":
                        raise ValueError("identifiers of the form N.M are only allowed at strain rank")
                    rows.append(StrainRow(taxid, row.get("TAXPATH", ""), row.get("TAXPATHSN", ""), pct))
                else:
                    rows.append((int(taxid), rank, value))
            except ValueError as exc:
                print(f"Warning: skipping malformed line {lineno}: {row} ({exc})")
                skipped += 1
        if continued:
            if rows:
                print(f"Warning: {len(rows)} row(s) from line {block.line_numbers[0]} on follow a header line, but no "
                      f"@SampleID; they are kept in sample '{blocks[-1][0].get('SampleID', '')}'")
            blocks[-1][1].extend(rows)
        else:
            blocks.append((block.headers, rows))
    if skipped:
        print(f"Skipped {skipped} malformed lines")
    return blocks


def rank_nodes_for_taxid(taxonomy: TaxonomyResolver, taxid: int,
                         ranks: List[str]) -> Optional[Dict[str, Tuple[int, str]]]:
    """``select_rank_nodes`` for a taxonomy ID; None for unknown or deleted IDs."""
    lineage = taxonomy.resolve(taxid)
    return None if lineage is None else select_rank_nodes(lineage, ranks)


def strain_row_nodes(taxonomy: TaxonomyResolver, row: StrainRow,
                     ranks: List[str]) -> Dict[str, Tuple[int, str]]:
    """Nodes above strain rank for a row with an N.M identifier; empty if none is known.

    The deepest known ID of the TAXPATH is used, so that the row ends up on the same nodes as the
    listed rows of its ancestors. N, the taxonomy ID in the identifier, is the second choice.
    """
    candidates = [part for part in reversed(row.taxpath.split("|")[:-1]) if part.isdecimal()]
    for candidate in candidates + [row.taxid.split(".")[0]]:
        selected = rank_nodes_for_taxid(taxonomy, int(candidate), ranks)
        if selected:
            return {rank: node for rank, node in selected.items() if rank != "strain"}
    return {}


def build_paths(selected: Dict[str, Tuple[int, str]], rank: str, ranks: List[str]) -> Tuple[str, str]:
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


def fix_gold_standard(input_file: Path, output_file: Path, sample_id: Optional[str], ranks: List[str],
                      taxdump: Optional[Path], fill_higher: bool,
                      renormalise: bool, taxonomy_db: str, version: str) -> None:
    blocks = [(headers, rows) for headers, rows in parse_input(input_file) if rows]
    if not blocks:
        sys.exit("ERROR: no data rows found in input")
    if sample_id and len(blocks) > 1:
        sys.exit(f"ERROR: --sample-id can only be used with single-sample input; {input_file} has "
                 f"{len(blocks)} @SampleID blocks")
    sample_ids = [sample_id or headers.get("SampleID") or "gold_standard" for headers, _ in blocks]
    duplicates = sorted({sid for sid in sample_ids if sample_ids.count(sid) > 1})
    if duplicates:
        sys.exit(f"ERROR: duplicate @SampleID blocks in {input_file}: {duplicates}")
    taxonomy = load_taxonomy(taxdump)

    written = 0
    with open(output_file, "w") as handle:
        for sid, (_, rows) in zip(sample_ids, blocks):
            out_rows = fix_sample(taxonomy, sid, rows, ranks, fill_higher, renormalise)
            if written:
                handle.write("\n")  # blank line between sample blocks
            handle.write(f"@SampleID:{sid}\n")
            handle.write(f"@Version:{version}\n")
            handle.write(f"@Ranks:{'|'.join(ranks)}\n")
            handle.write(f"@TaxonomyID:{taxonomy_db}\n")
            handle.write("@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n")
            for row in out_rows:
                handle.write("\t".join(row) + "\n")
            written += len(out_rows)
    print(f"Wrote {written} entries for {len(blocks)} sample(s) to {output_file}")


def format_percentage(pct: float) -> str:
    """Six decimals, but never round a non-zero abundance to 0 (OPAL drops 0.0 rows)."""
    text = f"{pct:.6f}"
    if pct > 0 and float(text) == 0.0:
        text = f"{pct:.6e}"
    return text


def fix_sample(taxonomy: TaxonomyResolver, sample_id: str, rows: List[Union[Row, StrainRow]], ranks: List[str],
               fill_higher: bool, renormalise: bool) -> List[Tuple[str, str, str, str, str]]:
    """Output rows (TAXID, RANK, TAXPATH, TAXPATHSN, PERCENTAGE) of one sample."""
    print(f"Processing {len(rows)} entries for sample '{sample_id}'...")

    # rank -> taxid -> percentage ; node info for TAXPATH
    abundance: Dict[str, Dict[int, float]] = defaultdict(lambda: defaultdict(float))
    node_info: Dict[Tuple[str, int], Tuple[str, str]] = {}
    dropped_ranks: Dict[str, int] = defaultdict(int)
    remapped: Dict[str, int] = defaultdict(int)
    unresolved: List[Union[int, str]] = []

    strain_rows, strain_nodes = [], []
    for row in rows:
        if not isinstance(row, StrainRow) or float(row.percentage) == 0:
            continue
        if "strain" not in ranks:
            dropped_ranks["strain"] += 1
            continue
        nodes = strain_row_nodes(taxonomy, row, ranks)
        if not row.taxpath:
            if not nodes:
                unresolved.append(row.taxid)
                continue
            taxpath, taxpathsn = build_paths(nodes, "strain", ranks)
            row = row._replace(taxpath=taxpath + row.taxid, taxpathsn=taxpathsn)
        strain_rows.append(row)
        strain_nodes.append(nodes)
    if strain_rows:
        print(f"Warning: {len(strain_rows)} strain row(s) with identifiers of the form N.M are passed through "
              f"unchanged: {', '.join(row.taxid for row in strain_rows[:10])}")

    for taxid, rank, pct in (row for row in rows if not isinstance(row, StrainRow)):
        selected = rank_nodes_for_taxid(taxonomy, taxid, ranks)
        if selected is None:
            unresolved.append(taxid)
            continue
        nrank = normalise_rank(rank)
        if nrank not in ranks:
            # Try to interpret the taxon by its own NCBI rank instead of the stated one
            own = [r for r, (tid, _) in selected.items() if tid == taxid]
            if own:
                nrank = own[0]
            else:
                dropped_ranks[rank] += 1
                continue
        node_taxid = taxid
        if nrank not in selected or selected[nrank][0] != taxid:
            # Stated rank disagrees with the taxonomy. Prefer the taxon's own rank; otherwise
            # (e.g. a sub-strain node listed as 'strain') aggregate it into its ancestor at
            # the stated rank, which is how CAMI profiles represent taxa below the rank list.
            own = [r for r, (tid, _) in selected.items() if tid == taxid]
            if own:
                nrank = own[0]
            elif nrank in selected:
                remapped[f"{taxid} -> {selected[nrank][0]} ({nrank})"] += 1
                node_taxid = selected[nrank][0]
            else:
                dropped_ranks[f"{rank} (taxid {taxid} has no ancestor at that rank)"] += 1
                continue
        abundance[nrank][node_taxid] += pct
        node_info[(nrank, node_taxid)] = build_paths(selected, nrank, ranks)

    if fill_higher:
        # Treat the listed entries as observations that also count towards every higher
        # rank, unless an ancestor at the target rank or at an intermediate rank is itself
        # listed explicitly (its value then stands, which avoids double counting).
        listed = {rank: dict(entries) for rank, entries in abundance.items() if entries}
        filled: Dict[str, Dict[int, float]] = defaultdict(lambda: defaultdict(float))
        contributions = defaultdict(int)
        sources = [(source, rank_nodes_for_taxid(taxonomy, taxid, ranks), pct)
                   for source, entries in listed.items() for taxid, pct in entries.items()]
        sources += [("strain", nodes, float(row.percentage)) for row, nodes in zip(strain_rows, strain_nodes)]
        for source, selected, pct in sources:
            if not selected:
                continue
            for target in ranks[: ranks.index(source)]:
                if target not in selected:
                    continue
                covering = ranks[ranks.index(target): ranks.index(source)]
                if any(r in selected and selected[r][0] in listed.get(r, {}) for r in covering):
                    continue
                htid, _ = selected[target]
                filled[target][htid] += pct
                node_info[(target, htid)] = build_paths(selected, target, ranks)
                contributions[target] += 1
        placed = sum(1 for nodes in strain_nodes if nodes)
        if placed < len(strain_rows):
            print(f"Warning: {len(strain_rows) - placed} strain row(s) with N.M identifiers have no known "
                  f"ancestor and do not count towards higher ranks")
        for target, entries in filled.items():
            for htid, pct in entries.items():
                abundance[target][htid] += pct
            print(f"Filled rank '{target}': {len(entries)} taxa from {contributions[target]} lower-rank entries")

    if unresolved:
        print(f"Warning: {len(unresolved)} taxid(s) not found in taxonomy and dropped: {unresolved[:10]}")
    if remapped:
        print(f"Aggregated {sum(remapped.values())} entries into their ancestor at the stated rank: {dict(remapped)}")
    if dropped_ranks:
        print(f"Dropped entries with unsupported ranks: {dict(dropped_ranks)}")

    out_rows = []
    for rank in ranks:
        entries = abundance[rank]
        passed = strain_rows if rank == "strain" else []
        if not entries and not passed:
            continue
        total = sum(entries.values()) + sum(float(row.percentage) for row in passed)
        if renormalise and passed:
            print(f"Warning: rank 'strain' (sum {total:.4f}%) is not renormalised, because its rows with N.M "
                  f"identifiers are left unchanged")
            factor = 1.0
        elif renormalise and total > 0 and abs(total - 100.0) > 0.01:
            print(f"Renormalising rank '{rank}' (sum {total:.4f}%) to 100%")
            factor = 100.0 / total
        else:
            factor = 1.0
            if total > 100.01:
                print(f"Warning: rank '{rank}' sums to {total:.4f}% (> 100%); use --renormalise")
        for taxid, pct in sorted(entries.items(), key=lambda kv: (-kv[1], kv[0])):
            if pct <= 0:
                continue
            taxpath, taxpathsn = node_info[(rank, taxid)]
            out_rows.append((str(taxid), rank, taxpath, taxpathsn, format_percentage(pct * factor)))
        out_rows.extend((row.taxid, rank, row.taxpath, row.taxpathsn, row.percentage) for row in passed)

    if not out_rows:
        sys.exit(f"ERROR: no entries left for sample '{sample_id}' after fixing; nothing written")
    return out_rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fix a gold standard bioboxes file (TAXPATH reconstruction, rank clean-up, per-rank renormalisation)"
    )
    parser.add_argument("-i", "--input", required=True, type=Path, help="Input gold standard file")
    parser.add_argument("-o", "--output", required=True, type=Path, help="Output fixed file")
    parser.add_argument("-s", "--sample-id", default=None,
                        help="@SampleID for the output of a single-sample input (default: value from the "
                             "input, else 'gold_standard'); multi-sample inputs keep their own IDs")
    parser.add_argument("-r", "--ranks", default="|".join(DEFAULT_RANKS),
                        help="Pipe- or comma-separated ranks to keep (default: %(default)s)")
    parser.add_argument("--taxdump", type=Path, default=None,
                        help="NCBI taxdump: taxdump.tar.gz / taxdmp_*.zip archive or extracted directory "
                             "(recommended; without it the current taxonomy is downloaded)")
    parser.add_argument("--fill-higher-ranks", action="store_true",
                        help="Derive entries for higher ranks that are absent from the input by summing the "
                             "lowest present rank (e.g. species-only truth)")
    parser.add_argument("--renormalise", "--renormalize", action="store_true",
                        help="Rescale each rank to sum to exactly 100%%")
    parser.add_argument("--taxonomy-db", default="NCBI", help="@TaxonomyID value (default: NCBI)")
    parser.add_argument("--version-bioboxes", default="0.9.1", help="@Version value (default: 0.9.1)")
    args = parser.parse_args()

    sep = "|" if "|" in args.ranks else ","
    ranks = [normalise_rank(r) for r in args.ranks.split(sep) if r.strip()]
    fix_gold_standard(args.input, args.output, args.sample_id, ranks, args.taxdump,
                      args.fill_higher_ranks, args.renormalise, args.taxonomy_db, args.version_bioboxes)


if __name__ == "__main__":
    main()
