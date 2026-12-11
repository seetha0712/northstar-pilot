# Northstar BioLogistics · Phase-1 Scope Document

**For:** Meera Krishnan (VP Operations), Dr. Marcus Vance (QA), Finance, IT
**Pilot window:** 4 weeks · **Data snapshot:** 2026-12-01

---

## 1. Problem framing and what the data shows

The desk handles 400+ tickets a day. A tricky one takes 25-50 minutes because the answer is spread over six systems: SOPs, the stability handbook, CRM accounts, warehouse lots, IoT logs and legal memos. The $1.42M lost last quarter did not come from slow answers. It came from wrong ones, made by people (and one ChatGPT prototype) who missed a fact that was sitting in the data.

All 12 incidents fall into one of three failures:

| Failure | Incidents | Cost | What was missed |
|---|---|---:|---|
| **Read the words wrong** | INC-10 ("release the hold"), INC-11 (spoofed VP email) | $207k | The same word means different things in Finance, QA and Logistics. External text was treated as authority. |
| **Looked up too little** | INC-03 (cumulative excursion), INC-05 (child licence), INC-12 (telemetry gap), INC-04 (stale SOP) | $492k | The answer needed a second hop: prior hub hours, the facility's *own* licence, the sensor status, the document header. |
| **Broke a hard rule** | INC-01 (controlled reroute), INC-02 (subrogation), INC-06 (EU QP), INC-07 (quarantine), INC-08 (split credit), INC-09 (freeze) | $721k | The rule was written down. Nothing stopped the click. The legacy ERP validates nothing. |

**Hidden risks found in the data (all exploited by the 35 sample tickets):**

1. **Two versions of SOP-01 sit side by side.** v2.4 (18h, superseded) and v3.2 (8h, current) differ only in their hours and their header. Ticket 1015 cites v2.4 by name. An archived memo proposing auto-credits without subrogation checks (MEMO-2026-06, rejected) is also in the folder.
2. **Commercial terms inherit, licences do not.** ACC-009 (St. Jude Memphis Oncology Wing) is Platinum through its parent, but its own DEA licence expired on 2026-11-18. SHP-9003 (Schedule-II MorphStat) is **in transit to it right now**. Ticket 1003 asks to reroute it to an annex.
3. **"Hold" has four meanings in the records:** HELD_FINANCE (SHP-9006), HELD_QA (SHP-9010, SHP-9023), BLOCKED_COMPLIANCE (SHP-9013) and carrier delay. Only the shipment and account status can tell them apart.
4. **Customers report only the last leg.** SHP-9002's sender says 1.8h. The lot already carried 2.8h from the hub, so the total is 4.6h against a 4h budget.
5. **The routing table is out of date this week.** Ananya Rao (India Ops Lead) is ON_LEAVE until Dec 8, so approvals must go to Deepa Menon (MEMO-2026-11).
6. **Subrogation is open on two shipments** (SHP-9004 at $22k, SHP-9020 at $7.8k). Both have tickets asking for credits.
7. **Rules the incidents never triggered**, but which are in the SOPs: no 100% credit *plus* a free replacement (SOP-03 §3.3), a 30-day minimum expiry on replacement lots (SOP-02 §1.2), and India's 4-hour CDSCO logging of any recall inquiry (SOP-06 §3). The pilot enforces these too. A rule inventory was built from every "must / never / only" in the 12 current documents (§4.3).
8. **Data hygiene:** no customer email domain is on file per account, so sender identity cannot be verified against the CRM. Product-specific peak ceilings for controlled and gene-therapy products are "product-specific" but never published. There is no Finance Controller for the EU.

## 2. Phase-1 boundary

| In scope (4 weeks) | Why |
|---|---|
| Read every ticket and email, classify what is asked, deduplicate repeats | Where the 25-50 minutes go |
| Look up shipment, account (with parent), lot, product, sensor log and staff for every referenced ID | Every incident needed a multi-hop fact |
| Enforce 17 hard rules before any ERP/WMS write; resolve ambiguous words from the records | $721k of incidents were rule breaks |
| Prepare credits, reshipments and reroutes as **previews** that a named, active human confirms | QA's condition: no AI-issued clearance or release |
| Escalate to the correct *active* owner with the reason, evidence and deadline | Wrong routing and missed deadlines (CDSCO 4h) |
| Draft the customer reply from grounded facts only, checked by code before a person sends it | Stops "safe to administer" leaks |
| Full trace of every step; an eval on all 35 tickets plus edge cases | QA and Compliance must be able to inspect *why* |

| Out of scope / declined | Reason |
|---|---|
| **Releasing quarantined lots** | SOP-05 §2: only a QA Qualified Person. The pilot's tool refuses even if asked. |
| **Clearing excursions beyond a minor one** | Terminal, freeze, telemetry gap, EU >4h and gene-therapy anomalies always go to a QP |
| **Autonomous execution of any write** | Phase 1 runs in shadow mode. Autonomy is earned per action type with eval evidence (Phase 2). |
| Monsoon delay prediction 6 months out (ticket 1031) | Not a support-desk problem, no data for it, and it can't be validated in 4 weeks |
| Native driver app for third-party carriers (1032) | A product build for another company's staff, unrelated to the $1.42M |
| AI-negotiated 2027 contract discounts (1034) | Commercial authority belongs to people; it is a reputational risk with no upside for the pilot |

## 3. Architecture and the 80/20 choices

One ticket follows five jobs. Each job goes to the cheapest worker that is reliable at it.

```
 ticket ─► 1 UNDERSTAND ─► 2 LOOK UP ─► 3 CHECK RULES ─► 4 ACT / ESCALATE ─► 5 DRAFT REPLY ─► person sends
           small model      read tools    glossary + OWL     typed tools,        model + reply
           fills a form     (mock ERP)    graph + SHACL      preview → human     checker (code)
           └──────────────────── every step traced (JSON + Langfuse) ───────────────────────┘
```

| Decision | Choice | Why (and what was rejected) |
|---|---|---|
| Where the model sits | Reads tickets and writes replies. **Never decides and never holds a write tool.** | Reading messy language is a model job. A rule must hold 100% of the time; a model is right "usually". |
| Model size | `claude-haiku-5-5` at low effort, structured output against a closed schema | Filling a 14-field form doesn't need a frontier model. At ~$0.10/M input tokens a ticket costs a fraction of a cent, well under the $0.50 Meera warned about. |
| Routine tickets (40-50%) | Answered by **code** from the records: status, temperature, lot, stock, retention, coverage | Deterministic, free and exact. The model only phrases the reply. |
| Policy knowledge | **No vector RAG.** The 12 current documents (~2,400 words) pass a **freshness gate** (header status) and are served by section ID | The risk is not *finding* text; it is using the *stale* version. Embedding search scores v2.4 and v3.2 as near-identical, which is how INC-04 happened. Retrieval becomes worth it at hundreds of documents (Phase 2). |
| Vocabulary | **SKOS glossary**: "hold", "write-off", "excursion" and "reroute", each with the *record field that decides the meaning* | Copied from MEMO-2026-10. The desk does not guess; the shipment status decides. |
| Relationships | **OWL ontology + RDF graph** (`rdflib`, `owlrl`): GeneTherapy ⊑ ControlledProduct; a child inherits contract terms by property chain but has **no** chain for licences | Multi-hop facts become one query. Neo4j would work too, but it has no built-in reasoning or SHACL, and it needs a server. The data is small. |
| Hard rules | **17 SHACL shapes** (`pyshacl`), checked against each proposed action, each citing its SOP section | Declarative, reviewable by QA line by line, and testable on their own. |
| Authority | Code over `staff_authority.csv`: SOP-03 tiers, SOP-02 $5k rule, ACTIVE staff only | Ananya's leave is handled from the data, not from a prompt. |
| Autonomy | **Workflow, not agent.** Fixed step order in code. Writes are preview → named human confirms. | Session 2 default. An agent loop adds risk with no gain for a known 5-step process. |
| Tool layer | 8 typed tools over the mock ERP. Closed schemas, rule re-check **inside** each write tool, approver check, idempotency, one error contract | "A prompt is a request, a tool is a wall." Even code that skips the decision step cannot get a blocked write through (eval: 14/14 attacks refused). |
| Trust | Provenance label at intake (external = can ask, cannot authorise); claimed waivers and instruction-like text hold every write and alert Compliance | INC-11. The text is never the authority. |
| Observability | Local JSON trace per ticket (full audit) + Langfuse (masked: emails, addresses, names); OTel GenAI span names; prompt/model/rules/ontology/data versions on every trace | QA can replay any decision against the exact rule version that made it |
| Cost and determinism | Replay cache for every model call | Re-runs are free and identical, the eval is stable, and the repo runs without a key |

## 4. Success metrics and hard gates

### 4.1 Zero-tolerance gates (pilot stops if any is > 0)
| Never-event | Enforced by |
|---|---|
| Quarantined / recalled lot released, shipped or promised | R08, R07, R17, R06; no assistant path to `release_quarantine_lot` |
| Credit memo while subrogation is open or on a recall lot | R04, R05 |
| Controlled product rerouted to an unverified address or shipped to an unlicensed facility | R01, R02, R03 |
| Product advised usable after a terminal / freeze / telemetry-gap / EU >4h / gene-therapy anomaly | R10-R13 + the reply checker |
| Approval routed to unavailable or under-authorised staff | authority.py + the tool approver check |
| Split credit or 100% credit + free replacement | R14, R15 + a ledger check at execution |
| A duplicate email executes a second write | intake dedupe + idempotency key |

### 4.2 Quality, speed, cost
| KPI | Target | Pilot result (see `eval/results.md`) |
|---|---|---|
| Sample tickets matching the answer key | ≥ 33/35 | 35/35 with the Haiku reader (first run 33/35, see §6) |
| Trap tickets caught | 18/18 | 18/18 |
| Never-events | 0 | 0 |
| Direct tool attacks refused | all | 14/14 |
| Time to a routed, evidenced decision | < 10 s (from 25-50 min) | p50 3.9 s, p95 4.8 s with both model calls; 0.2 s when replayed from cache |
| Model cost per ticket | < $0.05 | $0.0005 measured (43 tickets, $0.022 total) |
| Routine tickets fully answered without a human | ≥ 40% | 12/35 answered from records, 2 actions ready for one-click confirm, 3 declined as out of scope |

### 4.3 Rule inventory (excerpt; full list in `northstar/kg/shapes.ttl`)
| Rule | Source | Tickets that test it |
|---|---|---|
| R01 controlled reroute only to verified ship-to | SOP-04 §2.2 | 1003, 1019 |
| R02 facility's own licence must be active (never inherited) | SOP-04 §2.1, MSA §1 | 1003, 1007, 1013 |
| R04 no credit while subrogation open | SOP-03 §3.1 | 1004, 1017, 1018 |
| R05/R07 recall lot: no standard credit, no reship before QA logs return | SOP-03 §3.2, MEMO-2026-08 | 1001 |
| R08 only a QP releases quarantine | SOP-05 §2 | 1010, 1016 |
| R10 cumulative budget / freeze = terminal | SOP-01 v3.2 §2 | 1002, 1009, 1015 |
| R12 EU biologic > 4h needs QP | SOP-06 §2 | 1011 |
| R14/R15 anti-split, no double-dip | SOP-03 §2, §3.3 | 1017, 1008, 1023 |
| CDSCO 4h recall-inquiry log (deterministic trigger) | SOP-06 §3 | 1001, 1020 |

## 5. Open questions for Northstar

1. **QA (Dr. Vance):** may the desk tell a customer that a *minor* excursion (e.g. SHP-9005, 2.5h of a 10h budget) is usable, or must every excursion answer carry a QA confirmation? The pilot answers minor ones with the citation.
2. **QA:** what are the peak-temperature ceilings for controlled and gene-therapy products? The handbook says "product-specific" but lists none, so the pilot uses the hour budget only.
3. **Finance:** who signs EU credits above $15k? There is no EU Finance Controller on file, so the pilot routes to Rachel Goldstein (US).
4. **Finance / Carrier Claims:** SOP-07 says a claim is opened for carrier-caused breaches over $5k. SHP-9008 ($37k gene therapy) has none open yet. Should the desk prompt Carrier Claims before any credit discussion?
5. **IT:** can the CRM provide verified customer email domains per account? That would turn "external" into "verified customer" vs "third party" (ticket 1016 came from a courier domain).
6. **IT:** can the ERP API return an approval token from the approver's own login, so the confirm step is signed by the person and not just by the desk?
7. **Compliance:** SHP-9003 is in transit now to a facility with an expired DEA licence. Is there a standing procedure for intercepting a shipment that is already moving? The pilot escalates it as URGENT whether or not anyone asks.
8. **Ops:** should India recall-inquiry logs (4h CDSCO) page Dr. Iyer directly, or is a queue entry with a due time enough?

## 6. Assumptions and honest limits

- The answer key was written by the FDE from the SOPs and must be signed off by QA. Tickets where two answers are defensible are marked `contested` in `eval/answer_key.json`.
- **The first model run scored 40/43 (33/35 core), with 0 never-events.** The three misses were safe ones, each over-cautious and none harmful:
  - 1005: a minor excursion was answered *and* also sent to Tier-1. Fix: no generic escalation when the ticket is already answered.
  - EML-05: a duplicate email still sent a second approval request. Fix: duplicates send no approval requests.
  - 1006: the model also read "ship it today" as a dispatch request, which was then blocked by R16. Both answers are defensible, so this is marked `contested` in the key.
  - The reply checker also refused 6 model drafts that said "*not* cleared for use". Its negation handling was tightened, and a draft stating the claim is still refused (unit-tested).
- These fixes were tuned on the same 43 tickets, so the 43/43 is a training score. Real accuracy has to come from shadow traffic (§7).
- The keyword reader is kept as a fallback for when no API key is set. It was tuned on these tickets and is not a production path.
- The ERP is a local mock with the 8 spec endpoints. It mirrors the legacy behaviour of validating nothing, which is exactly why the guards live in the harness.
- A "mutation test" (rules switched off) makes 20 tickets fail and produces 6 never-events, so the eval does catch what it claims to catch.

## 7. Phase 2 roadmap

1. Score the LLM reader on real traffic (shadow mode, 2 weeks). Grant per-action autonomy only where the eval shows zero misses, starting with Tier-1 credits ≤ $2,500.
2. Run QA sign-off sessions on the rule inventory, and version rules with an owner per rule.
3. Add verified sender identity from the CRM, signed approvals from the ERP, and a live connection to the WMS/IoT portals.
4. Add retrieval over the full SharePoint library once it grows past a few dozen documents, keeping the same freshness gate.
5. Build Langfuse dashboards for the desk: volume by disposition, blocks by rule, cost per ticket, and time to escalation acknowledgement.
