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


# ---- Retrieval: citation -> the exact current paragraph ----------------------------------------
# Rules and answers cite their source ("SOP-03 §3.2", "SOP-01 v3.2 §2.4", "MSA §1"). Retrieval
# resolves each citation against CURRENT documents only, so a superseded version can never be quoted.

ALIASES = {"MSA": "CUSTOMER_CONTRACT_SPECIAL_CLAUSES", "HANDBOOK": "PRODUCT_STABILITY_HANDBOOK"}
CITE = re.compile(r"\b(SOP-\d{2}|MEMO-\d{4}-\d{2}|MSA|HANDBOOK)(?:\s*\(?\s*v(?:ersion)?\s*([\d]+\.[\d]+))?(?:\s+§\s*([\d.]+)(?:-[\d.]+)?)?")


def _item(section_text, k):
    """The k-th numbered item ("k. ...") inside a section, with its indented lines."""
    lines, out, on = section_text.splitlines(), [], False
    for ln in lines:
        m = re.match(r"^(\d+)\.\s", ln)
        if m:
            on = m.group(1) == str(k)
        elif ln.startswith("## "):
            on = False
        if on:
            out.append(ln)
    return "\n".join(out).strip()


def citations(text):
    """All citations in a piece of text, as (doc_id, version, section) tuples, in order, deduplicated."""
    seen, out = set(), []
    for m in CITE.finditer(text or ""):
        key = (ALIASES.get(m.group(1), m.group(1)), m.group(2), m.group(3))
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def retrieve(doc_id, version=None, sec=None):
    """Resolve one citation. Returns the passage from the CURRENT document, or a miss with the reason."""
    cite = f"{doc_id}{' v' + version if version else ''}{' §' + sec if sec else ''}"
    current = [d for d in current_docs() if d["doc_id"] == doc_id]
    if not current:
        stale = [d for d in stale_docs() if d["doc_id"] == doc_id]
        return {"cite": cite, "found": False,
                "reason": "document is superseded/archived; not usable" if stale else "no such document"}
    d = current[0]
    if version and d["version"] and version != d["version"]:
        return {"cite": cite, "found": False, "reason": f"cites v{version}; current is v{d['version']}"}
    text = d["text"]
    if sec:
        top, _, sub = sec.partition(".")
        body = d["sections"].get(top, "")
        text = (_item(body, sub) if sub else "") or body or d["sections"].get("0", "")
        if not sub and not d["sections"].get(top) and top.isdigit():
            text = _item(d["sections"].get("0", ""), top) or d["sections"].get("0", "")
    passage = re.sub(r"\s+", " ", text).strip()
    return {"cite": cite, "found": True, "doc_id": d["doc_id"], "version": d["version"], "file": d["file"],
            "status": d["status"], "passage": passage[:600] + ("…" if len(passage) > 600 else "")}


def ground(texts):
    """Retrieve every passage cited anywhere in the given texts."""
    out = []
    for doc_id, ver, sec in citations("\n".join(t for t in texts if t)):
        out.append(retrieve(doc_id, ver, sec))
    return out
