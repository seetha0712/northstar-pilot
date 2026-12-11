"""Loads the client's exports into plain dicts keyed by ID.

These are the "systems of record". Nothing here interprets the data;
interpretation happens in the ontology, the graph and the rules.
"""
import csv
import json
from functools import lru_cache

from .config import EXPORTS

BOOL = {"true": True, "false": False, "True": True, "False": False}


def _csv(name, key):
    with open(EXPORTS / name, newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        for k, v in r.items():
            if v in BOOL:
                r[k] = BOOL[v]
        out[r[key]] = r
    return out


def _num(d, *fields):
    for row in d.values():
        for f in fields:
            if row.get(f) not in (None, ""):
                row[f] = float(row[f])
    return d


@lru_cache(maxsize=1)
def load():
    accounts = _csv("accounts.csv", "account_id")
    products = _num(_csv("products.csv", "product_id"),
                    "min_temp_c", "max_temp_c", "max_cumulative_excursion_hours", "unit_price_usd")
    lots = _num(_csv("inventory_lots.csv", "lot_id"), "usable_qty", "quarantined_or_blocked_qty")
    shipments = _num(_csv("shipments.csv", "shipment_id"), "quantity", "order_value_usd")
    staff = _num(_csv("staff_authority.csv", "staff_id"), "max_credit_approval_usd")
    sensors = {s["shipment_id"]: s for s in json.load(open(EXPORTS / "temperature_logs.json"))}
    regulatory = json.load(open(EXPORTS / "regulatory_rules.json"))
    api_spec = json.load(open(EXPORTS / "legacy_erp_api_spec.json"))
    return {
        "accounts": accounts, "products": products, "lots": lots,
        "shipments": shipments, "staff": staff, "sensors": sensors,
        "regulatory": regulatory, "api_spec": api_spec,
    }
