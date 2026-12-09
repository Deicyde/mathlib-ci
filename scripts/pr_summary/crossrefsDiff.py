#!/usr/bin/env python3
"""crossrefsDiff.py — compute the cross-reference tags a PR adds and print a Markdown summary table.

Diffs two exports of the cross-reference tags, and displays links to the loc with the new tag, the
corresponding resolved database entry url, and the tag's optional comment. An export is either
`citations.jsonl`, the Literature Links annotations of `mathlib4/scripts/export_citations.lean`, or
`crossrefs.json`, the older export of `mathlib4/scripts/export_crossrefs.lean`; the two sides may
differ, as when the base is a master build made before `citations.jsonl` replaced `crossrefs.json`.

The head export is produced by the PR's own code, so every value from it is rendered as an inline
code span and every link is checked before it is emitted.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

# Path characters of `Database.url` and of every id the cross-ref attribute parsers accept; none of
# them can close a Markdown link.
_URL = re.compile(r"https://([^/]+)/[A-Za-z0-9._/]*")

# Dot-separated ASCII identifiers: no `/` and no empty component (so no `..`), nothing that closes a link.
_MODULE = re.compile(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*")

def code(value: object) -> str:
    """`value` as an inline code span that can't leave its table cell: line breaks and `|` are
    escaped, and the fence is one backtick longer than any backtick run in the value."""
    s = str(value).replace("\r", r"\r").replace("\n", r"\n").replace("|", r"\|")
    if not s:
        return ""
    fence = "`" * (max(map(len, re.findall("`+", s)), default=0) + 1)
    return f"{fence} {s} {fence}"

# The prefix of a private name as `export_crossrefs.lean` writes it, `_private.<module>.<n>.`, which
# `export_citations` leaves out, as Lean does when it prints the name.
_PRIVATE = re.compile(r"_private\.(?:[^.]+\.)*?[0-9]+\.")

def legacy_rows(export: dict) -> list[dict]:
    """The cross-references of a `crossrefs.json` export, one row each."""
    return [
        {"decl": _PRIVATE.sub("", entry["decl"], count=1) if isinstance(entry["decl"], str)
                 else entry["decl"],
         "module": entry["module"], "line": entry["line"],
         # `url` is missing from exports made before it was added; `render` leaves those unlinked.
         "db": ref["db"], "id": ref["id"], "url": ref.get("url"), "comment": ref["comment"]}
        for entry in export.get("entries", [])
        for ref in entry.get("refs", [])
    ]

def tag_row(annotation: object) -> dict | None:
    """The cross-reference of a Literature Links annotation of `export_citations`, or `None` when it
    is not that of a cross-reference tag. A tag's annotation has one subject end, the database
    entry, with no `citation` and with the tag as its only identifier, and one object end, the
    declaration, whose location gives the line on which it is named; the annotations of
    bibliography citations have a `citation`."""
    if not isinstance(annotation, dict):
        return None
    subject, obj = annotation.get("subject"), annotation.get("object")
    if not (isinstance(subject, list) and len(subject) == 1 and isinstance(subject[0], dict)
            and isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict)):
        return None
    entry, lean = subject[0], obj[0]
    ids = entry.get("identifiers")
    if "citation" in entry or not isinstance(ids, dict) or len(ids) != 1:
        return None
    [(db, tag)] = ids.items()
    location = lean.get("location")
    if not isinstance(location, dict) or "declaration" not in location:
        return None
    return {"decl": location["declaration"], "module": location.get("module"),
            "line": location.get("line"),
            "db": db, "id": tag, "url": entry.get("uri"), "comment": annotation.get("note", "")}

def read_rows(path: Path) -> list[dict]:
    """The cross-references of the export at `path`, one row each: Literature Links annotations,
    one per line, when its name ends in `.jsonl`, and otherwise a `crossrefs.json` export."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        rows = (tag_row(json.loads(line)) for line in text.splitlines() if line.strip())
        return [row for row in rows if row is not None]
    return legacy_rows(json.loads(text))

def _key(row: dict) -> tuple[str, str, str]:
    return (str(row["decl"]), str(row["db"]), str(row["id"]))

def trusted_hosts(base: list[dict]) -> set[str]:
    """Hosts of the reference urls in the base export (built by master's CI)."""
    return {urlsplit(row["url"]).netloc for row in base if isinstance(row["url"], str)}

def added_refs(base: list[dict], head: list[dict]) -> list[dict]:
    """Return the references present in `head` but not in `base`, by declaration, then database
    and id."""
    old = {_key(row) for row in base}
    return sorted((row for row in head if _key(row) not in old), key=_key)

# GitHub comments are capped at 65536 chars
COMMENT_MAX_SIZE = 60000

def render(rows: list[dict], repo: str, sha: str, hosts: set[str]) -> str:
    """Render the Markdown table, one row per added cross-reference. A reference is linked only if
    its url is on one of `hosts` and has a plain path, and a declaration only if its module and line
    are well-formed; otherwise they are shown unlinked."""
    if not rows:
        return ""
    lines = ["| Declaration | Reference | Comment |", "|---|---|---|"]
    size = [len(lines[0]), len("\n".join(lines))]
    for r in rows:
        decl = code(r["decl"])
        if (isinstance(r["module"], str) and _MODULE.fullmatch(r["module"])
                and type(r["line"]) is int and r["line"] > 0):
            path = r["module"].replace(".", "/") + ".lean"
            decl = f"[{decl}](https://github.com/{repo}/blob/{sha}/{path}#L{r['line']})"
        comment = code(" ".join(str(r["comment"]).split()))
        ref = code(f"{r['db']} {r['id']}")
        if isinstance(r["url"], str) and (m := _URL.fullmatch(r["url"])) and m.group(1) in hosts:
            ref = f"[{ref}]({r['url']})"
        line = f"| {decl} | {ref} | {comment} |"
        lines.append(line)
        size.append(size[-1] + 1 + len(line))
    if size[-1] > COMMENT_MAX_SIZE:
        lines = [line for line, s in zip(lines, size) if s <= COMMENT_MAX_SIZE]
        shown = len(lines) - 2  # minus header and separator
        lines.append(f"\n_(showing first {shown} of {len(rows)} cross-references)_")

    return "\n".join(lines) + "\n"

def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="crossrefsDiff.py",
        description=__doc__.strip().splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--base-crossrefs", type=Path, required=True,
                   help="`citations.jsonl` or `crossrefs.json` of the reference commit")
    p.add_argument("--head-crossrefs", type=Path, required=True,
                   help="`citations.jsonl` or `crossrefs.json` of the new commit")
    p.add_argument("--repo", required=True,
                   help="`owner/name` used to build the permalinks")
    p.add_argument("--new-sha", required=True,
                   help="full SHA of the new commit, pinned in the permalinks")
    return p.parse_args(argv)

def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    for path, flag in [(args.base_crossrefs, "--base-crossrefs"),
                       (args.head_crossrefs, "--head-crossrefs")]:
        if not path.is_file():
            print(f"crossrefsDiff.py: {flag} '{path}' does not exist.",
                  file=sys.stderr)
            return 1

    base = read_rows(args.base_crossrefs)
    head = read_rows(args.head_crossrefs)

    rows = added_refs(base, head)
    print(render(rows, args.repo, args.new_sha, trusted_hosts(base)), end="")
    return 0

if __name__ == "__main__":
    sys.exit(main())
