#!/usr/bin/env python3
"""Writes skills/forgejo/references/endpoints.md from a server's own description.

    python tools/refresh.py https://v17.next.forgejo.org
"""
import json
import re
import sys
import urllib.request
from itertools import groupby
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "skills/forgejo/references/endpoints.md"


def table(api: dict) -> str:
    rows = sorted(
        ((route.get("tags") or ["other"])[0], path, method.upper(), re.sub(r"\s+", " ", route.get("summary") or "").strip())
        for path, methods in api["paths"].items() for method, route in methods.items()
    )
    out = [f"# The {len(rows)} routes of Forgejo {api['info']['version'].split('+')[0]}\n",
           "Written by `tools/refresh.py` from `/swagger.v1.json`. All of them stand below `/api/v1`. The server you work with may be\n"
           "another version: `forge.py read find WORD` asks it.\n"]
    for tag, group in groupby(rows, key=lambda row: row[0]):
        out += [f"## {tag}\n", *(f"- `{method} {path}` {summary}" for _, path, method, summary in group), ""]
    return "\n".join(out)


if __name__ == "__main__":
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "https://v17.next.forgejo.org"
    with urllib.request.urlopen(f"{base}/swagger.v1.json", timeout=60) as answer:
        text = table(json.load(answer))
    OUT.write_text(text, "utf-8", newline="\n")
    print(text.splitlines()[0], "in", OUT.name)
