"""Client facts sheet (change 100, phase 2). One fact per row, with where it came from and who verified it.

Rules (decided 2026-12-18)
- Imported facts start unverified. Only verified facts can back a claim in a draft.
- Business facts need the client's AM to verify them: warranties and guarantees, licences/insurance/certifications/
  memberships/awards, prices and financing, service areas, years in business and project counts. When a client has no
  AM in Keystone, an admin verifies them. Everything else can be verified by an admin or the client's AM.
- Every verification, rejection and edit is recorded with who and when.
"""
import re
import time

from webapp import db

from .core import ensure, log, now

CATEGORIES = [("service", "Services"), ("area", "Service area"), ("business", "Business facts (years, projects)"),
              ("credential", "Licences, insurance, memberships, awards"), ("warranty", "Warranties and guarantees"),
              ("pricing", "Prices and financing"), ("process", "Process"), ("proof", "Proof and testimonials"),
              ("people", "People"), ("local", "Local knowledge"), ("faq", "Questions customers ask"),
              ("contact", "Contact details"), ("voice", "Voice and words to avoid"), ("other", "Other")]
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


# ---------------------------------------------------------------- confirmed questionnaire answers (change 111)
# A client's questionnaire answers, once the team has confirmed them in Questionnaires, come into the facts sheet as
# unverified facts: the usual rule still applies (business facts need the AM), and only verified facts back a claim.
QN_CATEGORY = {"projects": "proof", "process": "process", "costs": "pricing", "local": "local", "seasonal": "other",
               "faq": "faq", "stories": "proof"}


def qn_category(section, text):
    if section == "team":
        t = (text or "").lower()
        if re.search(r"warrant|guarant", t):
            return "warranty"
        if re.search(r"licen[cs]|insur|certif|accredit|award|member|bond", t):
            return "credential"
        return "people"
    return QN_CATEGORY.get(section, "other")


def _confirmed_answers(client_id):
    return [dict(r) for r in db.q(
        """SELECT q.id AS qid, q.section, q.text, a.value, a.checked_by, a.checked_at, a.form_id
           FROM qn_answers a JOIN qn_questions q ON q.id=a.question_id JOIN qn_forms f ON f.id=a.form_id
           WHERE f.client_id=? AND a.checked_at IS NOT NULL AND q.removed=0 ORDER BY a.form_id, q.pos""", (client_id,))
        if (r["value"] or "").strip()]


def qn_pending(client_id):
    """How many confirmed answers aren't in the facts sheet yet, or have changed since they came in."""
    ensure()
    have = {r["source_ref"]: r["value"] for r in for_client(client_id, include_rejected=True) if (r["source_ref"] or "").startswith("qn:")}
    return sum(1 for a in _confirmed_answers(client_id) if have.get(f"qn:{a['qid']}") != a["value"].strip()[:2000])


def from_questionnaires(client_id, by):
    """Bring confirmed answers in: new ones are added, changed ones are updated (and go back to unverified)."""
    ensure()
    have = {r["source_ref"]: r for r in for_client(client_id, include_rejected=True) if (r["source_ref"] or "").startswith("qn:")}
    added = updated = 0
    for a in _confirmed_answers(client_id):
        value, ref = a["value"].strip()[:2000], f"qn:{a['qid']}"
        when = time.strftime("%d %b %Y", time.gmtime(a["checked_at"])).lstrip("0")
        if ref in have:
            if have[ref]["value"] != value:
                edit(have[ref], value, by, "import")
                updated += 1
            continue
        add(client_id, qn_category(a["section"], a["text"]), a["text"], value,
            source=f"Questionnaire answer, confirmed by {a['checked_by']} on {when}", source_ref=ref, by=by)
        added += 1
    return added, updated
