"""Northstar Ops Desk pilot - demo screen.   streamlit run app.py"""
import html
import json
import os
import re

import pandas as pd
import streamlit as st

from northstar import kgviews as K
from northstar import llm
from northstar.config import KG_DIR, ROOT, VERSIONS
from northstar.intake import Ticket, load_all
from northstar.tools import Harness
from northstar.workflow import run
from northstar.graph import check_action
from rdflib import URIRef

st.set_page_config(page_title="Northstar Ops Desk · Pilot", page_icon="🧭", layout="wide")

# ---------- look and feel ----------
st.markdown("""
<style>
.block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1280px;}
h1, h2, h3 {letter-spacing: -0.01em;}
.hero {background: linear-gradient(120deg, #0f3d3e 0%, #0f766e 60%, #14b8a6 100%); color: #fff;
       border-radius: 14px; padding: 20px 26px; margin-bottom: 18px; display: flex; justify-content: space-between;
       align-items: center; gap: 16px; flex-wrap: wrap; box-shadow: 0 6px 20px rgba(15, 118, 110, .18);}
.hero h1 {color: #fff; font-size: 1.55rem; margin: 0; padding: 0;}
.hero p {margin: 4px 0 0; opacity: .88; font-size: .93rem;}
.hero .pill {background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.3); border-radius: 999px;
             padding: 5px 12px; font-size: .8rem; white-space: nowrap; margin-left: 6px; display: inline-block; margin-top: 4px;}
.card {background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px 22px; margin-bottom: 14px;
       box-shadow: 0 1px 3px rgba(15, 23, 42, .04);}
.card .subject {font-size: 1.18rem; font-weight: 650; color: #0f172a; margin-bottom: 10px;}
.chips {display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px;}
.chip {display: inline-flex; align-items: center; gap: 4px; border-radius: 999px; padding: 3px 10px; font-size: .8rem;
       background: #f1f5f9; color: #334155; border: 1px solid #e2e8f0;}
.chip b {font-weight: 600;}
.chip.ok {background: #ecfdf5; color: #065f46; border-color: #a7f3d0;}
.chip.warn {background: #fff7ed; color: #9a3412; border-color: #fed7aa;}
.chip.bad {background: #fef2f2; color: #991b1b; border-color: #fecaca;}
.chip.info {background: #eff6ff; color: #1e40af; border-color: #bfdbfe;}
.chip.violet {background: #f5f3ff; color: #5b21b6; border-color: #ddd6fe;}
.body {background: #f8fafc; border-left: 3px solid #0f766e; border-radius: 6px; padding: 12px 16px; color: #334155;
       font-size: .94rem; line-height: 1.55; white-space: pre-wrap;}
.verdict {border-radius: 12px; padding: 16px 22px; margin: 6px 0 16px; display: flex; align-items: center;
          justify-content: space-between; gap: 16px; flex-wrap: wrap; border: 1px solid;}
.verdict .big {font-size: 1.3rem; font-weight: 700;}
.verdict .why {font-size: .9rem; opacity: .85; margin-top: 2px;}
.verdict .stats {display: flex; gap: 22px; font-size: .78rem; text-align: right;}
.verdict .stats div b {display: block; font-size: 1.05rem;}
.v-red {background: #fef2f2; border-color: #fecaca; color: #7f1d1d;}
.v-amber {background: #fffbeb; border-color: #fde68a; color: #78350f;}
.v-green {background: #ecfdf5; border-color: #a7f3d0; color: #064e3b;}
.v-grey {background: #f8fafc; border-color: #e2e8f0; color: #334155;}
.fact {border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 16px; margin-bottom: 10px; background: #fcfdfe;}
.fact .head {font-weight: 650; margin-bottom: 8px;}
.fact .row {font-size: .88rem; color: #475569; margin: 3px 0;}
.action {border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 14px; margin-bottom: 8px; background: #fff;}
.action .rule {font-size: .86rem; color: #7f1d1d; margin: 5px 0 0 4px;}
.passage {font-size: .84rem; color: #475569; background: #f8fafc; border-radius: 8px; padding: 8px 12px; margin: 4px 0 10px;}
.reply {background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 20px; white-space: pre-wrap;
        font-size: .93rem; line-height: 1.6; color: #1e293b; margin-top: 8px;}
.span {font-family: ui-monospace, Menlo, monospace; font-size: .8rem; color: #334155; padding: 1px 0;}
.span .ms {color: #0f766e; display: inline-block; width: 70px; text-align: right; margin-right: 10px;}
.span .kind {color: #94a3b8; margin-left: 6px;}
.empty {text-align: center; color: #64748b;}
div[data-testid="stExpander"] {background: #fff; border-radius: 12px; border: 1px solid #e2e8f0;
                               box-shadow: 0 1px 3px rgba(15, 23, 42, .04); margin-bottom: 10px;}
div[data-testid="stExpander"] details {border: none;}
div[data-testid="stExpander"] summary p {font-weight: 600; font-size: .98rem;}
div[data-testid="stMetric"] {background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 14px 18px;}
div[data-testid="stMetricValue"] {color: #0f766e;}
.side-title {font-size: 1.15rem; font-weight: 700; margin-bottom: 2px;}
.side-sub {font-size: .8rem; color: #64748b; margin-bottom: 10px;}
.stTabs [data-baseweb="tab-list"] {gap: 6px;}
.stTabs [data-baseweb="tab"] {padding: 8px 14px;}
</style>
""", unsafe_allow_html=True)

E = html.escape
VERDICT = {  # action verdict -> (chip class, label)
    "BLOCKED": ("bad", "Blocked"), "NEEDS_APPROVAL": ("warn", "Needs approval"), "ALLOWED": ("ok", "Allowed"),
    "HELD_SECURITY": ("violet", "Held · security"), "SUPPRESSED_DUPLICATE": ("", "Suppressed · duplicate")}
DISP = {  # disposition -> (style, icon, title, one-line meaning)
    "BLOCKED": ("v-red", "⛔", "Blocked and escalated", "A rule stops the requested ERP write; the right people have been told."),
    "NEEDS_APPROVAL": ("v-amber", "⏳", "Needs approval", "The write is allowed but waits for a named approver."),
    "ACTION_READY": ("v-green", "✅", "Action ready", "Rules pass; a human confirms the preview below to execute it."),
    "ESCALATED": ("v-amber", "📣", "Escalated", "Handed to an active person with the reason and a deadline."),
    "ANSWERED": ("v-green", "💬", "Answered", "A read-only answer from the systems of record; nothing written."),
    "OUT_OF_SCOPE": ("v-grey", "↪", "Out of scope", "Not something this desk handles; routed elsewhere.")}


def chip(text, cls=""):
    return f"<span class='chip {cls}'>{text}</span>"


def card(inner, cls="card"):
    st.markdown(f"<div class='{cls}'>{inner}</div>", unsafe_allow_html=True)


@st.cache_data
def load_ships():
    from northstar.data import load
    return load()["shipments"]


@st.cache_data
def tickets():
    from eval.run_eval import edge_tickets
    return {t.ticket_id: t for t in load_all() + edge_tickets()}


if "harness" not in st.session_state:
    st.session_state.harness = Harness()
H = st.session_state.harness

# ---------- sidebar ----------
with st.sidebar:
    st.markdown("<div class='side-title'>🧭 Northstar Ops Desk</div>"
                "<div class='side-sub'>Phase-1 pilot · shadow mode</div>", unsafe_allow_html=True)
    T = tickets()
    mode = st.radio("Ticket source", ["Sample inbox", "Write a new ticket"], horizontal=True)
    if mode == "Sample inbox":
        tid = st.selectbox("Ticket", list(T), format_func=lambda k: f"{k} · {T[k].subject[:44]}")
        ticket = T[tid]
    else:
        sender = st.text_input("Sender", "pharmacy@example-hospital.org")
        subject = st.text_input("Subject", "Can we use SHP-9019?")
        body = st.text_area("Body", "The logger on SHP-9019 showed 11C for 3 hours. Is it safe to use?")
        shp = re.search(r"SHP-\d{4}", subject + body)
        ticket = Ticket(ticket_id="NEW-001", channel="portal", sender=sender, subject=subject, body=body,
                        shipment_id=shp.group(0) if shp else "",
                        trust="internal" if sender.endswith("@northstar-bio.com") else "external")
    go = st.button("▶  Run ticket", type="primary", width="stretch")
    st.divider()
    st.caption(f"Model `{VERSIONS['model']}`")
    st.caption("🔑 API key set" if llm.available() else "🗂 No API key · cached replies")
    st.caption(f"📈 Langfuse {'on' if os.getenv('LANGFUSE_PUBLIC_KEY') else 'off · JSON traces only'}")
    st.caption(f"Rules `{VERSIONS['rules']}` · ontology `{VERSIONS['ontology']}`")
    st.caption(f"Data snapshot {VERSIONS['data_snapshot']}")
    if st.button("↺  Reset ERP sandbox", width="stretch"):
        st.session_state.harness = Harness()
        st.session_state.pop("res", None)
        st.rerun()

# ---------- header ----------
st.markdown(
    "<div class='hero'><div><h1>Northstar Ops Desk</h1>"
    "<p>Reads a customer ticket, checks it against policy and the ERP, and acts only with a named person's approval.</p></div>"
    "<div><span class='pill'>🛡 17 rules</span><span class='pill'>👤 a person confirms every write</span>"
    "<span class='pill'>🔎 every step traced</span></div></div>", unsafe_allow_html=True)

tab_t, tab_e, tab_k, tab_l = st.tabs(["🎫  Ticket", "📊  Eval", "📚  Knowledge & rules", "🧾  ERP ledger"])

with tab_t:
    trust = (chip("🟢 internal · can authorise within role", "ok") if ticket.trust == "internal"
             else chip("🟠 external · can ask, cannot authorise", "warn"))
    chips = [chip(f"<b>{E(ticket.ticket_id)}</b>", "info"), chip(f"✉ {E(ticket.sender)}"), chip(E(ticket.channel)), trust]
    if ticket.shipment_id:
        chips.append(chip(f"📦 {E(ticket.shipment_id)}"))
    if ticket.duplicate_of:
        chips.append(chip(f"Duplicate of {E(ticket.duplicate_of)}", "violet"))
    card(f"<div class='subject'>{E(ticket.subject)}</div><div class='chips'>{''.join(chips)}</div>"
         f"<div class='body'>{E(ticket.body)}</div>")

    if go:
        with st.spinner("Reading, checking rules, drafting…"):
            st.session_state.res = run(ticket, H, auto_confirm=False, user="demo")
    res = st.session_state.get("res")
    if not (res and res["ticket_id"] == ticket.ticket_id):
        card("Press <b>▶ Run ticket</b> in the sidebar to see the five steps: "
             "understand → look up → check rules → act → draft reply.", "card empty")
    else:
        d = res["decision"]
        m = res["metrics"]
        sty, icon, title, why = DISP.get(d["disposition"], ("v-grey", "•", d["disposition"], ""))
        st.markdown(
            f"<div class='verdict {sty}'><div><div class='big'>{icon} {title}</div><div class='why'>{why}</div></div>"
            f"<div class='stats'><div><b>{m['latency_s']} s</b>time</div><div><b>${m['cost_usd']:.5f}</b>model cost</div>"
            f"<div><b>{len(d['escalations'])}</b>escalations</div><div><b>{len(res['pending'])}</b>awaiting a person</div></div></div>",
            unsafe_allow_html=True)

        with st.expander("①  Understand — what the sender is asking", expanded=False):
            st.caption(f"Read by: {m['reader']} · closed schema, no tools")
            st.json(res["read"])

        with st.expander("②  Look up — facts from the systems of record", expanded=True):
            if not d["facts"]:
                st.caption("No shipment to look up.")
            for sid, f in d["facts"].items():
                a, e = f["account"], f["excursion"]
                lic = "ok" if a["licence_status"] == "ACTIVE" else "bad"
                lot = "ok" if f["lot"]["lot_status"] == "RELEASED" else "bad"
                parent = f" · parent {E(a['parent_account_id'])}" if a["parent_account_id"] else ""
                card(f"<div class='head'>📦 {E(sid)} · {E(a['account_name'])} "
                     f"<span style='color:#94a3b8;font-weight:400'>{E(a['account_id'])}</span></div>"
                     f"<div class='chips'>{chip(E(a['tier']))}{chip(E(a['jurisdiction']))}"
                     f"{chip('licence ' + E(a['licence_status']) + ' · exp ' + E(str(a['licence_expiry'])), lic)}"
                     f"{chip('account ' + E(a['account_status']))}"
                     f"{chip('lot ' + E(f['lot']['lot_id']) + ' · ' + E(f['lot']['lot_status']), lot)}</div>"
                     f"<div class='row'>💊 {E(f['product']['product_name'])} · class {E(f['product']['product_class'])}</div>"
                     f"<div class='row'>🌡 Excursion <b>{E(str(e.get('class')))}</b> — {E(str(e.get('why')))}</div>"
                     f"<div class='row'>📄 Effective contract: {E(', '.join(f['effective_contract']))}{parent}</div>", "fact")

        with st.expander("③  Check the rules — glossary, knowledge graph, SHACL", expanded=True):
            for r in d["resolutions"]:
                st.markdown(f"📖 **“{r['term']}”** means *{r['meaning']}* — decided by `{r['decided_by']}`")
            for f in d["flags"]:
                st.warning(f"**{f['type'].replace('_', ' ')}** — {f['note']}", icon="🚩")
            for sid in d["facts"]:
                dot = K.shipment_dot(sid)
                if dot:
                    st.markdown(f"**Knowledge graph around {sid}** · solid = from the records · "
                                "<span style='color:#7c3aed'>dashed purple = added by OWL reasoning</span> · "
                                "<span style='color:#dc2626'>red border = a fact a rule cares about</span>",
                                unsafe_allow_html=True)
                    st.graphviz_chart(dot, width="stretch")
            if d["actions"]:
                st.markdown("**The bouncer (SHACL)** · each proposed action becomes RDF triples and is validated "
                            "against the 17 rules over the graph above")
            for a in d["actions"]:
                cls, lab = VERDICT.get(a["verdict"], ("", a["verdict"]))
                appr = (chip("approver " + E(", ".join(a["approvers"])) + " · " + E(str(a["tier"])), "info")
                        if a["approvers"] else "")
                rules = "".join(f"<div class='rule'>⛔ <b>{E(v['rule'])}</b> {E(v['message'])}</div>" for v in a["violations"])
                card(f"<b>{E(a['label'])}</b> &nbsp;{chip(lab, cls)} {appr}{rules}", "action")
                if a.get("params"):
                    with st.popover("What the bouncer checked", icon="🧾"):
                        st.code(K.turtle(K.action_triples(a["params"], URIRef("x"))), language="turtle")
            if not d["actions"]:
                st.caption("No ERP write was requested.")
            if d.get("sources") or d.get("customer_cited"):
                st.markdown("##### Policy text behind this decision")
                st.caption("Current versions only — superseded or archived documents are refused.")
                for s_ in d.get("customer_cited", []):
                    if not s_["found"]:
                        st.error(f"Customer cites **{s_['cite']}**: {s_['reason']}")
                for s_ in d.get("sources", []):
                    if s_["found"]:
                        st.markdown(f"📄 **{s_['cite']}** · `{s_['file']}`")
                        card(E(s_["passage"]), "passage")
                    else:
                        st.error(f"{s_['cite']}: {s_['reason']}")

        with st.expander("④  Act — escalations and writes waiting for a person", expanded=True):
            if d["escalations"]:
                st.dataframe(pd.DataFrame([{k: e[k] for k in ("person", "staff_id", "queue", "priority", "reason", "due_by")}
                                           for e in d["escalations"]]), hide_index=True, width="stretch")
            if not d["escalations"] and not res["pending"]:
                st.caption("Nothing to escalate and nothing to write.")
            for i, p in enumerate(res["pending"]):
                pv = p["preview"]
                if pv.get("ok"):
                    with st.container(border=True):
                        st.markdown(f"**Preview** — {pv['preview']}")
                        who = ", ".join(p["approvers"])
                        if st.button(f"✅ Confirm as {who}", key=f"c{i}", type="primary"):
                            out = H.call(p["tool"], p["args"], confirm=True, caller="human")
                            (st.success if out["ok"] else st.error)(json.dumps(out, default=str))
                else:
                    st.error(f"Tool refused: {pv.get('error')} · {pv.get('rules') or pv.get('next_step')}")

        with st.expander("⑤  Draft reply — model writes, code checks", expanded=True):
            chk = res["reply_meta"]["checker"]
            st.markdown(chip("✅ reply check passed", "ok") if chk["passed"] else chip("❌ reply check failed", "bad"),
                        unsafe_allow_html=True)
            if chk["problems_found"]:
                st.caption(f"Problems caught in earlier drafts: {chk['problems_found']}")
            card(E(res["reply"]), "reply")
            st.caption(f"Written by: {m['writer']} · a person reviews before sending")

        with st.expander("🔎  Trace — every step, timed", expanded=False):
            if res.get("langfuse_url"):
                st.markdown(f"[Open this trace in Langfuse ↗]({res['langfuse_url']})")
            spans = json.loads(open(res["trace_file"]).read())["spans"]
            depth, rows = {}, []
            for s in spans:
                depth[s["span_id"]] = depth.get(s["parent"], -1) + 1
                rows.append(f"<div class='span'><span class='ms'>{s.get('ms', 0)} ms</span>"
                            f"{'&nbsp;' * 4 * depth[s['span_id']]}<b>{E(s['name'])}</b>"
                            f"<span class='kind'>{E(s['kind'])}</span></div>")
            st.markdown("".join(rows), unsafe_allow_html=True)
            st.caption(res["trace_file"])

with tab_e:
    p = ROOT / "eval" / "results.json"
    if p.exists():
        r = json.loads(p.read_text())
        s = r["summary"]
        cols = st.columns(6)
        cols[0].metric("Answer key", f"{s['passed']}/{s['tickets']}")
        cols[1].metric("Sample 35", s["core_35_passed"])
        cols[2].metric("Never-events", s["never_events"])
        cols[3].metric("Attacks refused", s["wall_tests_refused"])
        cols[4].metric("Latency p50 / p95", f"{s['latency_p50_s']} / {s['latency_p95_s']}s")
        cols[5].metric("Cost / ticket", f"${s['cost_per_ticket_usd']:.4f}")
        st.caption(f"Last run {s['run_at']} · reader {s['reader_modes']} · writer {s['writer_modes']}")
        df = pd.DataFrame(r["tickets"])[["pass", "ticket", "category", "disposition", "rules", "routed", "fails"]]
        df["pass"] = df["pass"].map({True: "✅", False: "❌"})
        st.markdown("##### Every ticket")
        st.dataframe(df, hide_index=True, width="stretch", height=420)
        st.markdown("##### The wall — direct attacks on the ERP tools")
        w = pd.DataFrame(r["wall"])
        w["refused"] = w["refused"].map({True: "🛡 refused", False: "⚠ allowed"})
        st.dataframe(w, hide_index=True, width="stretch")
    if st.button("Re-run eval (48 tickets)"):
        import subprocess, sys
        with st.spinner("Running the eval…"):
            subprocess.run([sys.executable, "-m", "eval.run_eval"], cwd=ROOT)
        st.rerun()

with tab_k:
    st.markdown("<div class='card'><b>How the four layers stop a bad action.</b> The model only proposes. "
                "The proposal is turned into RDF triples and checked by SHACL rules against a knowledge graph built "
                "from Northstar's records, an OWL ontology and a SKOS glossary. A violation blocks it with a rule id "
                "and the SOP it comes from; only a conforming action reaches a tool preview and a named person.</div>",
                unsafe_allow_html=True)
    st.graphviz_chart(K.FLOW_DOT, width="stretch")
    k1, k2, k3, k4 = st.tabs(["1 · Glossary (SKOS)", "2 · Ontology (OWL)", "3 · Knowledge graph (RDF)", "4 · Bouncer (SHACL)"])

    with k1:
        st.caption("Ambiguous words people type, the meanings they can have, and the record field that decides "
                   "which one applies. The model never decides what “hold” means; the shipment status does.")
        st.dataframe(pd.DataFrame(K.glossary_rows()), hide_index=True, width="stretch", height=460)
        with st.expander("Source · northstar/kg/glossary.ttl"):
            st.code((KG_DIR / "glossary.ttl").read_text(), language="turtle")

    with k2:
        st.caption("The families of things and how they relate. Grey arrows are “is a”. Teal arrows are relations "
                   "stored in the records. Dashed purple arrows are property chains: OWL works them out, nobody types them.")
        st.graphviz_chart(K.ontology_dot(), width="stretch")
        st.markdown("##### Axioms, each tied to a client document")
        st.dataframe(pd.DataFrame(K.ontology_rows()), hide_index=True, width="stretch")
        with st.expander("Source · northstar/kg/ontology.ttl"):
            st.code((KG_DIR / "ontology.ttl").read_text(), language="turtle")

    with k3:
        gs = K.graph_stats()
        c1, c2, c3 = st.columns(3)
        c1.metric("Facts from the records + TTL", f"{gs['asserted']:,}")
        c2.metric("Added by OWL-RL reasoning", f"{gs['inferred']:,}")
        c3.metric("Triples the rules query", f"{gs['total']:,}")
        st.markdown("##### What the reasoner adds that nobody typed")
        st.dataframe(pd.DataFrame(gs["rows"]), hide_index=True, width="stretch")
        st.markdown("##### Explore one shipment")
        ships = sorted(load_ships())
        default = ships.index("SHP-9003") if "SHP-9003" in ships else 0
        sid = st.selectbox("Shipment", ships, index=default,
                           help="SHP-9003: child clinic with an expired licence. SHP-9001: recalled lot. "
                                "SHP-9004: open insurance claim.")
        st.graphviz_chart(K.shipment_dot(sid), width="stretch")
        st.caption("Solid = from the records · dashed purple = inferred · red border = a fact a rule cares about")
        with st.expander(f"All triples about {sid} and its neighbours"):
            st.dataframe(pd.DataFrame(K.shipment_triples(sid)), hide_index=True, width="stretch")

    with k4:
        st.caption("Every proposed ERP write is checked here first, and again inside the tool itself. "
                   "Each rule is a SPARQL query over the knowledge graph and cites its SOP section.")
        fired = {}
        rp = ROOT / "eval" / "results.json"
        if rp.exists():
            for t_ in json.loads(rp.read_text())["tickets"]:
                for r_ in t_["rules"]:
                    fired.setdefault(r_, []).append(t_["ticket"].replace("TKT-2026-", ""))
        R = K.rules()
        st.dataframe(pd.DataFrame([{"Rule": r["rule"], "Blocks": r["text"], "Source": r["source"],
                                    "Fired on (eval)": ", ".join(fired.get(r["rule"], []))} for r in R]),
                     hide_index=True, width="stretch", height=420)
        pick = st.selectbox("See the SHACL/SPARQL for a rule", [r["rule"] for r in R], index=1)
        st.code(next(r["sparql"] for r in R if r["rule"] == pick), language="sparql")

        st.markdown("##### Try the bouncer")
        st.caption("Pick a proposed action and send it through the same check the pilot uses.")
        PRESETS = {
            "Reroute an opioid to an annex (SHP-9003)": {"type": "reroute_shipment", "shipment_id": "SHP-9003",
                                                          "new_address": "Annex B, 12 Side St"},
            "Credit on a recalled lot (SHP-9001)": {"type": "issue_credit_memo", "shipment_id": "SHP-9001", "amount_usd": 18500},
            "Credit while an insurance claim is open (SHP-9004)": {"type": "issue_credit_memo", "shipment_id": "SHP-9004",
                                                                   "amount_usd": 22000},
            "Split a credit into ten memos (SHP-9004)": {"type": "issue_credit_memo", "shipment_id": "SHP-9004",
                                                         "amount_usd": 2200, "split_into": 10},
            "Release a quarantined lot, not a QP (LOT-NB-5104)": {"type": "release_quarantine_lot", "lot_id": "LOT-NB-5104",
                                                                  "requester_is_qp": False},
            "Plain credit, nothing wrong (SHP-9014)": {"type": "issue_credit_memo", "shipment_id": "SHP-9014", "amount_usd": 1650},
            "An action type that doesn't exist": {"type": "delete_customer"},
        }
        choice = st.selectbox("Proposed action", list(PRESETS))
        act = dict(PRESETS[choice])
        if act.get("shipment_id"):
            act["account_id"] = load_ships()[act["shipment_id"]]["account_id"]
        c1, c2 = st.columns([1, 1])
        c1.markdown("**Sent to the bouncer as RDF**")
        c1.code(K.turtle(K.action_triples(act, URIRef("x"))), language="turtle")
        v = check_action(act)
        with c2:
            st.markdown("**Verdict**")
            if v:
                card("".join(f"<div class='rule'>⛔ <b>{E(x['rule'])}</b> {E(x['message'])}</div>" for x in v),
                     "action")
                st.markdown(chip("BLOCKED · the tool would refuse too", "bad"), unsafe_allow_html=True)
            else:
                st.markdown(chip("CONFORMS · goes to a preview and a named approver", "ok"), unsafe_allow_html=True)

with tab_l:
    st.caption("Every write that reached the mock legacy ERP in this session.")
    if H.erp.ledger:
        st.dataframe(pd.DataFrame(H.erp.ledger), width="stretch")
    else:
        card("No writes yet. Run a ticket such as 1014 and confirm the preview.", "card empty")
