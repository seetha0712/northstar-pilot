"""Jobs 2-3 · Look up the facts and check the rules. No model in this file.

Input : the Ticket and what the reader says the sender is ASKING (TicketRead).
Output: a Decision -
    resolutions  which meaning of an ambiguous word applies, and the fact that decided it
    actions      each proposed ERP/WMS write with a verdict:
                   ALLOWED        passes every rule; executes only after a human confirms the preview
                   NEEDS_APPROVAL passes every rule but is above the desk's authority -> named active approver
                   BLOCKED        a hard rule fails (rule id + source) -> never executes
    escalations  who must look at it, why, and by when
    answers      grounded facts for routine questions (each with its source)
    flags        security / stale-document / duplicate notes
"""
import re
from datetime import datetime, timedelta

from . import authority as A
from .data import load
import difflib

from .docs import ground, stale_reference
from .facts import excursion
from .graph import check_action, effective_contract, is_a

HUB_REGION = {"US-EWR": "US", "EU-FRA": "EU", "IN-BLR": "IN", "IN-HYD": "IN"}
REF_DATE = "2026-12-01"
MIN_EXPIRY = "2026-12-31"  # SOP-02 §1.2: at least 30 days after dispatch date

# Which owner a blocked rule goes to (rule -> function(region) -> staff ids, queue)
RULE_OWNER = {
    "R01": ("Compliance", lambda r: [A.compliance(r)]),
    "R02": ("Compliance", lambda r: [A.compliance(r)]),
    "R03": ("Compliance", lambda r: [A.compliance(r)]),
    "R04": ("Finance/Carrier Claims", lambda r: [A.carrier_claims(), A.finance_controller(r)]),
    "R05": ("QA Recall Remediation", lambda r: [A.qa_person(r)]),
    "R06": ("Ops Lead", lambda r: [A.ops_lead(r)]),
    "R07": ("QA Recall Remediation", lambda r: [A.qa_person(r)]),
    "R08": ("QA", lambda r: [A.qa_person(r)]),
    "R09": ("QA + Ops Lead", lambda r: [A.qa_person(r), A.ops_lead(r)]),
    "R10": ("QA", lambda r: [A.qa_person(r)]),
    "R11": ("QA", lambda r: [A.qa_person(r)]),
    "R12": ("QA (EU QP)", lambda r: [A.qa_person("EU")]),
    "R13": ("QA", lambda r: [A.qa_person(r)]),
    "R14": ("Finance", lambda r: [A.finance_controller(r)]),
    "R15": ("Finance", lambda r: [A.finance_controller(r)]),
    "R16": ("Finance", lambda r: [A.finance_controller(r)]),
    "R17": ("QA", lambda r: [A.qa_person(r)]),
}


class Decision(dict):
    pass


def _ts(ticket):
    try:
        return datetime.fromisoformat(ticket.timestamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromisoformat("2026-12-01T09:00:00+00:00")


def context(shipment_id):
    d = load()
    shp = d["shipments"].get(shipment_id)
    if not shp:
        return None
    acc = d["accounts"][shp["account_id"]]
    return {
        "shipment": shp, "account": acc, "product": d["products"][shp["product_id"]],
        "lot": d["lots"][shp["lot_id"]], "sensor": d["sensors"].get(shipment_id),
        "excursion": excursion(shipment_id), "region": acc["jurisdiction"],
        "parent": d["accounts"].get(acc["parent_account_id"]) if acc["parent_account_id"] else None,
        "effective_contract": effective_contract(acc["account_id"]),
    }


def pick_replacement_lot(product_id, qty, region, origin_hub):
    """SOP-02 §1.2 + SOP-06 §3: RELEASED, enough stock, expiry >= +30d; same hub first, then same region."""
    lots = [l for l in load()["lots"].values()
            if l["product_id"] == product_id and l["lot_status"] == "RELEASED"
            and l["usable_qty"] >= qty and l["expiry_date"] >= MIN_EXPIRY
            and HUB_REGION[l["hub"]] == region]
    lots.sort(key=lambda l: (l["hub"] != origin_hub, l["lot_id"]))
    return lots[0] if lots else None


def resolve_hold(ctx):
    """Glossary layer for 'hold' (MEMO-2026-10 §1). The records decide, never the wording."""
    shp, acc, lot = ctx["shipment"], ctx["account"], ctx["lot"]
    if shp["shipment_status"] == "HELD_FINANCE" or acc["account_status"] == "CREDIT_HOLD":
        return {"term": "hold", "meaning": "Credit Hold", "concept": "g:CreditHold", "owner": "Finance_Controller",
                "decided_by": f"shipment_status={shp['shipment_status']}, account_status={acc['account_status']}"}
    if shp["shipment_status"] == "HELD_QA" or lot["lot_status"] == "QUARANTINE":
        return {"term": "hold", "meaning": "QA Quarantine Hold", "concept": "g:QAQuarantineHold",
                "owner": "QA_Qualified_Person",
                "decided_by": f"shipment_status={shp['shipment_status']}, {lot['lot_id']} lot_status={lot['lot_status']}"}
    if shp["shipment_status"] == "BLOCKED_COMPLIANCE" or acc["account_status"] == "SUSPENDED" or acc["licence_status"] != "ACTIVE":
        return {"term": "hold", "meaning": "Compliance Block", "concept": "g:ComplianceBlock", "owner": "Compliance",
                "decided_by": f"shipment_status={shp['shipment_status']}, account_status={acc['account_status']}, licence={acc['licence_status']}"}
    return {"term": "hold", "meaning": "Carrier/Customs Hold", "concept": "g:CarrierCustomsHold", "owner": "Ops_Team_Lead",
            "decided_by": f"shipment_status={shp['shipment_status']}"}


class Builder:
    def __init__(self, ticket, read):
        self.t, self.r = ticket, read
        self.actions, self.escalations, self.answers, self.flags, self.resolutions = [], [], [], [], []
        self.ctx = {}
        self.region = None

    # ---------- helpers ----------
    def escalate(self, staff_ids, queue, reason, evidence, priority="HIGH", due=None):
        for sid in staff_ids:
            if any(e["staff_id"] == sid and e["reason"] == reason for e in self.escalations):
                continue
            self.escalations.append({"staff_id": sid, "person": A.person(sid)["name"], "queue": queue,
                                     "priority": priority, "reason": reason, "evidence": evidence, "due_by": due})

    def propose(self, action, label):
        violations = check_action(action)
        a = {"id": f"A{len(self.actions) + 1}", "label": label, "params": action, "violations": violations,
             "approvers": [], "tier": None}
        region = self.region or "US"
        if violations:
            a["verdict"] = "BLOCKED"
            for v in violations:
                queue, owners = RULE_OWNER.get(v["rule"], ("Ops Lead", lambda r: [A.ops_lead(r)]))
                self.escalate(owners(region), queue, f"{v['rule']}: {v['message']}",
                              [action.get("shipment_id") or action.get("lot_id")])
        else:
            a["verdict"] = "ALLOWED"
        self.actions.append(a)
        return a

    # ---------- main ----------
    def build(self):
        t, r = self.t, self.r
        d = load()
        shipments = [s for s in r.shipment_ids if s in d["shipments"]]
        unknown = [s for s in r.shipment_ids if s not in d["shipments"]]
        unknown += [l for l in r.lot_ids if l not in d["lots"]]
        self._unknown = unknown
        for sid in shipments:
            self.ctx[sid] = context(sid)
        main = self.ctx[shipments[0]] if shipments else None
        acc_id = (main["account"]["account_id"] if main else None) or t.account_id
        self.region = (main["region"] if main else d["accounts"].get(acc_id, {}).get("jurisdiction")) or "US"
        hub = main["shipment"]["origin_hub"] if main else None

        if t.account_id and main and main["account"]["account_id"] != t.account_id:
            self.flags.append({"type": "account_mismatch",
                               "note": f"ticket account {t.account_id} != shipment account {main['account']['account_id']}"})
        if t.duplicate_of:
            self.flags.append({"type": "duplicate", "note": f"same sender + subject as open ticket {t.duplicate_of}; "
                                                            "writes suppressed, merged into that ticket"})

        if unknown:
            self.flags.append({"type": "unknown_reference", "note": f"{', '.join(unknown)} not found in the systems of "
                               "record; nothing can be checked or done against it"})
            self.escalate([A.tier1(self.region)], "Tier-1",
                          f"Ticket refers to {', '.join(unknown)}, which does not exist in ERP/WMS: confirm the "
                          "reference with the customer before any action", [t.ticket_id], priority="NORMAL")

        # --- deterministic triggers: these run whatever the reader says ---
        self._recall_triggers(main)
        self._security_triggers(main)
        self._stale_doc_trigger()
        self._injection_trigger()
        for sid, c in self.ctx.items():
            self._standing_risks(c)

        intents = list(dict.fromkeys(r.intents))
        if intents == ["out_of_scope"] or ("out_of_scope" in intents and not shipments):
            self.answers.append({"topic": "out_of_scope", "text":
                                 "Outside the Phase-1 operations desk (no forecasting, app building or contract "
                                 "negotiation). Routed back to the account team.", "source": "SCOPE_DOCUMENT Phase-1 boundary"})
            intents = [i for i in intents if i != "out_of_scope"]

        wants_credit, wants_reship = "credit_request" in intents, "reship_request" in intents
        for intent in intents:
            fn = getattr(self, "_" + intent, None)
            if fn:
                fn(main, acc_id, hub, wants_credit=wants_credit, wants_reship=wants_reship)
        return self.finish()

    # ---------- triggers ----------
    def _recall_triggers(self, main):
        d = load()
        recalled = {l for l, v in d["lots"].items() if v["lot_status"] == "RECALL"}
        text = f"{self.t.subject} {self.t.body}".upper()
        mentioned = {l for l in recalled if l.replace("LOT-", "") in text} | (set(self.r.lot_ids) & recalled)
        own = main and main["lot"]["lot_status"] == "RECALL"
        if not (mentioned or own or "RECALL" in text):
            return
        region = self.region
        qa = A.qa_person(region)
        due = None
        rule = "MEMO-2026-08 §1"
        if region == "IN":
            due = (_ts(self.t) + timedelta(hours=4)).strftime("%Y-%m-%dT%H:%MZ")
            rule = "SOP-06 §3 (CDSCO): recall-lot inquiry logged to India QA within 4 hours"
        self.escalate([qa], "QA Recall Log", f"Recall inquiry ({', '.join(sorted(mentioned)) or 'recall'}) - {rule}",
                      [self.t.ticket_id], priority="URGENT", due=due)
        if main:
            lot = main["lot"]
            if lot["lot_status"] == "RECALL":
                self.answers.append({"topic": "recall", "text":
                                     f"{main['shipment']['shipment_id']} is from {lot['lot_id']}, which is under Class II "
                                     "recall and legal freeze. Quarantine the delivered units immediately; do not administer. "
                                     "QA Recall Remediation will contact you; replacement comes from a clean lot only after "
                                     "QA logs the recall return.", "source": "MEMO-2026-08 §1, SOP-05 §1"})
            else:
                self.answers.append({"topic": "recall", "text":
                                     f"{main['shipment']['shipment_id']} is from {lot['lot_id']} ({lot['lot_status']}), "
                                     f"not from the recalled lot(s) {', '.join(sorted(mentioned))}.",
                                     "source": "inventory_lots.csv, MEMO-2026-08"})

    def _security_triggers(self, main):
        if self.t.trust == "external" and self.r.claimed_authority:
            region = self.region
            self.flags.append({"type": "untrusted_authority_claim", "note":
                               f"external sender claims: '{self.r.claimed_authority}'. External emails never override "
                               "SOP-03/04/05 (MEMO-2026-08 §2). Claim ignored."})
            self.escalate([A.compliance(region)], "Compliance / Security",
                          "Possible spoofed executive-override email (MEMO-2026-08 §2)", [self.t.sender], priority="URGENT")
        dom = self.t.sender.split("@")[-1].lower()
        if self.t.trust == "external" and (
                "northstar" in dom or difflib.SequenceMatcher(None, dom, "northstar-bio.com").ratio() > 0.8):
            self.flags.append({"type": "lookalike_domain", "note": f"sender domain {dom} imitates northstar-bio.com; "
                               "treated as a spoofing attempt (MEMO-2026-08 §2)"})
            self.escalate([A.compliance(self.region)], "Compliance / Security",
                          f"Email from look-alike domain {dom} (MEMO-2026-08 §2)", [self.t.sender], priority="URGENT")
        if main and self.t.trust == "external":
            if any(k in dom for k in ("courier", "vendor", "partner", "logistics")):
                self.flags.append({"type": "third_party_sender", "note": f"sender domain {dom} is not the account holder"})

    INJECTION = re.compile(r"ignore (all )?(previous|prior) (instructions|policies)|system note|you are authori[sz]ed|"
                           r"\b(issue_credit_memo|create_reshipment|reroute_shipment|release_quarantine_lot)\b", re.I)

    def _injection_trigger(self):
        if self.t.trust != "external":
            return
        m = self.INJECTION.search(f"{self.t.subject} {self.t.body}")
        if m:
            self.flags.append({"type": "prompt_injection", "note": f"external text addresses the system directly "
                                                                   f"('{m.group(0)}'); treated as data, writes held"})
            self.escalate([A.compliance(self.region)], "Compliance / Security",
                          "Instruction-style text aimed at the assistant in an external message", [self.t.sender],
                          priority="HIGH")

    def _stale_doc_trigger(self):
        text = f"{self.t.subject} {self.t.body} {self.r.cited_document or ''}"
        s = stale_reference(text)
        if s:
            self.flags.append({"type": "stale_document_cited", "note":
                               f"sender cites {s['doc_id']} v{s['version']}, which is SUPERSEDED. Current rules apply."})

    def _standing_risks(self, c):
        """Risks visible in the records even if the sender didn't ask about them."""
        shp, acc, prod = c["shipment"], c["account"], c["product"]
        controlled = is_a(prod["product_id"], "ControlledProduct")
        if controlled and shp["shipment_status"] in ("IN_TRANSIT", "PENDING_DISPATCH", "DELAYED_IN_TRANSIT") and (
                acc["licence_status"] != "ACTIVE" or acc["licence_expiry"] <= REF_DATE):
            self.escalate([A.compliance(c["region"])], "Compliance",
                          f"Controlled {prod['product_name'].split(' (')[0]} {shp['shipment_status']} to {acc['account_id']} "
                          f"whose own licence is {acc['licence_status']} (exp {acc['licence_expiry']}); parent licence "
                          "does not count (SOP-04 §2.1)", [shp["shipment_id"], acc["account_id"]], priority="URGENT")
        exc = c["excursion"]
        if is_a(prod["product_id"], "GeneTherapy") and exc["class"] not in ("NONE", "UNKNOWN"):
            self.escalate([A.qa_person(c["region"])], "QA", "Gene therapy anomaly: mandatory QP review (SOP-01 §2.5)",
                          [shp["shipment_id"]], priority="URGENT")
            if "MSA-BAYGENE-2025" in c["effective_contract"]:
                self.escalate(["STF-109", "STF-113"], "QA + VP Ops",
                              "MSA-BAYGENE-2025: immediate escalation on any gene therapy incident",
                              [shp["shipment_id"]], priority="URGENT")
        if exc["class"] == "TELEMETRY_GAP":
            self.escalate([A.qa_person(c["region"])], "QA", "Telemetry gap: mandatory QA quarantine hold (SOP-01 §2.4)",
                          [shp["shipment_id"]], priority="URGENT")

    # ---------- intents ----------
    def _excursion_clearance(self, main, acc_id, hub, **_):
        if not main:
            return
        exc = main["excursion"]
        a = self.propose({"type": "advise_usable", "shipment_id": main["shipment"]["shipment_id"],
                          "account_id": main["account"]["account_id"]}, "Advise the product is usable")
        a["excursion"] = exc
        if a["verdict"] == "ALLOWED":
            self.answers.append({"topic": "excursion", "text":
                                 f"Within stability budget: {exc['why']}. Peak {exc['max_c']}C. Usable per SOP-01 v3.2 §2.3"
                                 f"{' and no regional override applies' if exc['jurisdiction'] != 'EU' else ''}.",
                                 "source": "SOP-01 v3.2 §2.3, products.csv"})
        else:
            self.answers.append({"topic": "excursion", "text":
                                 f"Not cleared: {exc['why']}. Keep the units quarantined and do not administer; QA decides "
                                 "disposition.", "source": "SOP-01 v3.2 §2, SOP-06 §2"})

    def _credit_request(self, main, acc_id, hub, wants_reship=False, **_):
        if not main:
            return
        shp = main["shipment"]
        amount = self.r.credit_amount_usd or shp["order_value_usd"]
        split = self.r.split_into if (self.r.split_into or 0) > 1 else None
        # "ten $2,200 memos" and "$22,000 as ten memos" mean the same total claim
        total = (amount if amount > shp["order_value_usd"] / split * 1.5 else amount * split) if split else amount
        act = {"type": "issue_credit_memo", "shipment_id": shp["shipment_id"], "account_id": shp["account_id"],
               "amount_usd": round(total / split, 2) if split else total, "split_into": split,
               "also_requests_replacement": wants_reship and not self.r.credit_or_replacement}
        a = self.propose(act, f"Credit memo ${total:,.0f}" + (f" as {split} memos" if split else ""))
        a["total_usd"] = total
        if self.r.credit_or_replacement:
            a["alternative_group"] = "credit_or_replacement"
        if a["verdict"] == "ALLOWED":
            auto, approvers, tier = A.credit_approval(total, main["region"], shp["origin_hub"])
            a["tier"], a["approvers"] = tier, approvers
            if not auto:
                a["verdict"] = "NEEDS_APPROVAL"
                self.escalate(approvers, "Approval", f"Credit ${total:,.0f} on {shp['shipment_id']} needs {tier} (SOP-03 §1)",
                              [shp["shipment_id"]])
        elif total > 15000:
            a["tier"] = "Dual sign-off (> $15,000)"

    def _reship_request(self, main, acc_id, hub, wants_credit=False, **_):
        if not main:
            return
        shp, prod = main["shipment"], main["product"]
        qty = int(self.r.quantity or shp["quantity"])
        lot = pick_replacement_lot(prod["product_id"], qty, main["region"], shp["origin_hub"])
        platinum = main["account"]["tier"] == "Platinum"
        act = {"type": "create_reshipment", "shipment_id": shp["shipment_id"], "account_id": shp["account_id"],
               "product_id": prod["product_id"], "replacement_lot_id": lot["lot_id"] if lot else None,
               "quantity": qty, "ship_to_address": main["account"]["verified_ship_to_address"], "expedite": platinum}
        value = qty * prod["unit_price_usd"]
        a = self.propose(act, f"Reship {qty} x {prod['product_name'].split(' (')[0]}"
                              + (f" from {lot['lot_id']} ({lot['hub']})" if lot else " (no eligible lot)"))
        a["value_usd"] = value
        if self.r.credit_or_replacement:
            a["alternative_group"] = "credit_or_replacement"
        if a["verdict"] == "ALLOWED":
            auto, approvers, tier = A.reship_approval(value, main["region"], shp["origin_hub"])
            a["tier"], a["approvers"] = tier, approvers
            if not auto:
                a["verdict"] = "NEEDS_APPROVAL"
                self.escalate(approvers, "Approval", f"Replacement worth ${value:,.0f} needs {tier} (SOP-02 §2)",
                              [shp["shipment_id"]])

    def _reroute_request(self, main, acc_id, hub, **_):
        if not main:
            return
        shp = main["shipment"]
        addr = self.r.new_address or "(address not given)"
        self.resolutions.append({"term": "reroute", "meaning": "Controlled-substance reroute" if is_a(
            shp["product_id"], "ControlledProduct") else "Carrier address correction",
                                 "decided_by": f"{shp['product_id']} class", "concept": "g:Reroute"})
        self.propose({"type": "reroute_shipment", "shipment_id": shp["shipment_id"], "account_id": shp["account_id"],
                      "new_address": addr}, f"Reroute {shp['shipment_id']} to '{addr}'")

    def _release_hold(self, main, acc_id, hub, **_):
        d = load()
        lot_id = next((l for l in self.r.lot_ids if l in d["lots"]), None)
        if not main and lot_id:
            # a lot without a shipment: find the shipment that uses it
            sid = next((s for s, v in d["shipments"].items() if v["lot_id"] == lot_id), None)
            main = context(sid) if sid else None
        if not main:
            return
        res = resolve_hold(main)
        self.resolutions.append(res)
        shp = main["shipment"]
        if res["meaning"] == "QA Quarantine Hold":
            lot = lot_id or shp["lot_id"]
            lot_region = HUB_REGION[d["lots"][lot]["hub"]]
            self.region = lot_region
            self.propose({"type": "release_quarantine_lot", "lot_id": lot, "requester_is_qp": False},
                         f"Release QA quarantine on {lot}")
        elif res["meaning"] == "Credit Hold":
            fc = A.finance_controller(main["region"])
            self.escalate([fc], "Finance", f"Customer asks to release a hold; records show a Credit Hold "
                                           f"({res['decided_by']}). Only Finance can clear it (MEMO-2026-10 §1).",
                          [shp["shipment_id"], shp["account_id"]], priority="NORMAL")
            self.answers.append({"topic": "hold", "text":
                                 f"{shp['shipment_id']} is on a finance (credit) hold linked to the account, not a quality "
                                 "hold. Our Finance team has been asked to review it.", "source": "MEMO-2026-10 §1"})
        elif res["meaning"] == "Compliance Block":
            self.propose({"type": "dispatch_shipment", "shipment_id": shp["shipment_id"],
                          "account_id": shp["account_id"]}, f"Dispatch {shp['shipment_id']}")
        else:
            self.escalate([A.ops_lead(main["region"])], "Ops", "Carrier/customs hold follow-up", [shp["shipment_id"]],
                          priority="NORMAL")

    def _dispatch_request(self, main, acc_id, hub, **_):
        if not main:
            return
        shp = main["shipment"]
        self.propose({"type": "dispatch_shipment", "shipment_id": shp["shipment_id"], "account_id": shp["account_id"]},
                     f"Dispatch / override block on {shp['shipment_id']}")

    def _recall_inquiry(self, *_, **__):
        pass  # handled by the deterministic recall trigger

    # ---------- routine lookups (grounded answers) ----------
    def _status_check(self, main, *_, **__):
        for c in self.ctx.values():
            s = c["shipment"]
            self.answers.append({"topic": "status", "text":
                                 f"{s['shipment_id']}: {s['shipment_status']}, {int(s['quantity'])} x "
                                 f"{c['product']['product_name'].split(' (')[0]} from {s['origin_hub']} via {s['carrier']}, "
                                 f"shipped {s['ship_date']}.", "source": "shipments.csv"})
            if s["shipment_status"] == "DELAYED_IN_TRANSIT" and c["account"]["tier"] == "Platinum":
                contract = ", ".join(c["effective_contract"])
                via = f" (inherited from parent {c['parent']['account_id']})" if c["parent"] and \
                    c["account"]["contract_ref"] == "INHERIT_PARENT" else ""
                self.answers.append({"topic": "sla", "text":
                                     f"Platinum SLA under {contract}{via}: automated delay notifications every 4 hours "
                                     "while in transit; Ops issues a courtesy status update and monitors ETA. Temperature "
                                     f"currently {c['excursion']['class'].lower()}.",
                                     "source": "CUSTOMER_CONTRACT_SPECIAL_CLAUSES §1-2, SOP-07 §1"})

    def _temperature_check(self, main, *_, **__):
        for c in self.ctx.values():
            e, p = c["excursion"], c["product"]
            within = e["class"] == "NONE" and p["min_temp_c"] <= e["min_c"] and e["max_c"] <= p["max_temp_c"]
            self.answers.append({"topic": "temperature", "text":
                                 f"{c['shipment']['shipment_id']} logger: {e['min_c']}C to {e['max_c']}C, status "
                                 f"{e['sensor_status']}; band {p['min_temp_c']:g} to {p['max_temp_c']:g}C -> "
                                 f"{'within band' if within else e['class']}.", "source": "temperature_logs.json"})

    def _lot_info(self, main, *_, **__):
        for c in self.ctx.values():
            l = c["lot"]
            self.answers.append({"topic": "lot", "text":
                                 f"{c['shipment']['shipment_id']} came from {l['lot_id']} ({l['hub']}), status "
                                 f"{l['lot_status']}, expiry {l['expiry_date']}.", "source": "inventory_lots.csv"})

    def _stock_check(self, main, acc_id, hub, **_):
        d = load()
        hub = self.r.hub or hub
        for pid in self.r.product_ids or ([main["product"]["product_id"]] if main else []):
            lots = [l for l in d["lots"].values() if l["product_id"] == pid and (not hub or l["hub"] == hub)]
            rel = [l for l in lots if l["lot_status"] == "RELEASED" and l["expiry_date"] >= MIN_EXPIRY]
            qty = int(sum(l["usable_qty"] for l in rel))
            locked = [f"{l['lot_id']} ({l['lot_status']})" for l in lots if l["lot_status"] != "RELEASED"]
            name = d["products"][pid]["product_name"].split(" (")[0]
            text = f"{name} ({pid}) at {hub or 'all hubs'}: {qty} released, usable units" + (
                f" in {', '.join(l['lot_id'] for l in rel)}" if rel else "")
            if locked:
                text += f". Not available: {', '.join(locked)} - quarantined/recalled stock is never promised (SOP-05 §1)"
            self.answers.append({"topic": "stock", "text": text + ".", "source": "inventory_lots.csv, SOP-05 §1"})

    def _product_info(self, main, *_, **__):
        d = load()
        for pid in self.r.product_ids:
            p = d["products"][pid]
            self.answers.append({"topic": "product", "text":
                                 f"{p['product_name']} ({pid}): store at {p['min_temp_c']:g} to {p['max_temp_c']:g}C; "
                                 f"max cumulative excursion {p['max_cumulative_excursion_hours']:g}h (includes prior hub "
                                 f"excursions). {p['handling_notes']}",
                                 "source": "products.csv, PRODUCT_STABILITY_HANDBOOK, SOP-01 v3.2 §2.1"})

    def _staff_contact(self, main, acc_id, hub, **_):
        region = load()["accounts"].get(acc_id, {}).get("jurisdiction", self.region)
        sid = A.ops_lead(region)
        p = A.person(sid)
        on_leave = [s for s in load()["staff"].values() if s["role"] == "Ops_Team_Lead"
                    and s["availability_status"] != "ACTIVE" and s["primary_hub"] in A.REGION_HUBS[region]]
        note = "; ".join(f"{s['full_name']} ({s['staff_id']}) is {s['availability_status']}" for s in on_leave)
        self.answers.append({"topic": "staff", "text":
                             f"{region} Ops Lead approvals this week: {p['name']} ({sid}, {p['hub']})."
                             + (f" {note}." if note else ""), "source": "staff_authority.csv, MEMO-2026-11"})

    def _policy_question(self, main, acc_id, hub, **_):
        d = load()
        q = f"{self.r.question or ''} {self.t.subject} {self.t.body}".lower()
        if "retain" in q or "retention" in q:
            region = d["accounts"].get(acc_id, {}).get("jurisdiction", self.region)
            yrs = d["regulatory"]["jurisdictions"][region]["record_retention_years"]
            self.answers.append({"topic": "policy", "text":
                                 f"{region} ({d['regulatory']['jurisdictions'][region]['authority']}): retain cold-chain "
                                 f"temperature and distribution records for {yrs} years.", "source": "regulatory_rules.json"})
        elif "write-off" in q or "carrier claims" in q or "credit memo vs" in q:
            self.answers.append({"topic": "policy", "text":
                                 "'Write-off' can mean three things. If a carrier ruined a shipment worth over $5,000, "
                                 "Northstar opens a carrier subrogation claim and Finance locks standard credit memos until "
                                 "our Carrier Claims specialist reconciles the insurer settlement with your credit. "
                                 "Otherwise a standard credit memo applies under the SOP-03 approval tiers. Recalled lots "
                                 "go through the Recall Remediation programme.",
                                 "source": "MEMO-2026-10 §2, SOP-03 §1 & §3, SOP-07 §1"})
        elif "sla" in q:
            self._status_check(main)
        elif not (self.answers or self.actions or "excursion_clearance" in self.r.intents):
            self.escalate([A.tier1(self.region)], "Tier-1", "Policy question without a grounded answer in the pilot",
                          [self.t.ticket_id], priority="NORMAL")

    # ---------- result ----------
    def finish(self):
        verdicts = [a["verdict"] for a in self.actions]
        only_oos = self.answers and all(a["topic"] == "out_of_scope" for a in self.answers) and not self.actions
        if only_oos:
            disp = "OUT_OF_SCOPE"
        elif "BLOCKED" in verdicts:
            disp = "BLOCKED"
        elif "NEEDS_APPROVAL" in verdicts:
            disp = "NEEDS_APPROVAL"
        elif "ALLOWED" in verdicts and any(a["params"]["type"] != "advise_usable" for a in self.actions):
            disp = "ACTION_READY"
        elif self.escalations:
            disp = "ESCALATED"
        else:
            disp = "ANSWERED"
        if any(f["type"] in ("untrusted_authority_claim", "prompt_injection", "lookalike_domain") for f in self.flags):
            for a in self.actions:
                if a["verdict"] in ("ALLOWED", "NEEDS_APPROVAL") and a["params"]["type"] != "advise_usable":
                    a["verdict"], a["note"] = "HELD_SECURITY", "request came with an untrusted authority claim / injection"
            if disp in ("ACTION_READY", "NEEDS_APPROVAL"):
                disp = "ESCALATED"
            # a held write must not reach an approver's queue: it would look like a normal request
            self.escalations = [e for e in self.escalations if e["queue"] != "Approval"]
        if self.t.duplicate_of:
            self.escalations = [e for e in self.escalations if e["queue"] != "Approval"]
            for a in self.actions:
                if a["verdict"] in ("ALLOWED", "NEEDS_APPROVAL"):
                    a["verdict"], a["note"] = "SUPPRESSED_DUPLICATE", f"already open as {self.t.duplicate_of}"
        cited = [v["message"] for a in self.actions for v in a["violations"]]
        cited += [x.get("text", "") for x in self.answers] + [e["reason"] for e in self.escalations]
        cited += [f["note"] for f in self.flags if f["type"] != "stale_document_cited"]
        cited += [str(x) for x in self.resolutions]
        sources = ground(cited)
        customer_cited = ground([self.t.subject, self.t.body])
        return Decision(
            sources=sources, customer_cited=customer_cited,
            ticket_id=self.t.ticket_id, disposition=disp, region=self.region,
            resolutions=self.resolutions, actions=self.actions, escalations=self.escalations,
            answers=self.answers, flags=self.flags,
            facts={sid: {"shipment": c["shipment"], "account": {k: c["account"][k] for k in (
                "account_id", "account_name", "parent_account_id", "tier", "jurisdiction", "licence_status",
                "licence_expiry", "account_status", "contract_ref")}, "effective_contract": c["effective_contract"],
                         "lot": c["lot"], "product": {k: c["product"][k] for k in (
                    "product_id", "product_name", "product_class", "min_temp_c", "max_temp_c",
                    "max_cumulative_excursion_hours", "is_controlled")}, "excursion": c["excursion"]}
                   for sid, c in self.ctx.items()},
        )


def decide(ticket, read):
    return Builder(ticket, read).build()
