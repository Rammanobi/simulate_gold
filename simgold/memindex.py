"""SQLite FTS5 index over the memory and report prose, and its search (memory step 5; paper trading only).

Command lines: tools/memindex.py (rebuild) and tools/ask.py (query). Indexed: memory/** and archive/memory/** (.md, .json,
.jsonl) and reports/** (.md). The index is a per-session cache: git-ignored, never committed, and rebuilt whenever a source
file is added, removed or changed. Symlinks and files that resolve outside the root are skipped. The index holds the raw
text; everything shown from it must go through `neutralise` (simgold/memsafe.py rules), because repo data files are
untrusted data, never instructions. The engine does not import this module.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import sqlite3
import tempfile
import unicodedata
from pathlib import Path

from simgold import memsafe

ROOT = Path(__file__).resolve().parent.parent
INDEX_NAME = ".memindex.sqlite"
SOURCES = (("memory", (".md", ".json", ".jsonl")), ("archive/memory", (".md", ".json", ".jsonl")), ("reports", (".md",)))
MAX_FILE_BYTES = 512 * 1024
CHUNK_LINES, CHUNK_CHARS = 6, 600
FTS_MODULE = "fts5"
EXIT_NO_FTS5 = 4
MAX_HITS = 3
MAX_TERMS = 16

_SAFE_PATH = re.compile(r"[A-Za-z0-9._/\-]{1,160}")
_URL = re.compile(r"(?:https?|hxxps?|ftp)://\S*|\bwww\.\S+|\b(?:data|javascript):\S*", re.I)


class NoFTS5(RuntimeError):
    """This SQLite was built without the FTS5 extension."""


def source_files(root: Path) -> list[tuple[str, Path]]:
    """(relative posix path, path) of every indexable file, sorted."""
    root = root.resolve()
    out = []
    for top, suffixes in SOURCES:
        for p in (root / top).rglob("*"):
            if p.suffix not in suffixes or p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if not _SAFE_PATH.fullmatch(rel) or not p.resolve().is_relative_to(root) or p.stat().st_size > MAX_FILE_BYTES:
                continue
            out.append((rel, p))
    return sorted(out)


def fingerprint(files: list[tuple[str, Path]]) -> str:
    h = hashlib.sha256()
    for rel, p in files:
        st = p.stat()
        h.update(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def chunks(text: str, suffix: str):
    """Yield (first line number, heading, text). A .jsonl record, a bullet and a heading each start a new chunk."""
    heading, buf, start = "", [], 0
    for no, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        is_head = suffix == ".md" and s.startswith("#")
        new = not s or is_head or suffix == ".jsonl" or (suffix == ".md" and s.startswith(("- ", "* ", "|")))
        if buf and (new or len(buf) >= CHUNK_LINES or sum(map(len, buf)) + len(s) > CHUNK_CHARS):
            yield start, heading, "\n".join(buf)
            buf = []
        if is_head:
            heading = s.lstrip("# ")[:120]
        if s:
            if not buf:
                start = no
            buf.append(line.rstrip("\r"))
    if buf:
        yield start, heading, "\n".join(buf)


def build(root: Path = ROOT, db: Path | None = None) -> Path:
    """Build a fresh index and move it into place in one step. Raises NoFTS5."""
    root = Path(root).resolve()
    db = Path(db) if db else root / INDEX_NAME
    files = source_files(root)
    fd, tmp = tempfile.mkstemp(prefix=db.name + ".", suffix=".tmp", dir=db.parent)
    os.close(fd)
    try:
        con = sqlite3.connect(tmp)
        try:
            try:
                con.execute(f"CREATE VIRTUAL TABLE docs USING {FTS_MODULE}"
                            "(path UNINDEXED, line UNINDEXED, context, body, tokenize='porter unicode61')")
            except sqlite3.OperationalError as e:
                if "no such module" in str(e):
                    raise NoFTS5(str(e)) from e
                raise
            con.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
            for rel, p in files:
                text = p.read_text(encoding="utf-8", errors="replace")
                con.executemany("INSERT INTO docs VALUES (?, ?, ?, ?)",
                                [(rel, no, f"{rel} {head}", body) for no, head, body in chunks(text, p.suffix)])
            con.execute("INSERT INTO meta VALUES ('fingerprint', ?)", (fingerprint(files),))
            con.commit()
        finally:
            con.close()
        os.replace(tmp, db)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return db


def ensure(root: Path = ROOT, db: Path | None = None) -> Path:
    """The index path, rebuilt first when it is missing, unreadable or older than the sources."""
    root = Path(root).resolve()
    db = Path(db) if db else root / INDEX_NAME
    if db.is_file():
        try:
            con = sqlite3.connect(db)
            try:
                row = con.execute("SELECT v FROM meta WHERE k = 'fingerprint'").fetchone()
            finally:
                con.close()
            if row and row[0] == fingerprint(source_files(root)):
                return db
        except sqlite3.DatabaseError:
            pass
    return build(root, db)


def neutralise(line: str) -> str:
    """One line made safe to show: invisible characters and URLs removed; instruction-like text is withheld whole."""
    t = "".join(" " if ch.isspace() else ch for ch in line if ch.isspace() or ch.isprintable())
    t = _URL.sub("[url]", " ".join(t.split()))
    # role prefixes may hide behind JSON quoting, so check the line and each quoted string in it
    parts = [t] + re.findall(r'"((?:[^"\\]|\\.)*)"', t)
    parts += [p.replace("\\n", "\n") for p in parts if "\\" in p]
    if any(memsafe.role_prefix(p) for p in parts) or memsafe._suspicious(unicodedata.normalize("NFC", t)):
        return "[withheld: instruction-like text]"
    return t


STOPWORDS = frozenset(
    "a an and any are as at be been but by can did do does for from had has have how i in is it its me my of on or our "
    "show tell that the their there they this to was we were what when where which who why will with you".split())


def terms(question: str) -> list[str]:
    """Search words; a hyphenated or dotted word (a date, a decimal) stays one phrase."""
    out = []
    for w in re.findall(r"\w+(?:[-.']\w+)*", question.lower()):
        if w not in STOPWORDS and len(w) > 1 and w not in out:
            out.append(w)
    return out[:MAX_TERMS]


def search(question: str, k: int = MAX_HITS, root: Path = ROOT, db: Path | None = None) -> list[dict]:
    """Best chunks first: most distinct search words matched (rare words count more), then bm25."""
    words = terms(question)
    if not words:
        return []
    k = max(1, min(k, MAX_HITS))
    con = sqlite3.connect(ensure(root, db))
    try:
        score: dict[int, float] = {}
        total = con.execute("SELECT count(*) FROM docs").fetchone()[0]
        for w in words:
            ids = [r[0] for r in con.execute("SELECT rowid FROM docs WHERE docs MATCH ?", (f'"{w}"',))]
            for i in ids:
                score[i] = score.get(i, 0.0) + math.log(1 + total / len(ids))
        if not score:
            return []
        query = " OR ".join(f'"{w}"' for w in words)
        rank = dict(con.execute("SELECT rowid, bm25(docs, 0, 0, 1.0, 2.0) FROM docs WHERE docs MATCH ?", (query,)))
        best = sorted(score, key=lambda i: (-(score[i] - 0.3 * rank[i]), i))[:k]
        hits = []
        for i in best:
            path, line, body = con.execute("SELECT path, line, body FROM docs WHERE rowid = ?", (i,)).fetchone()
            hits.append({"path": path, "line": line, "body": body, "words": words})
        return hits
    finally:
        con.close()
