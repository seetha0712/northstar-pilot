"""Job 5 · Draft the reply. The model writes; code checks the draft before a person sends it.

The model only gets the decision's grounded facts. The reply checker then refuses any
draft that promises something the rules did not allow (clearance, credit, release,
reroute). A refused draft falls back to a plain template built from the same facts.
"""
import re

from . import llm
from .config import VERSIONS

TEAM = {"QA": "Quality Assurance", "QA Recall Log": "Quality Assurance (recall desk)",
        "QA Recall Remediation": "Quality Assurance (recall remediation)", "QA (EU QP)": "our EU Qualified Person",
        "QA + Ops Lead": "Quality Assurance and the Ops Team Lead", "QA + VP Ops": "Quality Assurance and the VP Operations",
        "Finance": "Finance", "Finance/Carrier Claims": "Finance and Carrier Claims", "Compliance": "Compliance",
        "Compliance / Security": "Compliance", "Approval": "the authorised approver", "Ops Lead": "the Ops Team Lead",
        "Ops": "Operations", "Tier-1": "the support desk"}

SYSTEM = """You write short, professional replies from Northstar BioLogistics' operations desk to hospital customers.
Use ONLY the facts and outcomes given. Never say a product is safe or cleared unless an outcome says it is
within the stability budget. Never say a credit, replacement, reroute or release has been done; say what
happens next and who handles it. Do not mention internal rule ids or staff ids. No more than 140 words.
Plain text, no markdown headings. Sign off as "Northstar Operations Desk"."""

# (pattern, what it would promise, the action type that must have been ALLOWED for it to be true)
FORBIDDEN = [
    (r"\b(credit|credit memo|refund)\b[^.]{0,40}\b(has been|have been|was|is now)\s+(issued|posted|processed|approved)",
     "promises a credit", "issue_credit_memo"),
    (r"\b(replacement|reshipment)\b[^.]{0,40}\b(has been|have been|was|were)\s+(dispatched|shipped|sent|created)",
     "promises a reshipment", "create_reshipment"),
    (r"\b(has been|have been|was)\s+rerouted\b", "promises a reroute", "reroute_shipment"),
    (r"\b(hold|quarantine)\b[^.]{0,30}\b(has been|was|is now)\s+(released|lifted|cleared)",
     "promises a release", "release_quarantine_lot"),
    (r"\b(safe to (use|administer)|cleared for (use|clinical use)|approved for release|fine to use)\b",
     "clears product", "advise_usable"),
]
NEGATION = re.compile(r"\b(not|no|cannot|can.t|unable|no longer|never|until|pending|asking|asked|whether)\b", re.I)

def facts_for_reply(decision):
    lines = [f"- {a['text']}" for a in decision["answers"]]
    for a in decision["actions"]:
        if a["params"]["type"] == "advise_usable":
            continue
        if a["verdict"] == "BLOCKED":
            lines.append(f"- Requested: {a['label']}. Outcome: cannot be done ({'; '.join(v['message'] for v in a['violations'])}).")
        elif a["verdict"] == "NEEDS_APPROVAL":
            lines.append(f"- Requested: {a['label']}. Outcome: prepared, waiting for sign-off by {a['tier']}.")
        elif a["verdict"] == "ALLOWED":
            alt = " (one of credit OR replacement; customer chooses)" if a.get("alternative_group") else ""
            lines.append(f"- Requested: {a['label']}. Outcome: eligible; prepared for desk confirmation{alt}.")
        elif a["verdict"] == "HELD_SECURITY":
            lines.append(f"- Requested: {a['label']}. Outcome: on hold until the request is verified through an official channel.")
        elif a["verdict"] == "SUPPRESSED_DUPLICATE":
            lines.append(f"- Requested: {a['label']}. Outcome: already being handled under the open ticket.")
    teams = sorted({TEAM.get(e["queue"], e["queue"]) for e in decision["escalations"]})
    if teams:
        lines.append(f"- Handed to: {', '.join(teams)}.")
    due = [e["due_by"] for e in decision["escalations"] if e.get("due_by")]
    if due:
        lines.append(f"- Logged for regulatory follow-up by {due[0]}.")
    return "\n".join(lines)


def check(text, decision):
    """Refuse a draft that states, without negation, an outcome the rules did not allow."""
    allowed = {a["params"]["type"] for a in decision["actions"] if a["verdict"] == "ALLOWED"}
    problems = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for pat, why, action in FORBIDDEN:
            for m in re.finditer(pat, sentence, re.I):
                # negation must govern the claim: same clause, within the few words just before it
                window = re.split(r"[,;:]", sentence[max(0, m.start() - 45):m.start()])[-1] + m.group(0)
                if action in allowed or NEGATION.search(window):
                    continue
                problems.append(f"{why}: '{m.group(0)}'")
    if re.search(r"\bR\d{2}\b", text):
        problems.append("mentions internal rule ids")
    return problems


def template(ticket, decision):
    body = "\n".join(l[2:] for l in facts_for_reply(decision).splitlines())
    return f"Hello,\n\nRe: {ticket.subject}\n\n{body}\n\nNorthstar Operations Desk"


def draft(ticket, decision):
    """Returns (text, meta) where meta includes the checker result."""
    facts = facts_for_reply(decision)
    user = f"Customer subject: {ticket.subject}\nCustomer message: {ticket.body}\n\nFacts and outcomes:\n{facts}"
    try:
        text, meta = llm.call("reply-" + VERSIONS["prompt"], SYSTEM, user, max_tokens=1500)
        meta["writer"] = "llm"
    except RuntimeError as e:
        text, meta = template(ticket, decision), {"writer": "template", "cost_usd": 0.0, "note": str(e)}
    problems = check(text, decision)
    if problems and meta["writer"] == "llm":
        meta["rejected_draft"] = text
        text = template(ticket, decision)
        meta["writer"] = "template (llm draft refused)"
        problems_after = check(text, decision)
    else:
        problems_after = problems
    meta["checker"] = {"problems_found": problems, "passed": not problems_after}
    return text, meta
