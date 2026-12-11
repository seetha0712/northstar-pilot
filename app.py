"""Northstar Ops Desk pilot - demo screen.   streamlit run app.py"""
import json
import os
import re

import pandas as pd
import streamlit as st

from northstar import llm
from northstar.config import KG_DIR, ROOT, VERSIONS
from northstar.intake import Ticket, load_all
from northstar.tools import Harness
from northstar.workflow import run

st.set_page_config(page_title="Northstar Ops Desk · Pilot", layout="wide")

COLOR = {"BLOCKED": "🔴", "NEEDS_APPROVAL": "🟠", "ALLOWED": "🟢", "HELD_SECURITY": "🟣", "SUPPRESSED_DUPLICATE": "⚪"}
DISP = {"BLOCKED": "🔴 Blocked + escalated", "NEEDS_APPROVAL": "🟠 Needs approval", "ACTION_READY": "🟢 Action ready (confirm)",
        "ESCALATED": "🟡 Escalated", "ANSWERED": "🟢 Answered", "OUT_OF_SCOPE": "⚪ Out of scope"}


@st.cache_data
def tickets():
    from eval.run_eval import edge_tickets
    return {t.ticket_id: t for t in load_all() + edge_tickets()}


if "harness" not in st.session_state:
    st.session_state.harness = Harness()
H = st.session_state.harness

with st.sidebar:
    st.header("Northstar Ops Desk")
    st.caption("Phase-1 pilot · shadow mode: every write waits for a named human")
    T = tickets()
    mode = st.radio("Ticket source", ["Sample inbox", "Write a new ticket"])
    if mode == "Sample inbox":
        tid = st.selectbox("Ticket", list(T), format_func=lambda k: f"{k} · {T[k].subject[:48]}")
        ticket = T[tid]
    else:
        sender = st.text_input("Sender", "pharmacy@example-hospital.org")
        subject = st.text_input("Subject", "Can we use SHP-9019?")
        body = st.text_area("Body", "The logger on SHP-9019 showed 11C for 3 hours. Is it safe to use?")
        shp = re.search(r"SHP-\d{4}", subject + body)
        ticket = Ticket(ticket_id="NEW-001", channel="portal", sender=sender, subject=subject, body=body,
                        shipment_id=shp.group(0) if shp else "",
                        trust="internal" if sender.endswith("@northstar-bio.com") else "external")
    go = st.button("▶ Run ticket", type="primary", width="stretch")
    st.divider()
    st.caption(f"Model: `{VERSIONS['model']}` · {'API key set' if llm.available() else 'no API key → cached replies or keyword reader'}")
    st.caption(f"Langfuse: {'on' if os.getenv('LANGFUSE_PUBLIC_KEY') else 'off (JSON traces only)'}")
    st.caption(f"Rules `{VERSIONS['rules']}` · ontology `{VERSIONS['ontology']}` · data {VERSIONS['data_snapshot']}")
    if st.button("Reset ERP sandbox"):
        st.session_state.harness = Harness()
        st.session_state.pop("res", None)
        st.rerun()

tab_t, tab_e, tab_k, tab_l = st.tabs(["Ticket", "Eval", "Knowledge & rules", "ERP ledger"])

with tab_t:
    st.subheader(ticket.subject)
    c1, c2, c3 = st.columns(3)
    c1.markdown(f"**From** `{ticket.sender}` · {ticket.channel}")
    c2.markdown(f"**Trust** {'🟢 internal' if ticket.trust == 'internal' else '🟠 external (can ask, cannot authorise)'}")
    c3.markdown(f"**Duplicate of** {ticket.duplicate_of or '—'}")
    st.info(ticket.body)

    if go:
        st.session_state.res = run(ticket, H, auto_confirm=False, user="demo")
    res = st.session_state.get("res")
    if res and res["ticket_id"] == ticket.ticket_id:
        d = res["decision"]
        st.markdown(f"## {DISP.get(d['disposition'], d['disposition'])}")
        m = res["metrics"]
        st.caption(f"{m['latency_s']}s · model cost ${m['cost_usd']:.5f} · reader: {m['reader']} · writer: {m['writer']}")

        with st.expander("1 · Understand — what the sender is asking (model, no tools)", expanded=False):
            st.json(res["read"])
        with st.expander("2 · Look up — facts from the systems of record", expanded=True):
            for sid, f in d["facts"].items():
                a, e = f["account"], f["excursion"]
                st.markdown(f"**{sid}** → {a['account_id']} {a['account_name']} ({a['tier']}, {a['jurisdiction']})"
                            + (f", parent {a['parent_account_id']}" if a["parent_account_id"] else ""))
                st.markdown(f"- Own licence: **{a['licence_status']}** (exp {a['licence_expiry']}) · account {a['account_status']}"
                            f" · effective contract {', '.join(f['effective_contract'])}")
                st.markdown(f"- {f['product']['product_name']} · class {f['product']['product_class']} · "
                            f"lot {f['lot']['lot_id']} **{f['lot']['lot_status']}**")
                st.markdown(f"- Excursion: **{e.get('class')}** — {e.get('why')}")
        with st.expander("3 · Check the rules — glossary + knowledge graph + SHACL", expanded=True):
            for r in d["resolutions"]:
                st.markdown(f"📖 **'{r['term']}' means {r['meaning']}** — decided by `{r['decided_by']}`")
            for f in d["flags"]:
                st.warning(f"{f['type']}: {f['note']}")
            for a in d["actions"]:
                st.markdown(f"{COLOR.get(a['verdict'], '')} **{a['label']}** → `{a['verdict']}`"
                            + (f" · approver: {', '.join(a['approvers'])} ({a['tier']})" if a["approvers"] else ""))
                for v in a["violations"]:
                    st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;⛔ **{v['rule']}** {v['message']}")
            if not d["actions"]:
                st.caption("No ERP write was requested.")
            srcs = d.get("sources", []) + d.get("customer_cited", [])
            if srcs:
                st.markdown("**Policy text behind this decision** (current versions only)")
                for s_ in d.get("customer_cited", []):
                    if not s_["found"]:
                        st.error(f"Customer cites **{s_['cite']}**: {s_['reason']}")
                for s_ in d.get("sources", []):
                    if s_["found"]:
                        st.markdown(f"📄 **{s_['cite']}** · `{s_['file']}`")
                        st.caption(s_["passage"])
                    else:
                        st.error(f"{s_['cite']}: {s_['reason']}")
        with st.expander("4 · Act — escalations sent, writes waiting for a human", expanded=True):
            if d["escalations"]:
                st.dataframe(pd.DataFrame([{k: e[k] for k in ("person", "staff_id", "queue", "priority", "reason", "due_by")}
                                           for e in d["escalations"]]), hide_index=True, width="stretch")
            for i, p in enumerate(res["pending"]):
                pv = p["preview"]
                if pv.get("ok"):
                    st.markdown(f"**Preview:** {pv['preview']}")
                    who = ", ".join(p["approvers"])
                    if st.button(f"✅ Confirm as {who}", key=f"c{i}"):
                        out = H.call(p["tool"], p["args"], confirm=True, caller="human")
                        (st.success if out["ok"] else st.error)(json.dumps(out, default=str))
                else:
                    st.error(f"Tool refused: {pv.get('error')} · {pv.get('rules') or pv.get('next_step')}")
        with st.expander("5 · Draft reply — model writes, code checks", expanded=True):
            chk = res["reply_meta"]["checker"]
            st.markdown(("✅ reply check passed" if chk["passed"] else "❌ reply check failed")
                        + (f" · refused draft problems: {chk['problems_found']}" if chk["problems_found"] else ""))
            st.text(res["reply"])
        with st.expander("🔎 Trace", expanded=False):
            if res.get("langfuse_url"):
                st.markdown(f"[Open in Langfuse]({res['langfuse_url']})")
            spans = json.loads(open(res["trace_file"]).read())["spans"]
            depth = {}
            for s in spans:
                depth[s["span_id"]] = depth.get(s["parent"], -1) + 1
                st.markdown(f"{'&nbsp;' * 6 * depth[s['span_id']]}`{s.get('ms', 0):>6} ms` **{s['name']}** "
                            f"<span style='color:gray'>{s['kind']}</span>", unsafe_allow_html=True)
            st.caption(res["trace_file"])

with tab_e:
    p = ROOT / "eval" / "results.json"
    if st.button("Re-run eval (43 tickets)"):
        import subprocess, sys
        subprocess.run([sys.executable, "-m", "eval.run_eval"], cwd=ROOT)
    if p.exists():
        r = json.loads(p.read_text())
        s = r["summary"]
        cols = st.columns(5)
        cols[0].metric("Answer key", f"{s['passed']}/{s['tickets']}")
        cols[1].metric("Sample 35", s["core_35_passed"])
        cols[2].metric("Never-events", s["never_events"])
        cols[3].metric("Wall attacks refused", s["wall_tests_refused"])
        cols[4].metric("Cost / ticket", f"${s['cost_per_ticket_usd']:.4f}")
        st.dataframe(pd.DataFrame(r["tickets"])[["ticket", "category", "disposition", "rules", "routed", "pass", "fails"]],
                     hide_index=True, width="stretch")
        st.subheader("The wall")
        st.dataframe(pd.DataFrame(r["wall"]), hide_index=True, width="stretch")

with tab_k:
    st.markdown("**Layer 1 · Glossary (SKOS)** — `northstar/kg/glossary.ttl` · **Layer 2 · Ontology (OWL)** — `ontology.ttl` · "
                "**Layer 3 · Knowledge graph** — built from the CSVs + OWL-RL reasoning · **Layer 4 · Rules (SHACL)** — `shapes.ttl`")
    shapes = (KG_DIR / "shapes.ttl").read_text()
    rules = re.findall(r'sh:message "\[(R\d+)\] ([^"]+)"', shapes)
    st.dataframe(pd.DataFrame(rules, columns=["Rule", "What it blocks (source)"]), hide_index=True, width="stretch")
    st.code((KG_DIR / "glossary.ttl").read_text()[:3000], language="turtle")

with tab_l:
    st.caption("Every write that reached the (mock) legacy ERP in this session.")
    st.dataframe(pd.DataFrame(H.erp.ledger), width="stretch")
