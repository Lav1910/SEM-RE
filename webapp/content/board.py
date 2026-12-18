"""What each client owes this month in blogs and GBP posts, what's done, and what's left (change 100). Pure functions.

Rules
- Owed comes from Keystone's scope for the month (webapp.cc.ledger.scope_qty). It is never typed in here. No scope row means
  "scope missing", never zero.
- Each owed piece is a slot. A slot is filled, in order, by a content item made in this module, then by a post Keystone
  already verified live this month (found on the site or the Business Profile, made outside this module). Empty slots
  are "Not started".
- Checked = verified live: the module's own live check, or Keystone's verification (blog: the URL answered 200, isn't
  noindex and its canonical points to itself; GBP: Google shows the post on the connected profile).
- Due dates: an item's own due date, otherwise a target spread evenly through the month (2 blogs: the 16th and the last
  day). ClickUp tasks for the month are listed alongside, not matched to slots: one task often covers several posts
  (a "GBP posts (8)" task) or isn't a post at all, so matching by date would be wrong.
- Colour: green when every owed slot is Checked; red when a slot is past its due date (or the month is over) and not
  Checked; amber when work is left but nothing is late yet. Gray when nothing can be judged (scope missing, nothing
  owed, before launch or before tracking started).
"""
import calendar
import datetime
import math

from webapp.cc.core import month_end, month_of, month_start, ts_date
from webapp.cc.ledger import GBP_ITEMS, first_owed_month, scope_qty

from .core import KINDS, STAGE_INDEX

DONE = "checked"


def spread_due(month, n):
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    first = month_start(month)
    return [first + datetime.timedelta(days=math.ceil(days * k / n) - 1) for k in range(1, n + 1)]


def _verified(deliverables, kind, month, google_only):
    ds = [d for d in deliverables if d["item"] == kind and d["month"] == month and not d.get("not_ours") and not d.get("merged_into")]
    v = [d for d in ds if d.get("verified_at") and (not google_only or d.get("source") == "gbp")]
    return sorted(v, key=lambda d: d.get("published_at") or d.get("verified_at") or 0)


def _task_dues(tasks, kind, month):
    a, b = month_start(month), month_end(month)
    out = []
    for t in tasks:
        if t.get("item") != kind or not t.get("due"):
            continue
        d = ts_date(t["due"])
        if a <= d <= b:
            out.append((d, t))
    return sorted(out, key=lambda x: x[0])


def kind_month(client, scope, deliverables, tasks, items, kind, month, today, start=None, gbp_connected=False):
    """Slots and counts for one kind (blog or gbp_post) in one month."""
    owed = scope_qty(scope, kind, month)
    cur = month_of(today)
    first = first_owed_month(client.get("go_live"), start)
    if start and month < start:
        state = "not_tracked"
    elif first and month < first:
        state = "pre_launch"
    elif owed is None:
        state = "scope_missing"
    elif owed <= 0:
        state = "not_owed"
    else:
        state = "owed"
    google_only = gbp_connected and kind in GBP_ITEMS
    verified = _verified(deliverables, kind, month, google_only)
    mine = sorted([i for i in items if i["kind"] == kind and i["month"] == month], key=lambda i: i["slot"])
    linked = {i["deliverable_id"] for i in mine if i.get("deliverable_id")}
    outside = [d for d in verified if d["id"] not in linked]
    n = owed if state == "owed" else 0
    even = spread_due(month, n) if n else []
    slots = []
    for i in mine:
        checked = i["stage"] == DONE or (i.get("deliverable_id") in {d["id"] for d in verified})
        slots.append({"source": "module", "item": i, "stage": DONE if checked else i["stage"], "title": i.get("title"),
                      "keyword": i.get("keyword"), "url": i.get("live_url"), "due": i.get("due")})
    for d in outside:
        slots.append({"source": "outside", "deliverable": d, "stage": DONE, "title": d.get("title"), "keyword": None,
                      "url": d.get("url"), "due": None})
    while len(slots) < n:
        slots.append({"source": "empty", "stage": None, "title": None, "keyword": None, "url": None, "due": None})
    for k, s in enumerate(slots):  # due dates for slots that don't carry their own
        if s["due"] is None and k < n:
            s["due"], s["due_how"] = even[k], "target, spread through the month"
        elif isinstance(s["due"], str):
            s["due"] = datetime.date.fromisoformat(s["due"])
            s.setdefault("due_how", "set on the item")
        s["owed_slot"] = k < n
        s["late"] = bool(s["owed_slot"] and s["stage"] != DONE and s["due"] and (s["due"] < today or month < cur))
        s["days_late"] = max(0, (min(today, month_end(month)) - s["due"]).days) if s["late"] and s["due"] else 0
    owed_slots = [s for s in slots if s["owed_slot"]]
    approved = sum(1 for s in owed_slots if s["stage"] and STAGE_INDEX[s["stage"]] >= STAGE_INDEX["approved"])
    live = sum(1 for s in owed_slots if s["stage"] in ("live", DONE))
    checked = sum(1 for s in owed_slots if s["stage"] == DONE)
    return {"kind": kind, "owed": owed, "state": state, "slots": slots, "approved": approved, "live": live, "checked": checked,
            "extra": max(0, len(slots) - n), "late": sum(1 for s in owed_slots if s["late"]),
            "worst_days": max([s["days_late"] for s in owed_slots] or [0]), "month_over": month < cur,
            "remaining": [s for s in owed_slots if s["stage"] != DONE], "google_only": google_only,
            "tasks": [t for _, t in _task_dues(tasks, kind, month)]}


RED_BEHIND = 2      # red when this many owed items are past their target date...
RED_DAYS_LATE = 7   # ...or any one is this many days past it (decided 2026-12-18)


def client_month(client, scope, deliverables, tasks, items, month, today, start=None, gbp_connected=False):
    kinds = {k: kind_month(client, scope, deliverables, tasks, items, k, month, today, start, gbp_connected) for k, _ in KINDS}
    colour, reason = colour_of(kinds)
    behind = sum(k["late"] for k in kinds.values() if k["state"] == "owed")
    return {"month": month, "kinds": kinds, "colour": colour, "reason": reason, "behind": behind}


def colour_of(kinds):
    owed = [k for k in kinds.values() if k["state"] == "owed"]
    if not owed:
        states = {k["state"] for k in kinds.values()}
        if "scope_missing" in states:
            return "grey", "Scope missing in Keystone, so nothing can be judged"
        if states <= {"pre_launch", "not_tracked"}:
            return "grey", "Nothing owed yet (before launch or before tracking started)"
        return "grey", "No blogs or GBP posts in this month's scope"
    late = sum(k["late"] for k in owed)
    left = sum(len(k["remaining"]) for k in owed)
    worst = max(k["worst_days"] for k in owed)
    if left and any(k["month_over"] for k in owed):
        return "red", f"Month over with {left} owed item{'s' if left != 1 else ''} not live"
    if late >= RED_BEHIND:
        return "red", f"{late} items behind their target dates"
    if late and worst >= RED_DAYS_LATE:
        return "red", f"1 item {worst} days past its target date"
    if late:
        return "amber", f"1 item behind by {worst} day{'s' if worst != 1 else ''}, {left} still to deliver"
    if left:
        return "amber", f"{left} item{'s' if left != 1 else ''} still to deliver, none behind"
    return "green", "Everything owed this month is live and checked"


def history(deliverables, items):
    """Every past blog and GBP post Keystone knows about, newest first, with the module's keyword when it made it."""
    kw = {i["deliverable_id"]: i for i in items if i.get("deliverable_id")}
    rows = []
    for d in deliverables:
        if d["item"] not in ("blog", "gbp_post") or d.get("not_ours") or d.get("merged_into"):
            continue
        if not (d.get("verified_at") or d.get("status") == "published" or d.get("url")):
            continue
        it = kw.get(d["id"])
        baseline = d["month"] == "baseline"
        state = "live" if d.get("verified_at") else ("on_site" if baseline and d.get("url") else "reported")
        rows.append({"kind": d["item"], "title": d.get("title"), "url": d.get("url"), "month": d["month"],
                     "published": d.get("published_at") or d.get("verified_at"), "verified": bool(d.get("verified_at")),
                     "state": state, "how": d.get("verified_how"), "source": d.get("source"),
                     "keyword": it.get("keyword") if it else None, "baseline": baseline})
    return sorted(rows, key=lambda r: r["published"] or 0, reverse=True)
