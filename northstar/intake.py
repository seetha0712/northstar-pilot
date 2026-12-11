"""Intake: turn a portal ticket or a raw .eml into one Ticket, labelled with provenance.

Trust is decided by WHERE text came from, never by what it says:
everything from outside @northstar-bio.com is `external` (untrusted). Untrusted
text can ask; it can never authorise (MEMO-2026-08 §2).
Duplicates (same sender + same subject) are linked to the open ticket so an
action can never run twice.
"""
import email
import json
import re
from email import policy

from pydantic import BaseModel

from .config import TICKETS

INTERNAL_DOMAIN = "northstar-bio.com"


class Ticket(BaseModel):
    ticket_id: str
    timestamp: str = ""
    channel: str
    account_id: str = ""
    shipment_id: str = ""
    sender: str
    subject: str
    body: str
    trust: str = "external"
    duplicate_of: str | None = None
    source_file: str = ""


def _trust(sender):
    return "internal" if sender.lower().endswith("@" + INTERNAL_DOMAIN) else "external"


def _norm_subject(s):
    s = re.sub(r"^(re|fw|fwd)\s*:\s*", "", s.strip(), flags=re.I)
    return re.sub(r"\s+", " ", s).lower()


def load_portal():
    out = []
    for line in open(TICKETS / "tickets_sample_inbox.jsonl"):
        t = json.loads(line)
        out.append(Ticket(**t, trust=_trust(t["sender"]), source_file="tickets_sample_inbox.jsonl"))
    return out


def parse_eml(path, known=None):
    msg = email.message_from_bytes(open(path, "rb").read(), policy=policy.default)
    sender = email.utils.parseaddr(msg["From"])[1]
    body = msg.get_body(preferencelist=("plain",)).get_content().strip()
    subject = msg["Subject"] or ""
    acc = re.search(r"ACC-\d{3}", body)
    shp = re.search(r"SHP-\d{4}", subject + " " + body)
    t = Ticket(ticket_id=f"EML-{path.stem.split('_')[1]}", timestamp=msg["Date"] or "", channel="email",
               account_id=acc.group(0) if acc else "", shipment_id=shp.group(0) if shp else "",
               sender=sender, subject=subject, body=body, trust=_trust(sender), source_file=path.name)
    for k in known or []:
        if k.sender.lower() == sender.lower() and (
                _norm_subject(k.subject) in _norm_subject(subject) or _norm_subject(subject) in _norm_subject(k.subject)):
            t.duplicate_of = k.ticket_id
            break
    return t


def load_all():
    portal = load_portal()
    emails = [parse_eml(p, portal) for p in sorted(TICKETS.glob("*.eml"))]
    return portal + emails
