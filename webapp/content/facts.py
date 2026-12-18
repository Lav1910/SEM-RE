"""Client facts sheet (change 100, phase 2). One fact per row, with where it came from and who verified it.

Rules (decided 2026-12-18)
- Imported facts start unverified. Only verified facts can back a claim in a draft.
- Business facts need the client's AM to verify them: warranties and guarantees, licences/insurance/certifications/
  memberships/awards, prices and financing, service areas, years in business and project counts. When a client has no
  AM in Keystone, an admin verifies them. Everything else can be verified by an admin or the client's AM.
- Every verification, rejection and edit is recorded with who and when.
"""
from webapp import db

from .core import log, now

CATEGORIES = [("service", "Services"), ("area", "Service area"), ("business", "Business facts (years, projects)"),
              ("credential", "Licences, insurance, memberships, awards"), ("warranty", "Warranties and guarantees"),
              ("pricing", "Prices and financing"), ("process", "Process"), ("proof", "Proof and testimonials"),
              ("people", "People"), ("contact", "Contact details"), ("voice", "Voice and words to avoid"), ("other", "Other")]
CATEGORY_LABEL = dict(CATEGORIES)
AM_ONLY = {"area", "business", "credential", "warranty", "pricing"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ct_facts (
  id {pk}, client_id INTEGER NOT NULL, category TEXT NOT NULL, label TEXT NOT NULL, value TEXT NOT NULL,
  source TEXT, source_ref TEXT, note TEXT, status TEXT NOT NULL DEFAULT 'unverified', verified_by TEXT, verified_at {real},
  created_by TEXT, created_at {real} NOT NULL, updated_at {real}
);
CREATE INDEX IF NOT EXISTS ct_facts_client ON ct_facts(client_id)
"""


def for_client(client_id, include_rejected=False):
    rows = [dict(r) for r in db.q("SELECT * FROM ct_facts WHERE client_id=? ORDER BY category, id", (client_id,))]
    return rows if include_rejected else [r for r in rows if r["status"] != "rejected"]


def am_only(category):
    return category in AM_ONLY


def can_verify(fact_category, client, role, my_person_id):
    """Admins verify anything that doesn't need the AM; AM-only facts need the client's AM (an admin when there's none)."""
    is_am = role == "am" and my_person_id and client.get("am_id") == my_person_id
    if am_only(fact_category):
        return bool(is_am or (role == "admin" and not client.get("am_id")))
    return bool(is_am or role == "admin")


def add(client_id, category, label, value, source, source_ref=None, note=None, by=None):
    if category not in CATEGORY_LABEL:
        category = "other"
    fid = db.x("""INSERT INTO ct_facts (client_id, category, label, value, source, source_ref, note, status, created_by, created_at, updated_at)
                  VALUES (?,?,?,?,?,?,?, 'unverified', ?,?,?)""",
               (client_id, category, label.strip()[:120], value.strip()[:2000], source, source_ref, note, by, now(), now()))
    log("fact_added", client_id=client_id, actor=by, detail={"fact_id": fid, "category": category, "label": label, "source": source})
    return fid


def set_status(fact, status, by, role, note=None):
    db.x("UPDATE ct_facts SET status=?, verified_by=?, verified_at=?, note=COALESCE(?, note), updated_at=? WHERE id=?",
         (status, by if status == "verified" else None, now() if status == "verified" else None, note, now(), fact["id"]))
    log(f"fact_{status}", client_id=fact["client_id"], actor=by, role=role,
        detail={"fact_id": fact["id"], "label": fact["label"], "value": fact["value"], "note": note})


def edit(fact, value, by, role):
    """A changed fact goes back to unverified: the new wording needs its own check."""
    db.x("UPDATE ct_facts SET value=?, status='unverified', verified_by=NULL, verified_at=NULL, updated_at=? WHERE id=?",
         (value.strip()[:2000], now(), fact["id"]))
    log("fact_edited", client_id=fact["client_id"], actor=by, role=role, detail={"fact_id": fact["id"], "before": fact["value"], "after": value})


def for_prompt(facts):
    """The facts block a model sees: id, category, status. Unverified facts are shown so the check can name them."""
    lines = []
    for f in facts:
        lines.append(f"[F{f['id']}] ({f['category']}, {f['status'].upper()}) {f['label']}: {f['value']}")
    return "\n".join(lines) or "(no facts on file)"
