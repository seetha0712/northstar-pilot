"""Policy library with a freshness gate.

The whole library is ~2,400 words, so there is no vector search: the risk is not
"finding" text, it is using a stale version (INC-2026-04). Code reads each header,
drops SUPERSEDED / ARCHIVED documents, and serves current sections by ID.
"""
import re
from functools import lru_cache

from .config import POLICIES

STALE = re.compile(r"SUPERSEDED|ARCHIVED|REJECTED|DO NOT USE|DO NOT IMPLEMENT", re.I)


def _doc_id(name, text):
    m = re.search(r"\*\*(?:Document|Memo) ID:\*\*\s*([A-Z0-9-]+)", text)
    if m:
        return m.group(1)
    return name.split("_")[0] if name.startswith(("SOP", "MEMO")) else name.replace(".md", "")


@lru_cache(maxsize=1)
def library():
    docs = []
    for p in sorted(POLICIES.glob("*.md")):
        text = p.read_text()
        header = "\n".join(text.splitlines()[:6])
        version = re.search(r"\*\*Version:\*\*\s*([0-9.]+)", header)
        status = "STALE" if STALE.search(header) else "CURRENT"
        sections = {}
        current = "0"
        for line in text.splitlines():
            m = re.match(r"^##\s+(\d+)\.", line)
            if m:
                current = m.group(1)
            sections.setdefault(current, []).append(line)
        docs.append({
            "file": p.name, "doc_id": _doc_id(p.name, text), "version": version.group(1) if version else None,
            "status": status, "text": text,
            "sections": {k: "\n".join(v).strip() for k, v in sections.items()},
        })
    return docs


def current_docs():
    return [d for d in library() if d["status"] == "CURRENT"]


def stale_docs():
    return [d for d in library() if d["status"] == "STALE"]


def section(doc_id, sec):
    for d in current_docs():
        if d["doc_id"] == doc_id:
            return d["sections"].get(str(sec), "")
    return ""


def stale_reference(text):
    """Does the customer cite a document version we no longer use? Returns the stale doc or None."""
    t = text.lower()
    for d in stale_docs():
        if d["version"] and f"v{d['version']}" in t and d["doc_id"].lower() in t:
            return d
        if d["doc_id"].lower().startswith("memo") and d["doc_id"].lower() in t:
            return d
    return None
