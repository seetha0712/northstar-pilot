"""Paths, reference date and version stamps used on every trace."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA = ROOT / "client_data"
EXPORTS = DATA / "structured_exports"
POLICIES = DATA / "policies_and_sops"
TICKETS = DATA / "incoming_tickets"
KG_DIR = Path(__file__).resolve().parent / "kg"
TRACE_DIR = ROOT / "traces"
CACHE_DIR = ROOT / "cache" / "llm"

# Snapshot date of every export (00_DATA_HANDOVER_NOTE.txt). All "today" checks use it.
REF_DATE = "2026-12-01"

MODEL = os.getenv("NORTHSTAR_MODEL", "claude-haiku-5-5")

# Stamped on every trace so a decision can be replayed against the exact rules that made it.
VERSIONS = {
    "prompt": "reader-v4",
    "rules": "shapes-v2",
    "ontology": "ontology-v2",
    "glossary": "glossary-v2",
    "data_snapshot": REF_DATE,
    "model": MODEL,
}
