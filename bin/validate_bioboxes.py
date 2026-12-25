#!/usr/bin/env python3
"""
Validate CAMI profiling (Bioboxes) format files as consumed by OPAL.

Checks performed per sample block:
  * required headers (@SampleID, @Version, @Ranks); a missing @TaxonomyID is a warning and
    read as NCBI, because OPAL does not use it and CAMI gold standards lack it
  * column header (@@) with TAXID, RANK, TAXPATH, PERCENTAGE (TAXPATHSN optional);
    fields of further columns, such as _CAMI_GENOMEID, may be missing from a row
  * ranks restricted to the OPAL-supported CAMI ranks
  * TAXID / PERCENTAGE value types and ranges
  * TAXPATH structure (pipe separated integers, empty fields allowed for
    missing ranks, last element equals TAXID) and TAXPATHSN length; NCBI rows without a
    superkingdom give a warning
  * CAMI strain identifiers N.M (e.g. 1121391.1) only at strain rank
  * duplicated TAXIDs within a sample
  * content that is well formed but stops OPAL 1.0.13
  * for the evaluated samples (--sample-id, by default all): an abundance above zero at one or
    more of the ranks that OPAL uses to rank classifiers (--opal-ranks)
  * abundance sums *per rank* (CAMI semantics: each rank sums to <= 100 %)

With --taxdump DIR, the taxonomy IDs of NCBI gold standards (TAXID and TAXPATH) are
compared with that taxonomy. Predictions are converted with merged IDs translated to
their current ID, so a merged ID in the gold standard can never be matched: this is an
error. IDs unknown to the taxdump are reported as a warning. Only the standard library
is used, because the pipeline runs this script in a plain Python container.

Multi-sample files (several @SampleID blocks) are supported.

Exit status: 1 when errors were found and --strict is given, otherwise 0.

Usage:
    validate_bioboxes.py <input_file> [--strict] [--sample-id ID ...] [--taxdump DIR]
"""

import argparse
import math
import re
import shlex
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# the shared reader lives next to this script in bin/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cami_profile import REQUIRED_COLUMNS, ProfileBlock, is_strain_id, read_blocks  # noqa: E402

OPAL_RANKS = ["superkingdom", "phylum", "class", "order", "family", "genus", "species", "strain"]
REQUIRED_HEADERS = ["SampleID", "Version", "Ranks"]
DEFAULT_OPAL_RANKS = "superkingdom,species"  # default of opal.py -r
RANK_SUM_TOLERANCE = 1.0  # percent


def opal_rank_range(opal_ranks: str) -> List[str]:
    """Ranks between the two given ones, in either order; empty if OPAL would not accept the value."""
    ends = [rank.strip() for rank in opal_ranks.split(",")]
    if len(ends) != 2 or any(rank not in OPAL_RANKS for rank in ends):
        return []
    low, high = sorted(OPAL_RANKS.index(rank) for rank in ends)
    return OPAL_RANKS[low:high + 1]


def uses_ncbi(block: ProfileBlock) -> bool:
    """True for @TaxonomyID values starting with NCBI and for files without this header."""
    return (block.headers.get("TaxonomyID") or "NCBI").upper().startswith("NCBI")


def validate_block(block: ProfileBlock, errors: List[str], warnings: List[str], stats: Dict,
                   ranking: List[str], evaluated: bool) -> None:
    """Check one sample; ``ranking`` are the ranks OPAL uses to rank classifiers."""
    headers, columns = block.headers, block.columns
    ncbi = uses_ncbi(block)
    sample = headers.get("SampleID", "<unknown>")
    prefix = f"[{sample}] "
    errors.extend(prefix + error for error in block.errors)

    for header in REQUIRED_HEADERS:
        if header not in headers:
            errors.append(f"{prefix}Missing required header: @{header}")

    version = headers.get("Version")
    if version and not re.match(r"^\d+\.\d+(\.\d+)?$", version):
        errors.append(f"{prefix}Version format invalid: {version} (expected X.Y[.Z])")

    header_ranks: List[str] = []
    if "Ranks" in headers:
        header_ranks = [r.strip() for r in headers["Ranks"].split("|") if r.strip()]
        unsupported = [r for r in header_ranks if r not in OPAL_RANKS]
        if unsupported:
            errors.append(
                f"{prefix}@Ranks contains ranks unsupported by OPAL: {unsupported}. "
                f"Supported: {', '.join(OPAL_RANKS)}"
            )

    tax_db = headers.get("TaxonomyID")
    if not tax_db:
        warnings.append(f"{prefix}No @TaxonomyID header; the taxonomy IDs are taken as NCBI IDs")
    elif tax_db not in ("NCBI", "GTDB"):
        warnings.append(f"{prefix}Unusual @TaxonomyID: {tax_db} (expected NCBI or GTDB)")

    if not columns:
        errors.append(f"{prefix}Missing column header line starting with @@")
        return
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing_cols:
        errors.append(f"{prefix}Missing required columns: {', '.join(missing_cols)} (found: {', '.join(columns)})")
        return
    if "TAXPATHSN" not in columns:
        warnings.append(f"{prefix}No TAXPATHSN column (optional, but recommended)")

    duplicate_columns = sorted({c for c in columns if columns.count(c) > 1})
    if duplicate_columns:
        warnings.append(f"{prefix}Duplicate columns, of which OPAL uses the last: {', '.join(duplicate_columns)}")

    if not block.rows:
        errors.append(f"{prefix}No data rows found")
        return

    rank_sums: Dict[str, float] = defaultdict(float)
    rank_counts: Dict[str, int] = defaultdict(int)
    seen_taxids: Dict[str, int] = defaultdict(int)
    unsupported_ranks = set()
    not_in_header_ranks = set()
    name_mismatches: List[int] = []
    no_superkingdom: List[str] = []
    only_strain_ids = ncbi  # until a taxon with an NCBI taxonomy ID is found

    for lineno, row in zip(block.line_numbers, block.rows):
        if any(name not in row for name in REQUIRED_COLUMNS):
            continue  # reported by the reader
        padded = [name for name in ("TAXID", "RANK", "TAXPATH") if row[name] != row[name].strip()]
        if padded:
            errors.append(f"{prefix}Line {lineno}: leading or trailing whitespace in {', '.join(padded)}")
        taxid, rank, taxpath, percentage = (row[name].strip() for name in REQUIRED_COLUMNS)
        taxpathsn = row.get("TAXPATHSN", "").strip()

        # TAXID
        strain_id = is_strain_id(taxid) and rank == "strain"
        if re.fullmatch(r"-?[0-9]+", taxid):
            if int(taxid) <= 0:
                errors.append(f"{prefix}Line {lineno}: TAXID must be positive: {taxid}")
        elif ncbi and is_strain_id(taxid) and not strain_id:
            errors.append(f"{prefix}Line {lineno}: identifiers of the form N.M are only allowed at strain rank: {taxid}")
        elif ncbi and not strain_id:
            # GTDB and other databases may use string identifiers
            errors.append(f"{prefix}Line {lineno}: TAXID is not an integer: {taxid}")
        seen_taxids[taxid] += 1

        # RANK
        if rank not in OPAL_RANKS:
            unsupported_ranks.add(rank)
        elif header_ranks and rank not in header_ranks:
            not_in_header_ranks.add(rank)

        # TAXPATH
        if not taxpath:
            errors.append(f"{prefix}Line {lineno}: empty TAXPATH")
        else:
            parts = taxpath.split("|")
            if ncbi:
                # The TAXID itself is checked above; a strain identifier N.M can only be the last element
                bad = [p for p in (parts[:-1] if strain_id else parts) if p and not re.fullmatch(r"[0-9]+", p)]
                if bad:
                    errors.append(f"{prefix}Line {lineno}: TAXPATH contains non-integer element(s): {bad[:3]}")
            if parts[-1] != taxid:
                errors.append(
                    f"{prefix}Line {lineno}: last TAXPATH element ({parts[-1] or '<empty>'}) does not match TAXID ({taxid})"
                )
            if len(parts) == 2 and parts[0] in ("", parts[1]):
                hint = ("" if parts[0] or not ncbi else
                        ". If the taxon has a superkingdom (e.g. viruses), add it with fix_gold_standard.py "
                        "--fill-higher-ranks")
                errors.append(
                    f"{prefix}Line {lineno}: TAXPATH {taxpath} has two elements and an empty first element or a "
                    f"repeated ID, which OPAL cannot read{hint}"
                )
            if ncbi and len(parts) > 1 and not parts[0] and header_ranks[:1] == ["superkingdom"]:
                no_superkingdom.append(f"{taxid} (line {lineno})")
            if header_ranks and rank in header_ranks and len(parts) != header_ranks.index(rank) + 1:
                # Full NCBI lineages are tolerated by OPAL but are not CAMI conformant
                warnings.append(
                    f"{prefix}Line {lineno}: TAXPATH has {len(parts)} elements but rank '{rank}' is position "
                    f"{header_ranks.index(rank) + 1} in @Ranks (CAMI expects one element per rank)"
                )
            if taxpathsn and len(taxpathsn.split("|")) != len(parts):
                name_mismatches.append(lineno)

        # PERCENTAGE
        try:
            pct = float(percentage)
            if not math.isfinite(pct):
                errors.append(f"{prefix}Line {lineno}: PERCENTAGE is not a finite number: {percentage}")
            elif pct < 0 or pct > 100:
                errors.append(f"{prefix}Line {lineno}: PERCENTAGE out of range [0, 100]: {pct}")
            else:
                rank_sums[rank] += pct
                rank_counts[rank] += 1
                only_strain_ids = only_strain_ids and (strain_id or pct == 0)
                if pct == 0:
                    warnings.append(f"{prefix}Line {lineno}: zero abundance entry (ignored by OPAL)")
        except ValueError:
            errors.append(f"{prefix}Line {lineno}: PERCENTAGE is not a number: {percentage}")

    if no_superkingdom:
        # First in the list, because main() prints a limited number of warnings
        warnings.insert(0, (
            f"{prefix}{len(no_superkingdom)} row(s) with an empty first TAXPATH element, i.e. without a superkingdom: "
            f"{', '.join(no_superkingdom[:3])}{', ...' if len(no_superkingdom) > 3 else ''}. Gold standards made with "
            f"fix_gold_standard.py 1.5.0 or earlier may lack the superkingdom row of viruses, so that correct predictions "
            f"count as false positives at this rank. fix_gold_standard.py --fill-higher-ranks adds the row; without "
            f"this option only TAXPATH is completed. Taxa without a superkingdom in the NCBI taxonomy need no change"
        ))
    if name_mismatches:
        # OPAL uses TAXPATHSN for labels only; strain rows of CAMI II omit the strain name
        warnings.append(
            f"{prefix}{len(name_mismatches)} row(s) with a different number of elements in TAXPATHSN and TAXPATH "
            f"(first: line {name_mismatches[0]}); taxon names may be wrong"
        )
    if unsupported_ranks:
        errors.append(
            f"{prefix}Data contains ranks unsupported by OPAL: {sorted(unsupported_ranks)}. "
            f"Use fix_gold_standard.py to drop or remap them."
        )
    if not_in_header_ranks:
        errors.append(f"{prefix}Data contains ranks missing from @Ranks: {sorted(not_in_header_ranks)}")

    duplicates = {t: n for t, n in seen_taxids.items() if n > 1}
    if duplicates:
        errors.append(
            f"{prefix}{len(duplicates)} TAXID(s) appear more than once (OPAL sums or rejects them): "
            f"{sorted(duplicates)[:10]}"
        )

    present = {rank for rank, total in rank_sums.items() if total > 0}
    if not evaluated or not rank_sums:
        pass  # OPAL ignores such a block, or the rows are reported above
    elif not present:
        errors.append(f"{prefix}No taxon with an abundance above zero (OPAL cannot evaluate this sample)")
    elif not present.intersection(ranking):
        errors.append(
            f"{prefix}No abundance above zero at the ranks {ranking[0]},{ranking[-1]} (--opal_ranks), which OPAL uses "
            f"to rank classifiers; it stops without them. Derive higher ranks with fix_gold_standard.py "
            f"--fill-higher-ranks, or choose another range with --opal_ranks"
        )
    elif only_strain_ids:
        errors.append(
            f"{prefix}The sample has only strain identifiers of the form N.M, which no profiler reports; OPAL stops "
            f"without a true positive. Derive higher ranks with fix_gold_standard.py --fill-higher-ranks"
        )

    for rank in header_ranks or sorted(rank_sums):
        if rank not in rank_sums:
            warnings.append(f"{prefix}No entries for rank '{rank}'")
            continue
        total = rank_sums[rank]
        if total > 100 + RANK_SUM_TOLERANCE:
            errors.append(
                f"{prefix}Rank '{rank}' abundances sum to {total:.2f}% (> 100%). "
                f"Each rank must sum to at most 100%."
            )
        elif total < 100 - RANK_SUM_TOLERANCE:
            warnings.append(
                f"{prefix}Rank '{rank}' abundances sum to {total:.2f}% (< 100%; acceptable if part of the "
                f"sample is unassigned at this rank, otherwise consider renormalising)"
            )

    stats.setdefault("samples", []).append(sample)
    stats.setdefault("per_sample", {})[sample] = {
        "data_rows": len(block.rows),
        "ranks": {r: {"n": rank_counts[r], "sum": round(rank_sums[r], 4)} for r in rank_sums},
    }


def ncbi_taxids(blocks: List[ProfileBlock]) -> Tuple[Set[int], Set[int]]:
    """NCBI taxonomy IDs in the TAXID and TAXPATH columns of all blocks that use the NCBI taxonomy.

    The second set holds the IDs that occur only in rows with a CAMI strain identifier N.M,
    including N. Malformed IDs are left out, because validate_block reports them.
    """
    taxids: Set[int] = set()
    strain_row_taxids: Set[int] = set()
    for block in filter(uses_ncbi, blocks):
        for row in block.rows:
            taxid = row.get("TAXID", "").strip()
            if is_strain_id(taxid):
                target, taxid = strain_row_taxids, taxid.split(".")[0]
            else:
                target = taxids
            parts = [taxid] + [part.strip() for part in row.get("TAXPATH", "").split("|")]
            target.update(int(part) for part in parts if re.fullmatch(r"[0-9]+", part))
    return taxids - {0}, strain_row_taxids - taxids - {0}


def check_taxids(input_file: Path, blocks: List[ProfileBlock], taxdump: Path, errors: List[str], warnings: List[str]) -> None:
    """Compare the taxonomy IDs of the file with merged.dmp and nodes.dmp of an extracted taxdump."""
    row_taxids, strain_row_taxids = ncbi_taxids(blocks)
    taxids = row_taxids | strain_row_taxids
    merged: Dict[int, int] = {}
    known: Set[int] = set()
    try:
        # merged.dmp is optional, as in taxbencher_taxonomy.py
        if (taxdump / "merged.dmp").is_file():
            with open(taxdump / "merged.dmp") as handle:
                for line in handle:
                    old, current = line.split("|")[:2]
                    if int(old) in taxids:
                        merged[int(old)] = int(current)
        with open(taxdump / "nodes.dmp") as handle:
            for line in handle:
                taxid = int(line.split("|", 1)[0])
                if taxid in taxids:
                    known.add(taxid)
    except (OSError, ValueError) as exc:
        errors.append(f"Cannot read the taxdump {taxdump}: {exc}")
        return

    unknown = sorted(taxids - known - set(merged))
    # fix_gold_standard.py leaves rows with N.M identifiers unchanged, so these cannot be errors
    notes = [f"{old} -> {current}" for old, current in sorted(merged.items()) if old in strain_row_taxids]
    notes += [f"{taxid} (not found)" for taxid in unknown if taxid in strain_row_taxids]
    if notes:
        warnings.insert(0, (
            f"{len(notes)} merged or unknown taxonomy ID(s) occur only in strain rows with N.M identifiers, which "
            f"fix_gold_standard.py leaves unchanged: {', '.join(notes)}"
        ))
    merged = {old: current for old, current in merged.items() if old in row_taxids}
    unknown = [taxid for taxid in unknown if taxid in row_taxids]

    if merged:
        # Absolute paths, so that the command also works outside a Nextflow work directory
        source = input_file.resolve()
        command = " ".join(shlex.quote(str(arg)) for arg in (
            "python3", Path(__file__).resolve().parent / "fix_gold_standard.py",
            "-i", source, "-o", f"{source.stem}_fixed{source.suffix}", "--taxdump", taxdump.resolve(),
        ))
        errors.append(
            f"{len(merged)} taxonomy ID(s) were merged into another ID and cannot match the predictions: "
            f"{', '.join(f'{old} -> {current}' for old, current in sorted(merged.items()))}. "
            f"Replace them by the current ID, for example with (requires taxopy): {command}"
        )
    if unknown:
        # First in the list, because main() prints a limited number of warnings
        warnings.insert(0, (
            f"{len(unknown)} taxonomy ID(s) not found in the taxdump (deleted, or newer than the taxdump; "
            f"fix_gold_standard.py drops their rows): {', '.join(map(str, unknown))}"
        ))


def validate_bioboxes(input_file: Path, expected_samples: List[str] = None,
                      taxdump: Optional[Path] = None, opal_ranks: Optional[str] = None) -> Tuple[bool, List[str], List[str], Dict]:
    errors: List[str] = []
    warnings: List[str] = []
    stats: Dict = {}

    if not input_file.exists():
        return False, [f"File not found: {input_file}"], [], {}
    try:
        blocks = read_blocks(input_file)
        with open(input_file, encoding="utf-8") as handle:
            stats["total_lines"] = sum(1 for _ in handle)
    except (OSError, UnicodeDecodeError) as exc:
        return False, [f"Cannot read file: {exc}"], [], {}
    if not blocks:
        return False, ["No sample blocks found; the file is empty or has only comments"], [], stats

    ranking = opal_rank_range(opal_ranks or DEFAULT_OPAL_RANKS)
    if not ranking:
        ranking = opal_rank_range(DEFAULT_OPAL_RANKS)
        warnings.append(f"Invalid rank range {opal_ranks!r}; OPAL uses {DEFAULT_OPAL_RANKS} instead")

    with_names = False
    for block in blocks:
        evaluated = not expected_samples or block.headers.get("SampleID") in expected_samples
        validate_block(block, errors, warnings, stats, ranking, evaluated)
        # OPAL keeps the column positions of earlier blocks
        if with_names and block.columns and "TAXPATHSN" not in block.columns:
            errors.append(f"[{block.headers.get('SampleID', '<unknown>')}] TAXPATHSN column missing, although an "
                          f"earlier sample block has one (OPAL would read another column instead)")
        with_names = with_names or "TAXPATHSN" in block.columns

    samples = stats.get("samples", [])
    dup_samples = {s for s in samples if samples.count(s) > 1}
    if dup_samples:
        errors.append(f"Duplicate @SampleID blocks: {sorted(dup_samples)}")
    if expected_samples:
        missing = [s for s in expected_samples if s not in samples]
        if missing:
            errors.append(
                f"Expected sample ID(s) not present in file: {missing}. "
                f"OPAL silently skips profiles whose @SampleID has no gold standard match."
            )

    if taxdump is not None:
        check_taxids(Path(input_file), blocks, Path(taxdump), errors, warnings)

    return len(errors) == 0, errors, warnings, stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate CAMI profiling Bioboxes format (as used by OPAL)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  validate_bioboxes.py gold_standard.bioboxes
  validate_bioboxes.py gold_standard.bioboxes --strict --sample-id sample1 --sample-id sample2
  validate_bioboxes.py gold_standard.bioboxes --taxdump taxdump_dir

Format specification:
  @SampleID:sample_name
  @Version:0.9.1
  @Ranks:superkingdom|phylum|class|order|family|genus|species|strain
  @TaxonomyID:NCBI
  @@TAXID	RANK	TAXPATH	TAXPATHSN	PERCENTAGE
  2	superkingdom	2	Bacteria	100.0
  562	species	2|1224|1236|91347|543|561|562	Bacteria|...|Escherichia coli	45.5

Reference: https://github.com/bioboxes/rfc/tree/master/data-format
        """,
    )
    parser.add_argument("input_file", type=Path, help="Input bioboxes file")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when errors are found")
    parser.add_argument("--sample-id", action="append", default=[],
                        help="Sample ID that must be present (repeatable)")
    parser.add_argument("--taxdump", type=Path, default=None,
                        help="Extracted NCBI taxdump directory (nodes.dmp, merged.dmp): report merged taxonomy "
                             "IDs as errors and unknown ones as warnings")
    parser.add_argument("--opal-ranks", default=None, metavar="HIGHEST,LOWEST",
                        help="Rank range given to OPAL with -r; the evaluated samples need an abundance above zero "
                             f"in it (default: {DEFAULT_OPAL_RANKS})")
    parser.add_argument("--quiet", action="store_true", help="Only print the verdict and problems")
    parser.add_argument("--version", action="version", version="%(prog)s 2.1.0")
    args = parser.parse_args()

    print(f"Validating: {args.input_file}")
    print("-" * 60)
    is_valid, errors, warnings, stats = validate_bioboxes(args.input_file, args.sample_id, args.taxdump,
                                                           args.opal_ranks)

    if stats and not args.quiet:
        print("\nStatistics:")
        print(f"  total_lines: {stats.get('total_lines')}")
        for sample, info in stats.get("per_sample", {}).items():
            print(f"  sample {sample}: {info['data_rows']} rows")
            for rank, r in info["ranks"].items():
                print(f"    {rank:13s} n={r['n']:5d} sum={r['sum']:.2f}%")

    if warnings:
        print("\nWarnings:")
        for w in warnings[:50]:
            print(f"  ! {w}")
        if len(warnings) > 50:
            print(f"  ... {len(warnings) - 50} more warnings")
    if errors:
        print("\nErrors:")
        for e in errors:
            print(f"  ✗ {e}")

    print("\n" + "-" * 60)
    if is_valid:
        print("✓ VALID: File conforms to CAMI Bioboxes format" + (" (with warnings)" if warnings else ""))
        return 0
    print("✗ INVALID: File has format issues")
    print("\nPlease fix the issues above before using this file (see docs/troubleshooting-gold-standard.md).")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
