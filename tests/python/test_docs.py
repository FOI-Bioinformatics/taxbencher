"""Checks of the user documentation: example samplesheets, relative links, parameters and commands."""

import csv
import json
import re

import pytest

from conftest import BIN, ROOT

DOCS = sorted((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md", ROOT / "CLAUDE.md"]
# records of earlier work, whose commands are not maintained
RECORDS = (ROOT / "docs" / "reports", ROOT / "docs" / "superpowers")
SCHEMA = json.loads((ROOT / "assets" / "schema_input.json").read_text())["items"]
# options of other programs that docs/usage.md mentions
EXTERNAL_OPTIONS = {
    "taxonomy", "add-id-lineage", "add-rank-lineage", "add-lineage",  # taxpasta
}


def doc_id(path):
    return str(path.relative_to(ROOT))


def fenced_blocks(text, language=None):
    """(first line number, content) of the fenced code blocks, optionally of one language."""
    for match in re.finditer(r"^([ >]*)(`{3,})([^\n`]*)\n(.*?)^\1\2[ ]*$", text, flags=re.M | re.S):
        info = match.group(3).split()
        if language is None or info[:1] == [language]:
            yield text[:match.start()].count("\n") + 2, match.group(4)


def without_code(text):
    text = re.sub(r"^([ >]*)(`{3,})[^\n`]*\n.*?^\1\2[ ]*$", "", text, flags=re.M | re.S)
    return re.sub(r"`[^`\n]*`", "`code`", text)


def anchors(path):
    """Anchors that GitHub creates for the headings of a Markdown file."""
    text = re.sub(r"^([ >]*)(`{3,})[^\n`]*\n.*?^\1\2[ ]*$", "", path.read_text(), flags=re.M | re.S)
    found = set()
    for heading in re.findall(r"^#+ +(.+?) *$", text, flags=re.M):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        number = 0
        while (name := f"{slug}-{number}" if number else slug) in found:
            number += 1
        found.add(name)
    return found


def samplesheets():
    for path in DOCS:
        for line, block in fenced_blocks(path.read_text(), "csv"):
            rows = list(csv.reader(block.strip().splitlines()))
            if set(rows[0]) & set(SCHEMA["required"]):
                yield pytest.param(rows, id=f"{doc_id(path)}:{line}")


@pytest.mark.parametrize("rows", list(samplesheets()))
def test_example_samplesheets_follow_the_schema(rows):
    header, *data = rows
    assert set(SCHEMA["required"]) <= set(header)
    assert set(header) <= set(SCHEMA["properties"])
    assert data
    for row in data:
        assert len(row) == len(header), row
        for name, value in zip(header, row):
            column = SCHEMA["properties"][name]
            if not value:
                assert name not in SCHEMA["required"], row
                continue
            assert re.search(column.get("pattern", ""), value), f"{name}: {value}"
            assert value in column.get("enum", [value]), f"{name}: {value}"
    labels = [row[header.index("label")] for row in data]
    assert len(set(labels)) == len(labels)


def test_example_samplesheets_are_found():
    assert len(list(samplesheets())) >= 5


@pytest.mark.parametrize("path", DOCS, ids=doc_id)
def test_relative_links_resolve(path):
    broken = []
    for target in re.findall(r"\]\(<?([^)\s>]+)>?(?: \"[^\"]*\")?\)", without_code(path.read_text())):
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            continue
        name, _, anchor = target.partition("#")
        linked = (path.parent / name).resolve() if name else path
        if not linked.exists():
            broken.append(target)
        elif anchor and linked.suffix == ".md" and anchor not in anchors(linked):
            broken.append(f"{target} (no such heading)")
    assert not broken


def test_options_in_the_usage_guide_exist():
    schema = json.loads((ROOT / "nextflow_schema.json").read_text())
    known = {name for group in schema["$defs"].values() for name in group["properties"]} | EXTERNAL_OPTIONS
    for script in BIN.glob("*.py"):
        known |= set(re.findall(r"\"--([a-z][a-z-]*)\"", script.read_text()))
    text = (ROOT / "docs" / "usage.md").read_text()
    used = set(re.findall(r"(?<![\w-])--([A-Za-z][\w-]*)", text))
    assert "input" in used
    assert sorted(used - known) == []


@pytest.mark.parametrize("path", [p for p in DOCS if not any(r in p.parents for r in RECORDS)], ids=doc_id)
def test_example_commands_name_the_output_directory(path):
    # --outdir is a required parameter, also with the test profiles
    text = re.sub(r"[ ]*\\\n[ >]*", " ", path.read_text())
    commands = [line.strip() for _, block in fenced_blocks(text) for line in block.splitlines()
                if re.search(r"\bnextflow run (\.|main\.nf|\S*taxbencher)(\s|$)", line)]
    assert [c for c in commands if "--outdir" not in c and "-params-file" not in c] == []
