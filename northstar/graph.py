"""Layer 3 · Knowledge graph: the client's records as RDF triples, plus OWL reasoning,
plus the SHACL bouncer that checks one proposed action at a time.
"""
from functools import lru_cache
from itertools import count

import owlrl
from pyshacl import validate
from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.namespace import XSD

from .config import KG_DIR
from .data import load
from .facts import excursion

NS = Namespace("https://northstar.example/ont#")
SH = Namespace("http://www.w3.org/ns/shacl#")
CLASS_OF = {
    "Biologic": NS.Biologic, "mRNA_Vaccine": NS.MRNAVaccine, "Controlled_Substance": NS.ControlledSubstance,
    "Gene_Therapy": NS.GeneTherapy, "Diagnostics_Ambient": NS.DiagnosticsAmbient,
}


def iri(x):
    return NS[x]


def _date(s):
    return Literal(s, datatype=XSD.date)


@lru_cache(maxsize=1)
def asserted_graph():
    """The records and the TTL files as typed, before any reasoning."""
    d = load()
    g = Graph()
    g.bind("ns", NS)
    g.parse(KG_DIR / "ontology.ttl")
    g.parse(KG_DIR / "glossary.ttl")

    for a in d["accounts"].values():
        s = iri(a["account_id"])
        g.add((s, RDF.type, NS.Account))
        g.add((s, NS.tier, Literal(a["tier"])))
        g.add((s, NS.jurisdiction, Literal(a["jurisdiction"])))
        g.add((s, NS.hasOwnLicence, Literal(a["regulatory_licence_id"])))
        g.add((s, NS.licenceStatus, Literal(a["licence_status"])))
        g.add((s, NS.licenceExpiry, _date(a["licence_expiry"])))
        g.add((s, NS.accountStatus, Literal(a["account_status"])))
        g.add((s, NS.verifiedShipTo, Literal(a["verified_ship_to_address"])))
        if a["parent_account_id"]:
            if a["contract_ref"] == "INHERIT_PARENT":
                g.add((s, NS.inheritsCommercialTermsFrom, iri(a["parent_account_id"])))
            else:
                g.add((s, NS.hasParent, iri(a["parent_account_id"])))
        if a["contract_ref"] != "INHERIT_PARENT":
            g.add((s, NS.hasContract, iri(a["contract_ref"])))

    for p in d["products"].values():
        s = iri(p["product_id"])
        g.add((s, RDF.type, CLASS_OF[p["product_class"]]))
        g.add((s, NS.maxExcursionHours, Literal(p["max_cumulative_excursion_hours"])))
        g.add((s, NS.unitPrice, Literal(p["unit_price_usd"])))

    for l in d["lots"].values():
        s = iri(l["lot_id"])
        g.add((s, RDF.type, NS.Lot))
        g.add((s, NS.ofProduct, iri(l["product_id"])))
        g.add((s, NS.lotStatus, Literal(l["lot_status"])))
        g.add((s, NS.atHub, Literal(l["hub"])))
        g.add((s, NS.usableQty, Literal(l["usable_qty"])))
        g.add((s, NS.expiry, _date(l["expiry_date"])))

    for sh in d["shipments"].values():
        s = iri(sh["shipment_id"])
        g.add((s, RDF.type, NS.Shipment))
        g.add((s, NS.shipsTo, iri(sh["account_id"])))
        g.add((s, NS.fromLot, iri(sh["lot_id"])))
        g.add((s, NS.orderValue, Literal(sh["order_value_usd"])))
        g.add((s, NS.subrogationOpen, Literal(bool(sh["subrogation_open"]))))
        g.add((s, NS.shipmentStatus, Literal(sh["shipment_status"])))
        g.add((s, NS.excursionClass, Literal(excursion(sh["shipment_id"])["class"])))

    for st in d["staff"].values():
        s = iri(st["staff_id"])
        g.add((s, RDF.type, NS.Staff))
        g.add((s, NS.role, Literal(st["role"])))
        g.add((s, NS.availability, Literal(st["availability_status"])))
        g.add((s, NS.canApproveQARelease, Literal(bool(st["can_approve_qa_release"]))))

    return g


@lru_cache(maxsize=1)
def base_graph():
    # OWL RL reasoning adds the facts nobody typed:
    #   GeneTherapy -> ControlledProduct, lot status -> QuarantinedLot / RecalledLot,
    #   shipment -> carriesProduct (property chain), child -> hasEffectiveContract (property chain).
    g = Graph()
    g.bind("ns", NS)
    for t in asserted_graph():
        g.add(t)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(g)
    return g


@lru_cache(maxsize=1)
def shapes_graph():
    g = Graph()
    g.parse(KG_DIR / "shapes.ttl")
    return g


# ---------- questions asked of the graph (multi-hop) ----------
def effective_contract(account_id):
    q = """SELECT ?c WHERE { ?a ns:hasEffectiveContract ?c }"""
    rows = base_graph().query(q, initNs={"ns": NS}, initBindings={"a": iri(account_id)})
    return sorted(str(r.c).split("#")[-1] for r in rows)


def is_controlled(product_id):
    return (iri(product_id), RDF.type, NS.ControlledProduct) in base_graph()


def is_a(entity_id, cls):
    return (iri(entity_id), RDF.type, NS[cls]) in base_graph()


# ---------- the bouncer ----------
_n = count(1)


def check_action(action: dict):
    """Validate one proposed action. Returns a list of {rule, message} violations (empty = passes)."""
    g = base_graph()
    node = URIRef(f"https://northstar.example/action#{next(_n)}")
    triples = action_triples(action, node)
    for t in triples:
        g.add(t)
    try:
        conforms, report, _ = validate(g, shacl_graph=shapes_graph(), inference="none",
                                       allow_warnings=True, advanced=True, inplace=True)
    finally:
        for t in triples:
            g.remove(t)
    if conforms:
        return []
    out = []
    for r in report.objects(None, SH.result):
        if report.value(r, SH.focusNode) != node:
            continue
        msg = str(report.value(r, SH.resultMessage))
        rule = msg[1:msg.index("]")] if msg.startswith("[") else "R??"
        out.append({"rule": rule, "message": msg[msg.index("]") + 2:] if msg.startswith("[") else msg})
    uniq = sorted({(v["rule"], v["message"]) for v in out})
    return [{"rule": r, "message": m} for r, m in uniq]


def action_triples(action: dict, node):
    """The proposed action as RDF triples: what the bouncer actually checks."""
    triples = [(node, RDF.type, NS.ActionRequest), (node, NS.actionType, Literal(action["type"]))]
    ref = {"shipment_id": NS.onShipment, "account_id": NS.forAccount,
           "replacement_lot_id": NS.replacementLot, "lot_id": NS.targetLot}
    lit = {"amount_usd": NS.amountUsd, "quantity": NS.quantity, "new_address": NS.newAddress,
           "split_into": NS.splitInto, "requester_is_qp": NS.requesterIsQP,
           "also_requests_replacement": NS.alsoRequestsReplacement}
    for k, p in ref.items():
        if action.get(k):
            triples.append((node, p, iri(action[k])))
    for k, p in lit.items():
        if action.get(k) not in (None, ""):
            v = action[k]
            triples.append((node, p, Literal(float(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else Literal(v)))
    return triples
