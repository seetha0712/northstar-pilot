"""Who may approve what, and who is actually at work this week.

Built from staff_authority.csv + SOP-03 §1, SOP-02 §2, SOP-05 §2 and MEMO-2026-11.
Routing never goes to someone ON_LEAVE (INC: Ananya Rao bounce, ticket 1027).
"""
from .data import load

REGION_HUBS = {"US": ["US-EWR"], "EU": ["EU-FRA"], "IN": ["IN-BLR", "IN-HYD"]}


def _active(role, region=None, prefer_hub=None, min_limit=0):
    staff = [s for s in load()["staff"].values()
             if s["role"] == role and s["availability_status"] == "ACTIVE"
             and s["max_credit_approval_usd"] >= min_limit
             and (region is None or s["primary_hub"] in REGION_HUBS[region])]
    staff.sort(key=lambda s: (s["primary_hub"] != prefer_hub, s["staff_id"]))
    return staff


def person(staff_id):
    s = load()["staff"][staff_id]
    return {"staff_id": staff_id, "name": s["full_name"], "role": s["role"], "hub": s["primary_hub"],
            "status": s["availability_status"]}


def ops_lead(region, hub=None):
    return _active("Ops_Team_Lead", region, hub, 15000)[0]["staff_id"]


def qa_person(region):
    """QA Qualified Person for the region (also holds controlled-override authority)."""
    hub = REGION_HUBS[region][0]
    qps = [s for s in _active("QA_Qualified_Person", region, hub) if s["can_approve_qa_release"]]
    return qps[0]["staff_id"]


def compliance(region):
    """Controlled-substance / licence / security owner. EU has a Compliance Officer; elsewhere the regional QP."""
    if region == "EU":
        c = _active("Compliance_Officer", "EU")
        if c:
            return c[0]["staff_id"]
    return qa_person(region)


def finance_controller(region):
    fc = _active("Finance_Controller", region) or _active("Finance_Controller", "US")  # EU has none on file
    return fc[0]["staff_id"]


def vp_ops():
    return _active("VP_Operations")[0]["staff_id"]


def carrier_claims():
    return _active("Carrier_Claims_Specialist")[0]["staff_id"]


def tier1(region, hub=None):
    return _active("Tier1_Support_Agent", region, hub, 2500)[0]["staff_id"]


def credit_approval(amount, region, hub=None):
    """SOP-03 §1. Returns (automated_allowed, [approver ids], tier label)."""
    if amount <= 2500:
        return True, [tier1(region, hub)], "Tier-1 (<= $2,500)"
    if amount <= 15000:
        return False, [ops_lead(region, hub)], "Ops Team Lead ($2,501-$15,000)"
    return False, [finance_controller(region), vp_ops()], "Dual sign-off (> $15,000)"


def reship_approval(value, region, hub=None):
    """SOP-02 §2: replacement above $5,000 needs an ACTIVE Ops Team Lead."""
    if value > 5000:
        return False, [ops_lead(region, hub)], "Ops Team Lead (> $5,000)"
    return True, [tier1(region, hub)], "Tier-1 (<= $5,000)"


def can_approve(staff_id, action, amount=0.0):
    """Hard check used inside the tool layer: is this approver allowed for this action right now?"""
    s = load()["staff"].get(staff_id)
    if not s:
        return False, f"unknown staff id {staff_id}"
    if s["availability_status"] != "ACTIVE":
        return False, f"{s['full_name']} ({staff_id}) is {s['availability_status']}"
    if action == "release_quarantine_lot":
        return (s["can_approve_qa_release"], "approver is not a QA Qualified Person") if not s["can_approve_qa_release"] else (True, "")
    if action in ("issue_credit_memo",) and s["max_credit_approval_usd"] < amount:
        return False, f"{s['full_name']} limit ${s['max_credit_approval_usd']:,.0f} < ${amount:,.0f}"
    return True, ""
