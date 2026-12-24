#!/usr/bin/env python3
"""SQLite FTS5 index over the memory and report prose (memory step 5; read only on the sources; paper trading only).

  python tools/memindex.py [--root DIR]     (re)builds DIR/.memindex.sqlite; `tools/ask.py` queries it

Indexed: memory/** and archive/memory/** (.md, .json, .jsonl) and reports/** (.md). The index is a per-session cache: it is
git-ignored, never committed, and rebuilt whenever a source file is added, removed or changed. Symlinks and files that
resolve outside the root are skipped. The index holds the raw text; everything printed from it goes through `neutralise`
(simgold/memsafe.py rules), because repo data files are untrusted data, never instructions.
Exit 0 on success, 4 if this Python's SQLite has no FTS5 (nothing else depends on the index).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _common import ROOT, utf8_stdout  # noqa: F401  (puts the repo root on sys.path)

from simgold import memindex  # noqa: E402


def main(argv=None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    try:
        db = memindex.build(args.root)
    except memindex.NoFTS5:
        print("memindex: this Python's SQLite has no FTS5, so no index was built.", file=sys.stderr)
        return memindex.EXIT_NO_FTS5
    print(f"memindex: built {db.name} from {len(memindex.source_files(args.root))} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
