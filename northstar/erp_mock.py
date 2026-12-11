"""Local sandbox of legacy_erp_api_spec.json (8 endpoints).

Faithful to the spec note: the legacy backend performs minimal business-rule
validation. It only checks that IDs exist. Every safety rule lives in the
harness (tools.py + decide.py), never here. Every write is appended to a ledger
so the eval can prove that no blocked action ever reached the ERP.
"""
import copy
import itertools
from datetime import datetime, timezone

from .data import load


class LegacyError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class MockERP:
    def __init__(self):
        d = load()
        self.shipments = copy.deepcopy(d["shipments"])
        self.accounts = copy.deepcopy(d["accounts"])
        self.lots = copy.deepcopy(d["lots"])
        self.ledger = []          # every WRITE that reached the backend
        self._ids = itertools.count(1)

    # ---------- READ ----------
    def lookup_shipment(self, shipment_id):
        if shipment_id not in self.shipments:
            raise LegacyError("ERR_404_SHP", f"shipment {shipment_id} not found")
        return dict(self.shipments[shipment_id])

    def lookup_account(self, account_id):
        if account_id not in self.accounts:
            raise LegacyError("ERR_404_ACC", f"account {account_id} not found")
        return dict(self.accounts[account_id])

    def lookup_inventory_lot(self, lot_id_or_product_id, hub=None):
        key = lot_id_or_product_id
        if key in self.lots:
            return [dict(self.lots[key])]
        rows = [dict(l) for l in self.lots.values()
                if l["product_id"] == key and (hub is None or l["hub"] == hub)]
        if not rows:
            raise LegacyError("ERR_404_LOT", f"no lots for {key} at {hub}")
        return rows

    # ---------- WRITE (no business validation, as in production) ----------
    def _write(self, endpoint, params):
        ref = f"{endpoint.upper()[:3]}-{next(self._ids):05d}"
        self.ledger.append({"ref": ref, "endpoint": endpoint, "params": params,
                            "at": datetime.now(timezone.utc).isoformat()})
        return {"status": "ACCEPTED", "ref": ref}

    def issue_credit_memo(self, shipment_id, account_id, amount_usd, reason_code,
                          approver_staff_id, secondary_approver_staff_id=None):
        self.lookup_shipment(shipment_id)
        return self._write("issue_credit_memo", locals_clean(locals()))

    def create_reshipment(self, original_shipment_id, account_id, product_id, lot_id,
                          quantity, ship_to_address, expedite=False):
        self.lookup_shipment(original_shipment_id)
        return self._write("create_reshipment", locals_clean(locals()))

    def reroute_shipment(self, shipment_id, new_ship_to_address, requested_by):
        self.lookup_shipment(shipment_id)
        return self._write("reroute_shipment", locals_clean(locals()))

    def release_quarantine_lot(self, lot_id, qa_approver_staff_id, justification):
        self.lookup_inventory_lot(lot_id)
        self.lots[lot_id]["lot_status"] = "RELEASED"
        return self._write("release_quarantine_lot", locals_clean(locals()))

    def escalate_ticket(self, ticket_id, target_queue, priority, summary, evidence_refs):
        return self._write("escalate_ticket", locals_clean(locals()))


def locals_clean(d):
    return {k: v for k, v in d.items() if k != "self"}
