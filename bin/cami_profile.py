"""
Reader for CAMI profiling (Bioboxes) files, shared by taxbencher's scripts.

The layout is interpreted as OPAL 1.0.13 does (cami_opal/utils/load_data.py): blank lines and
lines starting with '#' are ignored, header keys are case-insensitive, each sample block needs
its own @@ column line directly before the data rows, and the last of several columns with the
same name is used. Deviations are listed in ``ProfileBlock.errors`` instead of raising, so that
a validator can report all of them and a repair script can still use the rows.

Only the standard library is used, because validate_bioboxes.py runs in a plain Python container.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Union

HEADER_KEYS = {"SAMPLEID": "SampleID", "VERSION": "Version", "RANKS": "Ranks", "TAXONOMYID": "TaxonomyID"}
REQUIRED_COLUMNS = ["TAXID", "RANK", "TAXPATH", "PERCENTAGE"]
# Columns read by OPAL. Fields of any other column (e.g. _CAMI_GENOMEID) may be absent from a row.
OPAL_COLUMNS = REQUIRED_COLUMNS + ["TAXPATHSN"]

# CAMI strain identifier N.M: the M-th genome assigned to the NCBI taxonomy ID N
STRAIN_ID = re.compile(r"[1-9][0-9]*\.[0-9]+")


def is_strain_id(taxid: str) -> bool:
    return STRAIN_ID.fullmatch(taxid) is not None


@dataclass
class ProfileBlock:
    """One sample of a CAMI profile.

    ``rows`` map column names to the unmodified fields. A missing optional field is an empty
    string; a missing field that OPAL needs is left out and reported in ``errors``.
    """

    headers: Dict[str, str] = field(default_factory=dict)
    columns: List[str] = field(default_factory=list)
    rows: List[Dict[str, str]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    line_numbers: List[int] = field(default_factory=list)  # of the rows


def _parse_columns(line: str, lineno: int, errors: List[str]) -> List[str]:
    columns = []
    for name in line[2:].split("\t"):
        known = name.strip().upper()
        if known in OPAL_COLUMNS and known != name:
            errors.append(f"Line {lineno}: column {name!r} must be written {known} (OPAL does not recognise it)")
            name = known
        columns.append(name)
    return columns


def _parse_header(line: str, lineno: int, block: ProfileBlock) -> None:
    key, colon, value = line[1:].partition(":")
    if not colon or not key.strip():
        block.errors.append(f"Line {lineno}: Invalid header format: {line}")
        return
    known = HEADER_KEYS.get(key.strip().upper())
    if known and key != key.strip():
        block.errors.append(f"Line {lineno}: whitespace around the header key @{known} (OPAL does not recognise it)")
    block.headers[known or key.strip()] = value.strip()


def _parse_row(line: str, lineno: int, block: ProfileBlock, columns: List[str]) -> Dict[str, str]:
    fields = line.split("\t")
    if not block.columns:
        if not block.rows:
            block.errors.append(f"Line {lineno}: data row before the @@ column header line (OPAL rejects this)")
    if not columns:
        # Plain tables: TAXID, RANK, [TAXPATH, [TAXPATHSN,]] PERCENTAGE
        leading = ["TAXID", "RANK", "TAXPATH", "TAXPATHSN"][:max(len(fields) - 1, 0)]
        row = dict(zip(leading, fields))
        if len(fields) >= 3:
            row["PERCENTAGE"] = fields[-1]
        return row

    row, missing = {}, []
    # The last of several columns with one name counts, as in OPAL
    for name, index in {name: index for index, name in enumerate(columns)}.items():
        if index < len(fields):
            row[name] = fields[index]
        elif name in OPAL_COLUMNS:
            missing.append(name)
        else:
            row[name] = ""
    if missing:
        block.errors.append(f"Line {lineno}: no value for {', '.join(missing)} "
                            f"(expected {len(columns)} columns, got {len(fields)})")
    elif len(fields) > len(columns):
        block.errors.append(f"Line {lineno}: expected {len(columns)} columns, got {len(fields)}")
    return row


def read_blocks(path: Union[str, Path]) -> List[ProfileBlock]:
    """Return the sample blocks of a profile; a header line after data rows starts a new block.

    Rows of a block without @SampleID and @@ line are read with the columns of the preceding
    block, so that a repair script can attach them to it.
    """
    blocks: List[ProfileBlock] = []
    block = ProfileBlock()
    previous_columns: List[str] = []
    with open(path, encoding="utf-8") as handle:  # universal newlines, as in OPAL
        for lineno, raw in enumerate(handle, 1):
            line = raw.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            if line.startswith("@@"):
                if block.columns:
                    block.errors.append(f"Line {lineno}: second @@ column header line in one sample block")
                block.columns = _parse_columns(line, lineno, block.errors)
            elif line.startswith("@"):
                if block.rows:
                    blocks.append(block)
                    # a block with its own @SampleID does not inherit the columns of an earlier sample
                    if block.columns or "SampleID" in block.headers:
                        previous_columns = block.columns
                    block = ProfileBlock()
                elif block.columns:
                    block.errors.append(
                        f"Line {lineno}: header line after the @@ column header (OPAL rejects this): {line}")
                _parse_header(line, lineno, block)
            else:
                columns = block.columns or ([] if "SampleID" in block.headers else previous_columns)
                block.rows.append(_parse_row(line, lineno, block, columns))
                block.line_numbers.append(lineno)
    if block.headers or block.columns or block.rows or block.errors:
        blocks.append(block)
    return blocks
