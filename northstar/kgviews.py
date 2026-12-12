"""Read-only views of the four knowledge layers for the demo screen:
glossary (SKOS), ontology (OWL), knowledge graph (RDF + reasoning) and the bouncer (SHACL).
Nothing here makes a decision; it only shows what graph.py and the TTL files already hold.
"""
from functools import lru_cache

from rdflib import RDF, RDFS, Graph, Namespace, URIRef
from rdflib.namespace import SKOS

from .config import KG_DIR
from .data import load
from .graph import NS, action_triples, asserted_graph, base_graph, shapes_graph  # noqa: F401

SH = Namespace("http://www.w3.org/ns/shacl#")
DCT = Namespace("http://purl.org/dc/terms/")
OWL = Namespace("http://www.w3.org/2002/07/owl#")


def short(x):
    s = str(x)
    return s.split("#")[-1] if "#" in s else s


def _q(s):
    return str(s).replace('"', '\\"')


# ---------- Layer 1 · glossary ----------
def glossary_rows():
    g = Graph()
    g.parse(KG_DIR / "glossary.ttl")
    rows = []
    for c in g.subjects(RDF.type, SKOS.Concept):
        broader = next((b for b in g.subjects(SKOS.narrower, c)), None)
        rows.append({
            "Term": str(g.value(c, SKOS.prefLabel)),
            "Meaning of": str(g.value(broader, SKOS.prefLabel)) if broader else "",
            "What people type": ", ".join(sorted(str(a) for a in g.objects(c, SKOS.altLabel))),
            "Decided by (record field)": str(g.value(c, NS.decidedBy) or ""),
            "Owner": str(g.value(c, NS.owner) or "").replace("_", " "),
            "Source": str(g.value(c, DCT.source) or ""),
        })
    # ambiguous parent first, then its meanings
    rows.sort(key=lambda r: (r["Meaning of"] or r["Term"], r["Meaning of"] != ""))
    return rows


# ---------- Layer 2 · ontology ----------
# relations between the classes (domain -> range); dashed ones are inferred by a property chain
RELATIONS = [
    ("Shipment", "fromLot", "Lot", False), ("Lot", "ofProduct", "Product", False),
    ("Shipment", "shipsTo", "Account", False), ("Account", "hasParent", "Account", False),
    ("Account", "hasContract", "Contract", False),
    ("Shipment", "carriesProduct\n= fromLot ∘ ofProduct", "Product", True),
    ("Account", "hasEffectiveContract\n= inheritsTermsFrom ∘ hasContract", "Contract", True),
    ("ActionRequest", "onShipment", "Shipment", False), ("ActionRequest", "forAccount", "Account", False),
]


@lru_cache(maxsize=1)
def ontology_graph():
    g = Graph()
    g.parse(KG_DIR / "ontology.ttl")
    return g


def ontology_dot():
    g = ontology_graph()
    sub = [(short(c), short(p)) for c, p in g.subject_objects(RDFS.subClassOf)
           if isinstance(c, URIRef) and isinstance(p, URIRef) and str(c).startswith(str(NS))]
    main = {"Account", "Product", "Lot", "Shipment", "Staff", "ActionRequest", "Contract"}
    lines = ['digraph O { rankdir=LR; bgcolor="transparent"; nodesep=0.25; ranksep=0.5;',
             'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, '
             'fillcolor="#f1f5f9", color="#94a3b8"];', 'edge [fontname="Helvetica", fontsize=9, color="#64748b"];']
    for m in main:
        lines.append(f'"{m}" [fillcolor="#ccfbf1", color="#0f766e", fontcolor="#134e4a", penwidth=1.4];')
    for c, p in sub:
        hi = ' fillcolor="#fee2e2", color="#dc2626"' if c in ("GeneTherapy", "ControlledSubstance", "ControlledProduct") else ""
        lines.append(f'"{c}" [{hi}];' if hi else f'"{c}";')
        lines.append(f'"{c}" -> "{p}" [label="is a", arrowhead=empty, color="#94a3b8", fontcolor="#94a3b8"];')
    for a, lab, b, inferred in RELATIONS:
        style = 'style=dashed, color="#7c3aed", fontcolor="#7c3aed"' if inferred else 'color="#0f766e", fontcolor="#0f766e"'
        lines.append(f'"{a}" -> "{b}" [label="{_q(lab)}", {style}];')
    lines.append('"Account" -> "Account" [label="licence: never inherited", style=dotted, color="#dc2626", '
                 'fontcolor="#dc2626", arrowhead=none];')
    lines.append("}")
    return "\n".join(lines)


def ontology_rows():
    g = ontology_graph()
    rows = []
    for s, src in g.subject_objects(DCT.source):
        if not isinstance(s, URIRef):
            continue
        what = []
        for p in g.objects(s, RDFS.subClassOf):
            if isinstance(p, URIRef):
                what.append(f"is a {short(p)}")
        ch = g.value(s, OWL.propertyChainAxiom)
        if ch is not None:
            what.append(" ∘ ".join(short(x) for x in g.items(ch)))
        for eq in g.objects(s, OWL.equivalentClass):
            v = g.value(eq, OWL.hasValue)
            if v is not None:
                what.append(f"anything with {short(g.value(eq, OWL.onProperty))} = {v}")
        rows.append({"Axiom": short(s), "Says": "; ".join(what) or "sub-property of hasParent", "Source": str(src)})
    return sorted(rows, key=lambda r: r["Axiom"])


# ---------- Layer 3 · knowledge graph ----------
INFERENCES = [  # (what a person would say, the axiom, how to count it)
    ("A shipment carries a product", "carriesProduct = fromLot ∘ ofProduct", ("pred", "carriesProduct")),
    ("A child clinic's effective contract is its parent's", "hasEffectiveContract = inheritsTermsFrom ∘ hasContract",
     ("pred", "hasEffectiveContract")),
    ("A gene therapy is a controlled product", "GeneTherapy ⊑ ControlledProduct", ("type", "ControlledProduct")),
    ("A lot with status QUARANTINE is a quarantined lot", "QuarantinedLot ≡ lotStatus = QUARANTINE", ("type", "QuarantinedLot")),
    ("A lot with status RECALL is a recalled lot", "RecalledLot ≡ lotStatus = RECALL", ("type", "RecalledLot")),
    ("Quarantined, recalled and expired lots are all locked", "…Lot ⊑ LockedLot", ("type", "LockedLot")),
    ("An account with status SUSPENDED is suspended", "SuspendedAccount ≡ accountStatus = SUSPENDED", ("type", "SuspendedAccount")),
    ("An account with status CREDIT_HOLD is on credit hold", "CreditHoldAccount ≡ accountStatus = CREDIT_HOLD",
     ("type", "CreditHoldAccount")),
]


@lru_cache(maxsize=1)
def graph_stats():
    a, g = asserted_graph(), base_graph()
    rows = []
    for say, axiom, (kind, name) in INFERENCES:
        if kind == "pred":
            n = sum(1 for t in g.triples((None, NS[name], None)) if t not in a)
        else:
            n = sum(1 for s in g.subjects(RDF.type, NS[name]) if (s, RDF.type, NS[name]) not in a)
        rows.append({"What the reasoner adds": say, "Axiom (OWL)": axiom, "New facts": n})
    return {"asserted": len(a), "total": len(g), "inferred": len(g) - len(a), "rows": rows}


BASE = {"Shipment", "Lot", "Account", "Product", "Staff"}


def _types(node):
    g, a = base_graph(), asserted_graph()
    out = []
    for t in g.objects(node, RDF.type):
        if isinstance(t, URIRef) and str(t).startswith(str(NS)) and short(t) not in BASE:
            out.append((short(t), (node, RDF.type, t) not in a))
    return sorted(set(out))


def _lit(node, prop):
    v = base_graph().value(node, NS[prop])
    return "" if v is None else str(v)


def shipment_subgraph(sid):
    """Nodes, edges and triples around one shipment, each marked asserted or inferred."""
    g, a, d = base_graph(), asserted_graph(), load()
    S = NS[sid]
    if (S, RDF.type, NS.Shipment) not in g:
        return None
    L, A = g.value(S, NS.fromLot), g.value(S, NS.shipsTo)
    P = g.value(L, NS.ofProduct) if L is not None else None
    parent = g.value(A, NS.hasParent) if A is not None else None
    contracts = sorted(set(g.objects(A, NS.hasEffectiveContract))) if A is not None else []
    own = set(g.objects(A, NS.hasContract)) if A is not None else set()
    prod = d["products"].get(short(P), {}) if P is not None else {}
    acc = d["accounts"].get(short(A), {}) if A is not None else {}
    nodes = {
        "S": (sid, [f"status {_lit(S, 'shipmentStatus')}", f"value ${float(_lit(S, 'orderValue') or 0):,.0f}",
                    f"excursion {_lit(S, 'excursionClass')}", f"insurance claim open: {_lit(S, 'subrogationOpen')}"], S),
        "L": (short(L), [f"status {_lit(L, 'lotStatus')}", f"hub {_lit(L, 'atHub')}", f"expiry {_lit(L, 'expiry')}"], L),
        "P": (short(P), [prod.get("product_name", "").split(" (")[0], f"max {_lit(P, 'maxExcursionHours')} h out of range"], P),
        "A": (short(A), [acc.get("account_name", ""), f"{_lit(A, 'tier')} · {_lit(A, 'jurisdiction')}",
                         f"own licence {_lit(A, 'licenceStatus')} (exp {_lit(A, 'licenceExpiry')})",
                         f"account {_lit(A, 'accountStatus')}"], A),
    }
    if parent is not None:
        pa = d["accounts"].get(short(parent), {})
        nodes["PAR"] = (short(parent), [pa.get("account_name", ""), f"{_lit(parent, 'tier')}",
                                        f"own licence {_lit(parent, 'licenceStatus')}"], parent)
    edges = [("S", "fromLot", "L", False), ("L", "ofProduct", "P", False), ("S", "shipsTo", "A", False),
             ("S", "carriesProduct", "P", (S, NS.carriesProduct, P) not in a)]
    if parent is not None:
        edges.append(("A", "inheritsCommercialTermsFrom" if (A, NS.inheritsCommercialTermsFrom, parent) in a
                      else "hasParent", "PAR", False))
    for i, c in enumerate(contracts):
        key = f"C{i}"
        nodes[key] = (short(c), ["contract"], c)
        if c in own:
            edges.append(("A", "hasContract", key, False))
        else:
            edges.append(("A", "hasEffectiveContract", key, True))
            if parent is not None:
                edges.append(("PAR", "hasContract", key, False))
    types = {k: _types(v[2]) for k, v in nodes.items() if not k.startswith("C")}
    return {"nodes": nodes, "edges": edges, "types": types, "parent": parent is not None}


def shipment_dot(sid):
    sg = shipment_subgraph(sid)
    if not sg:
        return None
    colour = {"S": "#e0f2fe", "L": "#fef9c3", "P": "#fce7f3", "A": "#dcfce7", "PAR": "#dcfce7"}
    lines = ['digraph K { rankdir=LR; bgcolor="transparent"; nodesep=0.3; ranksep=0.55;',
             'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, color="#94a3b8"];',
             'edge [fontname="Helvetica", fontsize=9];']
    for k, (name, facts, _) in sg["nodes"].items():
        body = "\\n".join(_q(f) for f in facts if f)
        fill = colour.get(k, "#f1f5f9")
        bad = any(x in body for x in ("RECALL", "QUARANTINE", "EXPIRED", "SUSPENDED", "TERMINAL", "claim open: true")) or \
            ("own licence" in body and "ACTIVE" not in body)
        pen = ', color="#dc2626", penwidth=1.8' if bad else ""
        lines.append(f'"{k}" [label="{_q(name)}\\n{body}", fillcolor="{fill}"{pen}];')
    for a_, lab, b, inferred in sg["edges"]:
        st = 'style=dashed, color="#7c3aed", fontcolor="#7c3aed"' if inferred else 'color="#334155", fontcolor="#334155"'
        lines.append(f'"{a_}" -> "{b}" [label="{lab}{" (inferred)" if inferred else ""}", {st}];')
    for k, ts in sg["types"].items():
        for t, inferred in ts:
            n = f"T_{t}"
            lines.append(f'"{n}" [label="{t}", shape=ellipse, style=filled, fillcolor="#ffffff", fontsize=9, '
                         f'color="{"#7c3aed" if inferred else "#94a3b8"}", fontcolor="{"#7c3aed" if inferred else "#475569"}"];')
            st = 'style=dashed, color="#7c3aed"' if inferred else 'color="#cbd5e1"'
            lines.append(f'"{k}" -> "{n}" [label="a", fontsize=8, arrowhead=empty, {st}];')
    if sg["parent"]:
        lines.append('"PAR" -> "A" [label="licence: NOT inherited", style=dotted, color="#dc2626", '
                     'fontcolor="#dc2626", arrowhead=none];')
    lines.append("}")
    return "\n".join(lines)


def shipment_triples(sid):
    sg = shipment_subgraph(sid)
    if not sg:
        return []
    g, a = base_graph(), asserted_graph()
    keep = {v[2] for v in sg["nodes"].values()}
    rows = []
    for s in keep:
        for p, o in g.predicate_objects(s):
            if not str(p).startswith(str(NS)) and p != RDF.type:
                continue
            if p == RDF.type and not str(o).startswith(str(NS)):
                continue
            rows.append({"subject": short(s), "predicate": "a" if p == RDF.type else short(p), "object": short(o),
                         "how we know": "🟣 inferred by OWL reasoning" if (s, p, o) not in a else "records"})
    return sorted(rows, key=lambda r: (r["subject"], r["how we know"], r["predicate"]))


# ---------- Layer 4 · the bouncer ----------
def rules():
    g = shapes_graph()
    out = []
    for x, m in g.subject_objects(SH.message):
        m = str(m)
        if not m.startswith("["):
            continue
        rid, text = m[1:m.index("]")], m[m.index("]") + 2:]
        src = text[text.rfind("(") + 1:-1] if text.endswith(")") else ""
        sel = g.value(x, SH.select)
        out.append({"rule": rid, "text": text[:text.rfind("(")].strip() if src else text, "source": src,
                    "sparql": str(sel).strip() if sel else "sh:in (allowed action types)"})
    return sorted(out, key=lambda r: r["rule"])


def turtle(triples):
    lines = []
    for s, p, o in triples:
        pp = "a" if p == RDF.type else f"ns:{short(p)}"
        oo = f"ns:{short(o)}" if isinstance(o, URIRef) else (f'"{o}"' if isinstance(o.toPython(), str) else str(o))
        lines.append(f"    {pp} {oo}")
    return "_:action\n" + " ;\n".join(lines) + " ."


FLOW_DOT = """digraph F { rankdir=LR; bgcolor="transparent"; nodesep=0.35; ranksep=0.45;
node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, color="#94a3b8", fillcolor="#f8fafc"];
edge [fontname="Helvetica", fontsize=9, color="#64748b"];
T [label="Ticket"];
M [label="Model reads\\n(proposes, never decides)", fillcolor="#e0f2fe"];
A [label="Proposed action\\nas RDF triples"];
subgraph cluster_k { label="Knowledge layers"; fontname="Helvetica"; fontsize=10; color="#cbd5e1"; style="rounded";
  G [label="1 Glossary\\nSKOS", fillcolor="#ccfbf1"]; O [label="2 Ontology\\nOWL", fillcolor="#ccfbf1"];
  K [label="3 Knowledge graph\\nRDF + OWL-RL", fillcolor="#ccfbf1"]; G -> O -> K; }
B [label="4 The bouncer\\nSHACL · 17 rules", fillcolor="#fde68a", color="#b45309", penwidth=1.6];
X [label="BLOCKED\\nrule id + SOP cited", fillcolor="#fee2e2", color="#dc2626"];
E [label="Escalate to an\\nactive person"];
P [label="Tool preview\\n(tool re-checks rules)", fillcolor="#dcfce7"];
H [label="Named person\\nconfirms", fillcolor="#dcfce7"];
W [label="ERP write", fillcolor="#dcfce7"];
T -> M -> A -> B; K -> B [label="facts"]; B -> X [label="violation", color="#dc2626", fontcolor="#dc2626"];
X -> E; B -> P [label="conforms", color="#15803d", fontcolor="#15803d"]; P -> H -> W; }"""
