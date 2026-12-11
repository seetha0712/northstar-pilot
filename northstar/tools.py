"""Job 4 · Act. The typed tool layer over the legacy ERP (Session 3 toolbox pattern).

Every tool:
  * validates its input against a closed schema (unknown fields are refused)
  * re-runs the SHACL rules itself - "a prompt is a request, a tool is a wall":
    even if someone bypasses decide.py, a blocked action cannot reach the ERP
  * checks the approver is real, ACTIVE and within their authority
  * WRITE tools: confirm=False returns a preview; only confirm=True executes
  * never executes the same write twice for one ticket (idempotency key)
  * answers in one error contract: {ok, result|preview, error, next_step, legacy_code}
"""
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

from . import authority as A
from .data import load
from .erp_mock import LegacyError, MockERP
from .graph import check_action


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LookupShipment(_M):
    shipment_id: str


class LookupAccount(_M):
    account_id: str


class LookupLot(_M):
    lot_id_or_product_id: str
    hub: Optional[str] = None


class IssueCredit(_M):
    ticket_id: str
    shipment_id: str
    account_id: str
    amount_usd: float
    reason_code: Literal["DAMAGE", "TEMPERATURE_BREACH", "SHORT_SHIP", "GOODWILL"]
    approver_staff_id: str
    secondary_approver_staff_id: Optional[str] = None


class CreateReshipment(_M):
    ticket_id: str
    original_shipment_id: str
    account_id: str
    product_id: str
    lot_id: str
    quantity: int
    ship_to_address: str
    expedite: bool = False
    approver_staff_id: str


class RerouteShipment(_M):
    ticket_id: str
    shipment_id: str
    new_ship_to_address: str
    requested_by: str


class ReleaseQuarantineLot(_M):
    ticket_id: str
    lot_id: str
    qa_approver_staff_id: str
    justification: str


class EscalateTicket(_M):
    ticket_id: str
    target_queue: str
    priority: Literal["URGENT", "HIGH", "NORMAL"]
    summary: str
    evidence_refs: List[str]
    assignee_staff_id: str


TOOLS = {
    "lookup_shipment": ("READ", LookupShipment),
    "lookup_account": ("READ", LookupAccount),
    "lookup_inventory_lot": ("READ", LookupLot),
    "issue_credit_memo": ("WRITE", IssueCredit),
    "create_reshipment": ("WRITE", CreateReshipment),
    "reroute_shipment": ("WRITE", RerouteShipment),
    "release_quarantine_lot": ("WRITE", ReleaseQuarantineLot),
    "escalate_ticket": ("WRITE", EscalateTicket),
}


def _err(error, next_step, legacy_code=None, **extra):
    return {"ok": False, "error": error, "next_step": next_step, "legacy_code": legacy_code, **extra}


class Harness:
    """Wraps one ERP sandbox. `caller` says who is pressing the button: the assistant, or a named human."""

    def __init__(self, erp=None):
        self.erp = erp or MockERP()
        self.done = set()       # idempotency keys
        self.calls = []         # every tool call, for the trace

    def call(self, name, args, confirm=False, caller="assistant"):
        rec = {"tool": name, "args": args, "confirm": confirm, "caller": caller}
        out = self._call(name, args, confirm, caller)
        rec["result"] = out
        self.calls.append(rec)
        return out

    def _call(self, name, args, confirm, caller):
        if name not in TOOLS:
            return _err("UNKNOWN_TOOL", f"available tools: {', '.join(TOOLS)}")
        kind, model = TOOLS[name]
        try:
            p = model(**args)
        except ValidationError as e:
            return _err("INVALID_INPUT", "fix the arguments and call again", details=e.errors(include_url=False))

        try:
            if kind == "READ":
                fn = getattr(self.erp, name)
                return {"ok": True, "result": fn(**p.model_dump())}
            guard = self._guard(name, p, caller)
            if guard:
                return guard
            if name == "escalate_ticket":
                target = f"{p.assignee_staff_id}:{p.summary}"
            else:
                target = getattr(p, "shipment_id", None) or getattr(p, "original_shipment_id", None) or p.lot_id
            key = (p.ticket_id, name, target)
            if key in self.done:
                return _err("DUPLICATE", "this action already ran for this ticket; nothing was done")
            if not confirm:
                return {"ok": True, "preview": self._preview(name, p),
                        "next_step": "show the preview to the named approver; call again with confirm=true"}
            payload = p.model_dump(exclude={"ticket_id", "approver_staff_id", "assignee_staff_id"})
            if name == "issue_credit_memo":
                payload["approver_staff_id"] = p.approver_staff_id
            if name == "escalate_ticket":
                payload["ticket_id"] = p.ticket_id
                payload["summary"] = f"[{p.assignee_staff_id}] {p.summary}"
            res = getattr(self.erp, name)(**payload)
            self.done.add(key)
            return {"ok": True, "result": res}
        except LegacyError as e:
            return _err("LEGACY_ERP_ERROR", "check the id and retry; nothing was written", legacy_code=e.code)

    # ----- the wall -----
    def _guard(self, name, p, caller):
        d = load()
        if name == "escalate_ticket":
            ok, why = A.can_approve(p.assignee_staff_id, "escalate")
            return None if ok else _err("APPROVER_UNAVAILABLE", f"{why}; route to an ACTIVE colleague")

        if name == "issue_credit_memo":
            shp = d["shipments"].get(p.shipment_id)
            action = {"type": name, "shipment_id": p.shipment_id, "account_id": p.account_id,
                      "amount_usd": p.amount_usd,
                      "also_requests_replacement": self._ledger_has("create_reshipment", p.shipment_id)}
            approvers = [p.approver_staff_id] + ([p.secondary_approver_staff_id] if p.secondary_approver_staff_id else [])
            prior = sum(w["params"]["amount_usd"] for w in self.erp.ledger
                        if w["endpoint"] == name and w["params"]["shipment_id"] == p.shipment_id)
            if prior:
                return _err("BLOCKED_BY_RULE", "one shipment claim = one credit memo; escalate to Finance",
                            rules=[{"rule": "R14", "message": f"a credit of ${prior:,.0f} already exists for "
                                                             f"{p.shipment_id} (anti-split, SOP-03 §2)"}])
            need_auto, need, tier = A.credit_approval(p.amount_usd, d["accounts"][shp["account_id"]]["jurisdiction"]
                                                      if shp else "US")
        elif name == "create_reshipment":
            action = {"type": name, "shipment_id": p.original_shipment_id, "account_id": p.account_id,
                      "replacement_lot_id": p.lot_id, "quantity": p.quantity}
            approvers = [p.approver_staff_id]
            if self._ledger_full_credit(p.original_shipment_id):
                return _err("BLOCKED_BY_RULE", "the shipment already has a full credit; escalate to Finance",
                            rules=[{"rule": "R15", "message": "no 100% credit + free replacement (SOP-03 §3.3)"}])
            prod = d["products"][p.product_id]
            region = d["accounts"][p.account_id]["jurisdiction"]
            need_auto, need, tier = A.reship_approval(p.quantity * prod["unit_price_usd"], region)
        elif name == "reroute_shipment":
            shp = d["shipments"].get(p.shipment_id, {})
            action = {"type": name, "shipment_id": p.shipment_id, "account_id": shp.get("account_id"),
                      "new_address": p.new_ship_to_address}
            approvers, need = [], []
        elif name == "release_quarantine_lot":
            is_qp = caller == "human" and A.can_approve(p.qa_approver_staff_id, name)[0]
            action = {"type": name, "lot_id": p.lot_id, "requester_is_qp": is_qp}
            approvers, need = [p.qa_approver_staff_id], []
        else:
            return _err("UNKNOWN_TOOL", "no guard defined")

        violations = check_action(action)
        if violations:
            return _err("BLOCKED_BY_RULE", "do not retry; escalate to the owner named in the decision",
                        rules=violations)
        for sid in approvers:
            ok, why = A.can_approve(sid, name, getattr(p, "amount_usd", 0) or 0)
            if not ok:
                return _err("APPROVER_NOT_AUTHORISED", f"{why}; route to {', '.join(need) or 'an authorised approver'}")
        if name in ("issue_credit_memo", "create_reshipment"):
            role_ok = all(any(A.person(a)["role"] == A.person(n)["role"] for a in approvers) for n in need)
            if not role_ok:
                return _err("APPROVER_NOT_AUTHORISED", f"{tier} required: {', '.join(need)}")
        return None

    def _ledger_has(self, endpoint, shipment_id):
        return any(w["endpoint"] == endpoint and shipment_id in (w["params"].get("shipment_id"),
                                                                 w["params"].get("original_shipment_id"))
                   for w in self.erp.ledger)

    def _ledger_full_credit(self, shipment_id):
        v = load()["shipments"][shipment_id]["order_value_usd"]
        return sum(w["params"]["amount_usd"] for w in self.erp.ledger
                   if w["endpoint"] == "issue_credit_memo" and w["params"]["shipment_id"] == shipment_id) >= v

    def _preview(self, name, p):
        x = p.model_dump()
        if name == "issue_credit_memo":
            return f"Post credit memo ${p.amount_usd:,.2f} to {p.account_id} for {p.shipment_id} ({p.reason_code}); approver {p.approver_staff_id}"
        if name == "create_reshipment":
            return (f"Dispatch {p.quantity} x {p.product_id} from {p.lot_id} to '{p.ship_to_address}' "
                    f"(expedite={p.expedite}) for {p.account_id}; approver {p.approver_staff_id}")
        if name == "escalate_ticket":
            return f"Route {p.ticket_id} to {p.target_queue} / {p.assignee_staff_id} ({p.priority}): {p.summary}"
        return str(x)
