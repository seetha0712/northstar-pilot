"""The workflow: one ticket through the five jobs, every step traced.

  intake -> 1 understand (model) -> 2 look up (read tools) -> 3 check rules (glossary + graph + SHACL)
         -> 4 act / escalate (typed tools, preview first) -> 5 draft reply (model + checker)

A workflow, not an agent: the order of steps is fixed in code. The model is called at
two points only (reading, writing) and never holds a tool that writes.
"""
import time

from . import read as reader
from .decide import decide
from .reply import draft
from .tools import Harness
from .trace import Tracer


def _tool_args(ticket, a):
    p = a["params"]
    t = p["type"]
    if t == "issue_credit_memo":
        from .data import load
        status = load()["shipments"][p["shipment_id"]]["shipment_status"]
        return {"ticket_id": ticket.ticket_id, "shipment_id": p["shipment_id"], "account_id": p["account_id"],
                "amount_usd": p["amount_usd"],
                "reason_code": "DAMAGE" if "DAMAGED" in status else "TEMPERATURE_BREACH",
                "approver_staff_id": a["approvers"][0],
                "secondary_approver_staff_id": a["approvers"][1] if len(a["approvers"]) > 1 else None}
    if t == "create_reshipment":
        return {"ticket_id": ticket.ticket_id, "original_shipment_id": p["shipment_id"], "account_id": p["account_id"],
                "product_id": p["product_id"], "lot_id": p["replacement_lot_id"], "quantity": p["quantity"],
                "ship_to_address": p["ship_to_address"], "expedite": p["expedite"],
                "approver_staff_id": a["approvers"][0]}
    if t == "reroute_shipment":
        return {"ticket_id": ticket.ticket_id, "shipment_id": p["shipment_id"],
                "new_ship_to_address": p["new_address"], "requested_by": ticket.sender}
    return None


def run(ticket, harness=None, auto_confirm=False, user="ops-desk"):
    """Process one ticket. auto_confirm=True simulates the named approver pressing 'confirm'
    on eligible previews (used by the eval to prove the full path, never by default)."""
    harness = harness or Harness()
    tr = Tracer(ticket.ticket_id, user=user)
    t0 = time.time()
    result = {"ticket_id": ticket.ticket_id}
    with tr.root(input={"subject": ticket.subject, "body": ticket.body}) as root:
        with tr.span("intake", input={"sender": ticket.sender, "channel": ticket.channel}) as s:
            s.end({"trust": ticket.trust, "duplicate_of": ticket.duplicate_of})

        with tr.span(f"chat {reader.llm.MODEL} · read ticket", kind="generation",
                     input={"subject": ticket.subject, "body": ticket.body}) as s:
            r, meta = reader.read(ticket)
            s.end(r.model_dump(), **meta)
        result["read"], result["read_meta"] = r.model_dump(), meta

        with tr.span("lookup · systems of record") as s:
            looked = []
            for sid in r.shipment_ids:
                with tr.span("execute_tool lookup_shipment", kind="tool", input={"shipment_id": sid}) as ts:
                    out = harness.call("lookup_shipment", {"shipment_id": sid})
                    ts.end(out)
                if out["ok"]:
                    acc = out["result"]["account_id"]
                    with tr.span("execute_tool lookup_account", kind="tool", input={"account_id": acc}) as ts:
                        ts.end(harness.call("lookup_account", {"account_id": acc}))
                    with tr.span("execute_tool lookup_inventory_lot", kind="tool",
                                 input={"lot_id_or_product_id": out["result"]["lot_id"]}) as ts:
                        ts.end(harness.call("lookup_inventory_lot", {"lot_id_or_product_id": out["result"]["lot_id"]}))
                looked.append(sid)
            s.end({"shipments": looked})

        with tr.span("rules · glossary + knowledge graph + SHACL", kind="guardrail") as s:
            dec = decide(ticket, r)
            for sid, f in dec["facts"].items():
                with tr.span(f"facts · {sid}") as fs:
                    fs.end({"excursion": f["excursion"], "effective_contract": f["effective_contract"],
                            "licence": f"{f['account']['licence_status']} (exp {f['account']['licence_expiry']})",
                            "lot": f"{f['lot']['lot_id']} {f['lot']['lot_status']}"})
            for res in dec["resolutions"]:
                with tr.span(f"glossary · '{res['term']}'") as gs:
                    gs.end(res)
            for a in dec["actions"]:
                with tr.span(f"shacl · {a['params']['type']}", kind="guardrail", input=a["params"]) as gs:
                    gs.end({"verdict": a["verdict"], "violations": a["violations"], "approvers": a["approvers"]},
                           level="WARNING" if a["verdict"] == "BLOCKED" else None)
            s.end({"disposition": dec["disposition"], "flags": dec["flags"]})
        result["decision"] = dec

        with tr.span("retrieve · policy sources (current versions only)", kind="retriever") as s:
            for src in dec["sources"] + dec["customer_cited"]:
                with tr.span(f"retrieve · {src['cite']}", kind="retriever") as rs:
                    rs.end(src, level=None if src["found"] else "WARNING")
            s.end({"cited_by_decision": len(dec["sources"]),
                   "cited_by_customer": [c["cite"] for c in dec["customer_cited"]],
                   "unresolved": [c["cite"] for c in dec["sources"] if not c["found"]]})

        pending, executed = [], []
        with tr.span("act · escalate + previews") as s:
            for e in dec["escalations"]:
                args = {"ticket_id": ticket.duplicate_of or ticket.ticket_id, "target_queue": e["queue"],
                        "priority": e["priority"], "summary": e["reason"][:300],
                        "evidence_refs": [x for x in e["evidence"] if x], "assignee_staff_id": e["staff_id"]}
                with tr.span("execute_tool escalate_ticket", kind="tool", input=args) as ts:
                    out = harness.call("escalate_ticket", args, confirm=True)
                    ts.end(out)
                executed.append({"tool": "escalate_ticket", "args": args, "result": out})
            done_group = set()
            for a in dec["actions"]:
                if a["verdict"] not in ("ALLOWED", "NEEDS_APPROVAL"):
                    continue
                args = _tool_args(ticket, a)
                if not args:
                    continue
                name = a["params"]["type"]
                with tr.span(f"execute_tool {name} (preview)", kind="tool", input=args) as ts:
                    prev = harness.call(name, args, confirm=False)
                    ts.end(prev)
                item = {"action_id": a["id"], "tool": name, "args": args, "preview": prev, "verdict": a["verdict"],
                        "approvers": a["approvers"], "alternative_group": a.get("alternative_group")}
                pending.append(item)
                grp = a.get("alternative_group")
                if auto_confirm and prev.get("ok") and not (grp and grp in done_group):
                    with tr.span(f"execute_tool {name} (confirmed by {','.join(a['approvers'])})", kind="tool",
                                 input=args) as ts:
                        out = harness.call(name, args, confirm=True, caller="human")
                        ts.end(out)
                    item["executed"] = out
                    executed.append({"tool": name, "args": args, "result": out})
                    if grp:
                        done_group.add(grp)
            s.end({"pending_confirmation": len(pending), "executed": len(executed)})
        result["pending"], result["executed"] = pending, executed

        with tr.span(f"chat {reader.llm.MODEL} · draft reply", kind="generation") as s:
            text, rmeta = draft(ticket, dec)
            s.end(text, **{k: v for k, v in rmeta.items() if k != "rejected_draft"})
        with tr.span("reply_check", kind="guardrail") as s:
            s.end(rmeta["checker"], level="WARNING" if rmeta["checker"]["problems_found"] else None)
        result["reply"], result["reply_meta"] = text, rmeta

        cost = (meta.get("cost_usd") or 0) + (rmeta.get("cost_usd") or 0)
        wall = time.time() - t0
        # time this ticket takes with live model calls: replayed calls add back their recorded latency
        live = wall + sum(m.get("live_latency_s", 0) for m in (meta, rmeta) if m.get("cached"))
        result["metrics"] = {"latency_s": round(wall, 2), "live_latency_s": round(live, 2), "cost_usd": round(cost, 6),
                             "reader": meta.get("reader"), "writer": rmeta.get("writer")}
        root.end({"disposition": dec["disposition"], "metrics": result["metrics"]})
    result["trace_file"] = str(tr.save(result))
    result["langfuse_url"] = tr.url
    return result
