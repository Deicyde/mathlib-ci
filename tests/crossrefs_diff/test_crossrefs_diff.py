"""Tests for crossrefsDiff: reading `citations.jsonl` and `crossrefs.json`, and the diff of two."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import crossrefsDiff
from crossrefsDiff import added_refs, read_rows, render, trusted_hosts

REPO = "leanprover-community/mathlib4"
SHA = "0123456789abcdef0123456789abcdef01234567"
STACKS = "https://stacks.math.columbia.edu/tag/"


def tag(decl: str, db: str, id_: str, url: str, *, module: str = "Mathlib.A.B",
        line: int | None = 12, note: str = "") -> dict:
    """The annotation that `export_citations` writes for a cross-reference tag."""
    lean = {"type": "lean", "uri": f"https://github.com/{REPO}", "version": SHA,
            "location": {"declaration": decl, "module": module}}
    if line is not None:
        lean["location"]["line"] = line
    annotation = {"id": f"{db}:{id_}", "object": [lean],
                  "subject": [{"type": "html", "uri": url, "title": f"{db} {id_}",
                               "identifiers": {db: id_}}]}
    if note:
        annotation["note"] = note
    return annotation


def bib(decl: str, key: str) -> dict:
    """The annotation that `export_citations` writes for a citation of a bibliography entry, here
    one with an arXiv identifier, so that its subject has exactly one identifier too."""
    return {"id": key,
            "object": [{"type": "lean", "uri": f"https://github.com/{REPO}", "version": SHA,
                        "location": {"declaration": decl, "module": "Mathlib.A.B", "line": 3}}],
            "subject": [{"type": "html", "uri": "https://arxiv.org/abs/2101.00001",
                         "citation": {"id": key, "type": "article"},
                         "identifiers": {"arxiv": "2101.00001"}}]}


def jsonl(path: Path, annotations: list) -> Path:
    path.write_text("".join(json.dumps(a) + "\n" for a in annotations), encoding="utf-8")
    return path


def legacy(path: Path, entries: list) -> Path:
    path.write_text(json.dumps({"generated": "now", "commit": SHA, "entries": entries}),
                    encoding="utf-8")
    return path


def legacy_entry(decl: str, db: str, id_: str, url: str, *, line: int = 12,
                 comment: str = "") -> dict:
    return {"decl": decl, "module": "Mathlib.A.B", "line": line,
            "refs": [{"db": db, "id": id_, "comment": comment, "url": url}]}


class TestRead:
    def test_tags_of_citations(self, tmp_path: Path) -> None:
        """A tag's annotation gives a row with the line of its location; the annotation of a
        bibliography citation gives none."""
        path = jsonl(tmp_path / "citations.jsonl", [
            tag("Foo.bar", "stacks", "05GG", STACKS + "05GG", line=40, note="(1)"),
            bib("Foo.bar", "Serre1979"),
        ])
        assert read_rows(path) == [{
            "decl": "Foo.bar", "module": "Mathlib.A.B", "line": 40, "db": "stacks", "id": "05GG",
            "url": STACKS + "05GG", "comment": "(1)"}]

    def test_without_line(self, tmp_path: Path) -> None:
        """An annotation whose location gives no line gives no line, and no comment without a
        note."""
        [row] = read_rows(jsonl(tmp_path / "c.jsonl",
                                [tag("Foo.bar", "wikidata", "Q1", "https://www.wikidata.org/wiki/Q1",
                                     line=None)]))
        assert row["line"] is None and row["comment"] == ""

    def test_not_a_tag(self, tmp_path: Path) -> None:
        """What is not the annotation of a tag on a declaration gives no row."""
        module_end = tag("Foo.bar", "stacks", "05GG", STACKS + "05GG")
        del module_end["object"][0]["location"]["declaration"]
        two_ids = tag("Foo.bar", "stacks", "05GG", STACKS + "05GG")
        two_ids["subject"][0]["identifiers"]["kerodon"] = "0001"
        path = jsonl(tmp_path / "c.jsonl",
                     [module_end, two_ids, [], {"subject": "x", "object": []}, "text"])
        assert read_rows(path) == []

    def test_legacy(self, tmp_path: Path) -> None:
        """A `crossrefs.json` export gives one row per reference, and a private name as Lean
        prints it."""
        path = legacy(tmp_path / "crossrefs.json", [
            legacy_entry("_private.Mathlib.A.B.0.Foo.baz", "stacks", "05GG", STACKS + "05GG",
                         comment="(2)")])
        assert read_rows(path) == [{
            "decl": "Foo.baz", "module": "Mathlib.A.B", "line": 12, "db": "stacks", "id": "05GG",
            "url": STACKS + "05GG", "comment": "(2)"}]


class TestDiff:
    def test_added_tags(self, tmp_path: Path) -> None:
        base = read_rows(jsonl(tmp_path / "base.jsonl", [
            tag("Foo.bar", "stacks", "05GG", STACKS + "05GG")]))
        head = read_rows(jsonl(tmp_path / "head.jsonl", [
            tag("Foo.bar", "stacks", "05GG", STACKS + "05GG", line=99),
            tag("Foo.qux", "stacks", "0BR2", STACKS + "0BR2", line=50, note="Part (b)"),
            tag("Foo.baz", "stacks", "0001", STACKS + "0001", line=None),
            bib("Foo.qux", "Serre1979"),
        ]))
        rows = added_refs(base, head)
        assert [r["decl"] for r in rows] == ["Foo.baz", "Foo.qux"]
        table = render(rows, REPO, SHA, trusted_hosts(base)).splitlines()
        assert table == [
            "| Declaration | Reference | Comment |",
            "|---|---|---|",
            f"| ` Foo.baz ` | [` stacks 0001 `]({STACKS}0001) |  |",
            f"| [` Foo.qux `](https://github.com/{REPO}/blob/{SHA}/Mathlib/A/B.lean#L50) "
            f"| [` stacks 0BR2 `]({STACKS}0BR2) | ` Part (b) ` |",
        ]

    def test_legacy_base(self, tmp_path: Path) -> None:
        """A `crossrefs.json` base and a `citations.jsonl` head: the tags they share, private ones
        too, are not added."""
        base = read_rows(legacy(tmp_path / "crossrefs.json", [
            legacy_entry("Foo.bar", "stacks", "05GG", STACKS + "05GG"),
            legacy_entry("_private.Mathlib.A.B.0.Foo.baz", "wikidata", "Q1",
                         "https://www.wikidata.org/wiki/Q1")]))
        head = read_rows(jsonl(tmp_path / "citations.jsonl", [
            tag("Foo.bar", "stacks", "05GG", STACKS + "05GG"),
            tag("Foo.baz", "wikidata", "Q1", "https://www.wikidata.org/wiki/Q1"),
            tag("Foo.new", "wikidata", "Q2", "https://www.wikidata.org/wiki/Q2")]))
        assert [(r["decl"], r["id"]) for r in added_refs(base, head)] == [("Foo.new", "Q2")]
        assert trusted_hosts(base) == {"stacks.math.columbia.edu", "www.wikidata.org"}

    def test_untrusted_host(self, tmp_path: Path) -> None:
        """A url on a host that the base export does not have is not linked."""
        base = read_rows(jsonl(tmp_path / "base.jsonl", []))
        head = read_rows(jsonl(tmp_path / "head.jsonl", [
            tag("Foo.bar", "stacks", "05GG", "https://example.com/05GG")]))
        assert "](https://example.com" not in render(added_refs(base, head), REPO, SHA,
                                                      trusted_hosts(base))


@pytest.mark.parametrize("base_name,head_name", [
    ("crossrefs.json", "citations.jsonl"), ("citations.jsonl", "citations.jsonl")])
def test_main(tmp_path: Path, capsys: pytest.CaptureFixture[str], base_name: str,
              head_name: str) -> None:
    entry = tag("Foo.bar", "stacks", "05GG", STACKS + "05GG")
    if base_name.endswith(".json"):
        base = legacy(tmp_path / base_name, [legacy_entry("Foo.bar", "stacks", "05GG",
                                                          STACKS + "05GG")])
    else:
        base = jsonl(tmp_path / base_name, [entry])
    (tmp_path / "head").mkdir()
    head = jsonl(tmp_path / "head" / head_name,
                 [entry, tag("Foo.qux", "stacks", "0BR2", STACKS + "0BR2", line=7)])
    assert crossrefsDiff.main(["--base-crossrefs", str(base), "--head-crossrefs", str(head),
                               "--repo", REPO, "--new-sha", SHA]) == 0
    out = capsys.readouterr().out
    assert "Foo.qux" in out and "#L7" in out and "Foo.bar" not in out
