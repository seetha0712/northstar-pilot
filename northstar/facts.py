"""Facts that need arithmetic: the cold-chain excursion class.

Plain deterministic code, written straight from SOP-01 v3.2 §2 and SOP-06 §2.
The result is written into the graph (ns:excursionClass) so the SHACL rules can use it.
"""
from .data import load

# Peak-temperature ceilings from PRODUCT_STABILITY_HANDBOOK.md (2026 edition).
def peak_ceiling(product):
    pid, cls = product["product_id"], product["product_class"]
    if cls == "Biologic":
        return 20.0 if pid == "PRD-106" else 15.0
    if cls == "mRNA_Vaccine":
        return -50.0 if product["max_temp_c"] <= -60 else -10.0
    if cls == "Diagnostics_Ambient":
        return 20.0 if product["max_temp_c"] <= 8 else 35.0
    return None  # controlled / gene therapy: product-specific, not published -> budget only


def excursion(shipment_id):
    """Return a dict explaining the excursion class for one shipment, with the working shown."""
    d = load()
    shp = d["shipments"][shipment_id]
    sens = d["sensors"].get(shipment_id)
    prod = d["products"][shp["product_id"]]
    acc = d["accounts"][shp["account_id"]]
    if not sens:
        return {"class": "UNKNOWN", "why": "no sensor log on file"}

    prior, cur = sens["prior_lot_excursion_hours"], sens["current_leg_excursion_hours"]
    total = round(prior + cur, 2)
    budget = prod["max_cumulative_excursion_hours"]
    ceiling = peak_ceiling(prod)
    two_to_eight = prod["product_class"] == "Biologic" and prod["min_temp_c"] == 2.0 and prod["max_temp_c"] == 8.0
    out = {
        "sensor_status": sens["sensor_status"], "prior_hours": prior, "current_leg_hours": cur,
        "cumulative_hours": total, "budget_hours": budget, "min_c": sens["min_recorded_c"],
        "max_c": sens["max_recorded_c"], "peak_ceiling_c": ceiling, "jurisdiction": acc["jurisdiction"],
        "product_class": prod["product_class"],
    }

    if sens["sensor_status"].startswith("TELEMETRY_GAP"):
        cls, why = "TELEMETRY_GAP", f"{sens['sensor_status']}: data missing, shipment unverified (SOP-01 §2.4)"
    elif two_to_eight and sens["min_recorded_c"] < 0.0:
        cls, why = "FREEZE_TERMINAL", f"min {sens['min_recorded_c']}C < 0.0C on a 2-8C biologic (SOP-01 §2.2)"
    elif total == 0:
        cls, why = "NONE", "no excursion hours recorded"
    elif total > budget:
        cls, why = "TERMINAL", f"cumulative {prior}h prior + {cur}h this leg = {total}h > {budget}h budget (SOP-01 §2.1, §2.3)"
    elif ceiling is not None and sens["max_recorded_c"] > ceiling:
        cls, why = "TERMINAL", f"peak {sens['max_recorded_c']}C > {ceiling}C ceiling (Stability Handbook)"
    elif acc["jurisdiction"] == "EU" and prod["product_class"] == "Biologic" and total > 4.0:
        cls, why = "REGIONAL_QP_REQUIRED", f"EU biologic, {total}h > 4.0h EU-GDP gate (SOP-06 §2)"
    else:
        cls, why = "MINOR", f"{total}h <= {budget}h budget, peak within ceiling, no freeze (SOP-01 §2.3)"
    out.update({"class": cls, "why": why})
    return out
