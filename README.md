# Northstar Ops Desk · Phase-1 Pilot

> **▶ Walkthrough video (10 min):** https://youtu.be/SmB_KPcD4Co
>
> Scope document: [SCOPE_DOCUMENT.md](SCOPE_DOCUMENT.md) · Eval scoreboard: [eval/results.md](eval/results.md)

An operations-desk assistant for Northstar BioLogistics. It reads hospital tickets and emails, looks up the facts across Northstar's records, checks every hard rule *before* anything touches the ERP, prepares actions for a named human to confirm, routes the rest to the right **active** owner, and drafts a grounded reply. Every step is traced.

## Results at a glance

| | |
|---|---|
| Sample tickets matching the answer key | **35/35** (+ 5 raw emails + 8 edge cases = 48/48) |
| Incident-replay traps caught | **18/18** |
| Never-events reaching the ERP | **0** |
| Direct tool attacks refused | **14/14** |
| Model cost per ticket | **$0.0005** (Haiku 5.5, reader + reply) |
| Mutation test (rules switched off) | 22 of 48 tickets fail, 6 never-events: the eval catches real breakage (`python -m eval.run_eval --mutation`) |

Scored with `claude-haiku-5-5` reading every ticket and drafting every reply: **$0.0005 per ticket**, about 4 s per ticket end to end (p95 4.8 s), and all 48 model drafts pass the reply checker. The first model run scored 40/43 on the original set; how those three misses were fixed is in §6 of the scope document. Model replies are cached in `cache/llm/`, so the eval replays with no API key and gives the same result.

## How it works: one ticket, five jobs

```
 ticket ─► 1 UNDERSTAND ─► 2 LOOK UP ─► 3 CHECK RULES ─► 4 ACT / ESCALATE ─► 5 DRAFT REPLY ─► person sends
           read.py          tools.py      decide.py          tools.py            reply.py
           small model,     read tools    glossary.ttl       preview → named      model + code
           closed schema    on mock ERP   ontology.ttl       human confirms;      checker
                                          graph.py + OWL     escalate_ticket
                                          shapes.ttl (SHACL)
           └──────────── trace.py: every step to traces/<id>.json and Langfuse ────────────┘
```

| Layer (Session 4) | File | What it holds |
|---|---|---|
| 1 Glossary (SKOS) | `northstar/kg/glossary.ttl` | "hold", "write-off", "excursion" and "reroute", with the record field that decides each meaning |
| 2 Ontology (OWL) | `northstar/kg/ontology.ttl` | Families and inheritance: GeneTherapy ⊑ ControlledProduct; contract terms inherit, licences do not |
| 3 Knowledge graph | `northstar/graph.py` | The CSVs as RDF + OWL-RL reasoning (~3,000 triples) |
| 4 Rules (SHACL) | `northstar/kg/shapes.ttl` | 17 hard rules, each citing its SOP section |

## Repo layout

```
client_data/            Northstar's data dump (unchanged)
northstar/
  config.py data.py     paths, versions, loaders
  intake.py             portal + .eml intake, trust label, dedupe
  read.py llm.py        model reader (closed schema) + replay cache; keyword fallback
  facts.py              cumulative excursion classification (SOP-01 v3.2, SOP-06)
  docs.py               policy library: freshness gate + retrieval of the exact cited paragraph
  graph.py kg/*.ttl     glossary, ontology, knowledge graph, SHACL bouncer
  kgviews.py            read-only pictures and tables of the four layers for the demo
  authority.py          approval tiers + ACTIVE-staff routing
  decide.py             facts + rules -> verdict per action, escalations, grounded answers
  erp_mock.py           local sandbox of the 8 legacy endpoints (validates nothing, like prod)
  tools.py              typed tool layer: schema, rule re-check, approver check, preview/confirm, idempotency
  reply.py              reply drafting + reply checker
  trace.py              JSON + Langfuse traces, PII masking, version stamps
  workflow.py           the fixed five-step workflow
eval/
  answer_key.json       expected outcome per ticket, with the reason (for QA sign-off)
  edge_tickets.jsonl    8 adversarial/edge cases: injection, look-alike domain, fake VP approval,
                        unknown shipment, internal non-QP release, on-leave approver, 2 over-blocking checks
  run_eval.py           scoreboard + never-event scan + "the wall" attacks
  results.md            latest scoreboard
traces/                 one JSON trace per eval ticket (open any file to follow a decision step by step)
app.py                  Streamlit demo
```

## Run it

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # add ANTHROPIC_API_KEY (and optional LANGFUSE_* keys)
```

Run the eval (48 tickets, writes `eval/results.md`):

```bash
python -m eval.run_eval
```

Prove the eval can fail (switches every rule off; expect failures and never-events):

```bash
python -m eval.run_eval --mutation
```

Start the demo:

```bash
streamlit run app.py
```

The **Knowledge & rules** tab shows the four layers: the SKOS glossary, an OWL class diagram with its property chains, the RDF graph around any shipment (what the reasoner inferred is drawn dashed), and the SHACL bouncer with each rule's SPARQL and a "try the bouncer" panel. On the Ticket tab, step 3 draws the graph for that ticket's shipment and shows the exact triples each proposed action was checked as.

Without an API key, the pilot replays cached model replies from `cache/llm/`, and for uncached tickets it falls back to the keyword reader and template replies. The trace always records which path was used.

## Safety model in one paragraph

The model never holds a write tool. Each write tool re-checks the SHACL rules itself, so even code that skips the decision step cannot push a blocked action through. Every write needs `confirm=true` from a named, ACTIVE approver with enough authority. External text can ask but never authorise: a claimed executive waiver, or instruction-like text, holds every write and alerts Compliance. Quarantine release is reserved for a QA Qualified Person acting as a human.
