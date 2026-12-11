# Northstar BioLogistics: Phase-1 Pilot Scope

For Meera Krishnan (VP Operations), Dr. Marcus Vance (QA), Finance and IT.
Pilot length: 4 weeks. All figures use the data export of 1 December 2026.

## 1. What the problem really is

The ops desk gets more than 400 tickets a day. An easy one ("where is my shipment?") takes a minute. A hard one takes 25 to 50 minutes, because the answer is split across six places: the SOPs, the stability handbook, the CRM, the warehouse system, the temperature loggers and a folder of legal memos.

Slowness is not what cost $1.42M last quarter. Wrong answers did. In every one of the 12 incidents, the fact that would have prevented the loss was already in Northstar's own data. Nobody looked it up, or the system let the action go through anyway.

Reading the incident log, the 12 losses fall into three groups.

**The words were misread ($207k).** In INC-10 an agent read "release the hold" as a QA release when the customer meant a finance hold. In INC-11 an email that claimed to come from a VP was treated as an instruction. "Hold", "write-off" and "excursion" mean different things to Finance, QA and Logistics, and the 2026 terminology audit (MEMO-2026-10) says so.

**The lookup stopped one step too early ($492k).** INC-03 counted only the last truck leg of an excursion, not the hours the lot had already spent outside range at the hub. INC-05 assumed a child clinic shared its parent's licence. INC-12 treated a logger that stopped sending as a clean reading. INC-04 used the old 18-hour SOP instead of the current 8-hour one.

**A written rule was broken ($721k).** Rerouting a controlled drug to an unverified address, crediting a shipment with an open insurance claim, skipping the EU Qualified Person, shipping from a quarantined lot, splitting a credit to stay under an approval limit, using a frozen biologic. Every one of these rules is in an SOP. The legacy ERP checks none of them, so nothing stopped the click.

### Risks found in the data

These are live in the current export, and the sample tickets walk straight into most of them.

1. **Two versions of the excursion SOP sit side by side.** v2.4 (18 hours, superseded) and v3.2 (8 hours, current) look almost identical. Ticket 1015 quotes the old one by name. The same folder also holds a rejected memo (MEMO-2026-06) proposing automatic credits with no subrogation check.
2. **A shipment of a controlled drug is heading to an unlicensed site right now.** ACC-009, the St. Jude oncology wing, gets Platinum terms from its parent, but its own DEA licence expired on 18 November. SHP-9003, a Schedule II opioid, is in transit to it. Ticket 1003 asks for it to be rerouted to an annex.
3. **"Hold" has four meanings in the records:** a finance hold (SHP-9006), a QA quarantine (SHP-9010, SHP-9023), a compliance block (SHP-9013) and a carrier delay. Only the status field tells them apart.
4. **Customers report the last leg only.** The sender of ticket 1002 says 1.8 hours out of range. The lot had already spent 2.8 hours out of range at the hub, so the real total is 4.6 hours against a 4-hour limit.
5. **The approval chain is out of date this week.** Ananya Rao, the India Ops Lead, is on leave until 8 December. Her approvals go to Deepa Menon (MEMO-2026-11).
6. **Insurance claims are open on two shipments** (SHP-9004 for $22k and SHP-9020 for $7.8k), and both have tickets asking for credits.
7. **Some SOP rules have not caused an incident yet:** no full credit plus a free replacement (SOP-03 §3.3), replacement lots need at least 30 days of shelf life (SOP-02 §1.2), and any recall question from India must be logged with CDSCO within 4 hours (SOP-06 §3). The pilot enforces these too. Every "must", "never" and "only" in the 12 current documents went into a rule list (section 4).
8. **Gaps in the data itself:** no account has a known email domain, so a sender can't be checked against the CRM. The handbook calls peak-temperature limits for controlled and gene-therapy products "product-specific" but never gives them. No Finance Controller is listed for the EU.

## 2. What the pilot will and won't do

The pilot handles every incoming ticket and email:

- It works out what is being asked and merges duplicate emails.
- It looks up every shipment, account (including the parent), lot, product, temperature log and staff record the ticket touches.
- It checks the hard rules before anything reaches the ERP, and settles ambiguous words like "hold" from the records, not from the wording.
- It prepares credits, reshipments and reroutes as previews. A named person who is actually at work, with the right authority, has to confirm each one.
- Anything it can't or shouldn't decide goes to the right person, with the reason, the evidence and a deadline.
- It drafts the reply to the customer. A code check stops the draft from promising anything the rules did not allow.
- It records every step so QA can see why each decision was made.

It deliberately does not:

- **Release quarantined lots.** Only a QA Qualified Person may do that (SOP-05 §2). The tool refuses even when asked directly.
- **Clear anything beyond a minor excursion.** Terminal, frozen, missing-data, EU over 4 hours and any gene-therapy excursion always go to a QP.
- **Act on its own.** Phase 1 runs in shadow mode, and a person confirms every write. Autonomy can be granted later, one action type at a time, once the evidence supports it.

Three items on the wish list are out of scope for this pilot:

- **Predicting monsoon delays six months ahead (ticket 1031).** It isn't a desk problem, there is no data for it, and nobody could check it within 4 weeks.
- **A driver app for third-party carriers (1032).** It is a product for another company's staff, and it has nothing to do with the $1.42M.
- **Letting AI negotiate 2027 contract discounts (1034).** Commercial authority belongs to people. The reputational risk is high and the pilot gains nothing from it.

## 3. How it is built, and why

Each ticket passes through five steps. Each step goes to the cheapest worker that does it reliably.

```
ticket → 1 understand → 2 look up → 3 check rules → 4 act or escalate → 5 draft reply → person sends
         small model     read tools    rules engine    preview + human       model + code check
```

**1. Understand.** A small, cheap model (Claude Haiku) reads the ticket and fills in a fixed form: what is being asked, which shipment, what amount, and whether the sender claims some authority. Reading messy language is what models are good at. Filling a 14-field form doesn't need a large model. Measured cost is $0.0005 per ticket, against the $0.50 Meera mentioned as a worry.

**2. Look up.** Plain code reads the records. About a third of tickets (status, temperature, lot details, stock, retention) are answered entirely from the data, with no model judgement involved.

**3. Check the rules.** This is where the incidents happened, so this step uses no model at all. The model is right most of the time; a rule has to hold every time. The step has three parts:

- A **glossary** that says, for each confusing word, which record field decides its meaning. For "hold", the shipment status decides.
- A **map of how things relate**. A child account inherits its parent's contract terms but never its licence. Gene therapy counts as a controlled product. Answering "does this site have its own valid licence?" then becomes one lookup. (Built with RDF/OWL in `rdflib`. A graph database such as Neo4j would also work, but it needs a server, and the data is small.)
- **17 written rules** (SHACL), each citing its SOP section. Every proposed action is checked against them. QA can read and sign off the rules line by line.

On documents: there is no search engine over the policies. The library is 12 current documents of about 2,400 words in total. The danger isn't failing to find the right text; it's finding the old version. A similarity search would rate the 18-hour and 8-hour SOPs as near-twins, which is exactly how INC-04 happened. Instead, every rule and answer carries its citation ("SOP-03 §3.2"), and a retrieval step fetches that exact paragraph from the current version of the document. The paragraph is shown in the trace and in the demo next to the decision. Superseded and rejected documents are screened out by their header and can never be returned. If a customer quotes one, as ticket 1015 does with SOP-01 v2.4, retrieval reports that v3.2 is current and the ticket is flagged. The eval checks that every citation in every decision resolves to a current paragraph. Search becomes worth building once the library reaches a few hundred documents.

**4. Act or escalate.** The ERP is reached only through 8 typed tools that run against a local copy of the legacy API. Each write tool checks the rules again itself, checks the approver's authority, refuses repeats, and does nothing until a person confirms. So even if a bug skipped step 3, a blocked action still could not get through. The eval tries 14 such direct attacks, and all 14 are refused. The model never holds a write tool.

Escalations go to staff who are active today, using the approval limits from SOP-03 and SOP-02. Ananya's leave is handled by the data, not by a note in a prompt.

Text from outside Northstar can ask for things but can never authorise them. A claimed executive waiver, or anything that looks like an instruction to the system, holds every write and alerts Compliance.

**5. Draft the reply.** The model writes the reply from the facts and the decisions only. A code check then rejects any draft that promises a credit, a reshipment or a release the rules did not allow, or that calls a product safe to use when it isn't.

**Tracing.** Every step is written to a JSON file per ticket and sent to Langfuse, with emails, addresses and names masked. Each trace records the prompt, model, rule and data versions, so any decision can be replayed against the exact rules that made it. Model replies are cached, so re-runs are free, identical, and work without an API key.

## 4. How success is measured

### Never-events: the pilot stops if any of these happens even once

A never-event is a mistake serious enough that one occurrence is a failure, whatever the overall accuracy. Each one below matches a real incident or a written rule.

| Never-event | What stops it |
|---|---|
| A quarantined or recalled lot is released, shipped or promised | Rules R06–R08, R17. The assistant has no path to the release tool. |
| A credit is issued while an insurance claim is open, or on a recalled lot | R04, R05 |
| A controlled drug is rerouted to an unverified address or sent to an unlicensed site | R01–R03 |
| A product is called usable after a terminal, frozen, missing-data, EU over-4-hour or gene-therapy excursion | R10–R13, plus the reply check |
| An approval goes to someone on leave or without the authority | Staff lookup, plus the approver check inside the tool |
| A credit is split to dodge a limit, or a full credit is paid on top of a free replacement | R14, R15, plus a check against the ERP ledger at execution |
| A duplicate email triggers a second write | Duplicate detection, plus a repeat-key in each tool |

The eval checks these by scanning everything the mock ERP actually recorded after all 48 tickets have run, not by trusting what the assistant says it did. The current count is zero. To prove the check works, the eval can be rerun with the rules switched off (`--mutation`): 22 of 48 tickets then fail and 6 never-events appear.

### Other targets

| Measure | Target | Pilot result |
|---|---|---|
| Sample tickets handled as the answer key expects | 33 of 35 | 35 of 35 (first run: 33) |
| Tickets that replay a past incident | all 18 caught | 18 of 18 |
| Direct attempts to force a blocked action | all refused | 14 of 14 |
| Time to a routed, evidenced decision | under 10 s (today: 25–50 min) | 3.9 s typical, 4.8 s at p95 |
| Model cost per ticket | under $0.05 | $0.0005 |
| Tickets fully answered with no person involved | 40% | 34% (12 of 35); 2 more need one click to confirm |

### Rule list (excerpt; all 17 are in `northstar/kg/shapes.ttl`)

| Rule | Source | Tested by tickets |
|---|---|---|
| R01 Controlled reroutes only to the verified ship-to address | SOP-04 §2.2 | 1003, 1019 |
| R02 The site's own licence must be valid; it is never inherited | SOP-04 §2.1, MSA §1 | 1003, 1007, 1013 |
| R04 No credit while a subrogation claim is open | SOP-03 §3.1 | 1004, 1017, 1018 |
| R05, R07 Recalled lot: no standard credit, no reship until QA logs the return | SOP-03 §3.2, MEMO-2026-08 | 1001 |
| R08 Only a QP releases quarantine | SOP-05 §2 | 1010, 1016 |
| R10 Cumulative hours over budget, or frozen, means terminal | SOP-01 v3.2 §2 | 1002, 1009, 1015 |
| R12 EU biologic out of range over 4 h needs a QP | SOP-06 §2 | 1011 |
| R14, R15 No split credits, no double compensation | SOP-03 §2, §3.3 | 1017, 1008, 1023 |
| India recall question logged with CDSCO within 4 h | SOP-06 §3 | 1001, 1020 |

## 5. Questions to settle before production

1. **QA:** may the desk tell a customer that a minor excursion is fine (for example SHP-9005, 2.5 of 10 hours used), or must every excursion answer be confirmed by QA? The pilot currently answers minor ones and cites the SOP.
2. **QA:** what are the peak-temperature limits for controlled and gene-therapy products? None are published, so the pilot uses the hour budget only.
3. **Finance:** who signs EU credits over $15k? No EU Finance Controller is listed, so the pilot routes them to Rachel Goldstein in the US.
4. **Finance and Carrier Claims:** SOP-07 says a claim should be opened for carrier-caused losses over $5k. SHP-9008, a $37k gene therapy shipment, has none. Should the desk raise a claim before any credit is discussed?
5. **IT:** can the CRM hold a verified email domain for each account? Then "external sender" could become "known customer" or "third party". Ticket 1016 came from a courier's address.
6. **IT:** can the ERP issue an approval token from the approver's own login, so a confirmation is signed by the person and not just by the desk tool?
7. **Compliance:** SHP-9003 is moving now toward a site with an expired DEA licence. Is there a procedure for stopping a shipment in transit? The pilot flags it as urgent whether or not a ticket mentions it.
8. **Ops:** for India recall questions with a 4-hour deadline, should the pilot page Dr. Iyer directly, or is a queue entry with a due time enough?

## 6. Assumptions and limits

- The answer key was written from the SOPs and still needs QA sign-off. Tickets where two answers are defensible are marked "contested" in `eval/answer_key.json`.
- The first full run with the model scored 40 of 43, with no never-events. All three misses were over-cautious:
  - Ticket 1005 was answered and also escalated for no reason.
  - A duplicate email (EML-05) sent a second approval request.
  - In 1006, the model read "ship it today" as a dispatch request, which the credit-hold rule then blocked. That reading is defensible, so 1006 is marked contested.
  - The reply check also rejected six drafts that said a product was *not* cleared for use. That was fixed, and a draft that says it *is* cleared is still rejected.
- Those fixes were made using the same 43 tickets, so 48 of 48 is a practice score. The real accuracy figure has to come from live traffic in shadow mode.
- Without an API key, a simple keyword reader stands in for the model. It was tuned on these tickets and is not meant for production.
- Eight edge cases were added beyond the 40 sample messages: a prompt injection, a look-alike Northstar domain, a fake "the VP approved it" release, a shipment number that doesn't exist, an internal agent who isn't a QP asking for a release, an approver on leave, and two ordinary requests to prove the rules don't block everything. All eight pass.
- The ERP is a local copy of the 8 endpoints in the API spec. Like the real system, it checks nothing, which is why all the checks live in the pilot.

## 7. Phase 2

1. Run in shadow mode on live tickets for two weeks. Allow automatic execution only for action types with zero misses, starting with Tier-1 credits up to $2,500.
2. Review the rule list with QA, and give each rule an owner and a version.
3. Add verified sender identity from the CRM, signed approvals from the ERP, and live feeds from the warehouse and logger systems.
4. Add document search once the policy library grows beyond a few dozen files, keeping the same screen for old versions.
5. Give the desk a dashboard of volume by outcome, blocks by rule, cost per ticket, and time until each escalation is picked up.
