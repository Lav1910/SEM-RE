"""ClickUp write-back for the SEO tasks view (change 101). The read connector (clickup.py) stays GET-only; every write goes
through here, and only to these endpoints:

  PUT  /task/{id}             status, start/due dates, assignees
  POST /task/{id}/comment     a comment (always prefixed with who sent it from Keystone)
  POST/DELETE /task/{id}/tag/{name}   adding or removing one of the space's existing tags (change 117)
  POST /list/{id}/task        a new task in a list
  POST /team/{id}/webhook     live updates (an owner's one-off setup)
  DELETE /webhook/{id}        switching live updates off

Anything else is refused before a request is made. Whether a write may happen at all (off / test list only / on) is
decided by webapp.cc.seo before calling here. Same token, spacing and retry rules as the read connector, except that a
write is never retried after ClickUp answered (no double comments or tasks).
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import clickup

ALLOWED = [("PUT", re.compile(r"^/task/[A-Za-z0-9_-]+$")),
           ("POST", re.compile(r"^/task/[A-Za-z0-9_-]+/comment$")),
           ("POST", re.compile(r"^/task/[A-Za-z0-9_-]+/tag/[A-Za-z0-9%._~-]+$")),
           ("DELETE", re.compile(r"^/task/[A-Za-z0-9_-]+/tag/[A-Za-z0-9%._~-]+$")),
           ("POST", re.compile(r"^/list/[0-9]+/task$")),
           ("POST", re.compile(r"^/team/[0-9]+/webhook$")),
           ("DELETE", re.compile(r"^/webhook/[A-Za-z0-9_-]+$"))]


class NotAllowed(Exception):
    pass


def allowed(method, path):
    return any(m == method and rx.match(path) for m, rx in ALLOWED)


def send(method, path, body=None, calls=None):
    if not allowed(method, path):
        raise NotAllowed(f"{method} {path.split('?')[0]} isn't a write Keystone makes")
    tok = clickup.token()
    if not tok:
        raise clickup.NotConnected("ClickUp token not set")
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(3):
        with clickup._gap_lock:
            wait = clickup._last[0] + clickup.MIN_GAP - time.time()
            if wait > 0:
                time.sleep(wait)
            clickup._last[0] = time.time()
        req = urllib.request.Request(clickup.API + path, data=data, method=method,
                                     headers={"Authorization": tok, "Accept": "application/json", "Content-Type": "application/json",
                                              "User-Agent": "hbm-command-center/1"})
        try:
            with clickup._open(req, 30) as r:
                if calls is not None:
                    calls[0] += 1
                raw = r.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            if calls is not None:
                calls[0] += 1
            if e.code == 429:  # refused before doing anything: safe to wait and send again
                reset = e.headers.get("X-RateLimit-Reset")
                try:
                    time.sleep(min(60, max(1, int(reset) - time.time())) if reset else 5 * 2 ** attempt)
                except ValueError:
                    time.sleep(5 * 2 ** attempt)
                continue
            detail = ""
            try:
                detail = (json.loads(e.read().decode("utf-8", "replace") or "{}").get("err") or "")[:200]
            except (ValueError, AttributeError):
                pass
            if e.code in (401, 403):
                raise clickup.ClickUpError(f"ClickUp refused the change (HTTP {e.code}){': ' + detail if detail else ''}")
            raise clickup.ClickUpError(f"ClickUp answered HTTP {e.code}{': ' + detail if detail else ''}")
        except (urllib.error.URLError, TimeoutError, OSError):
            # the request may or may not have reached ClickUp: don't send it twice
            raise clickup.ClickUpError("ClickUp didn't answer. The change may or may not have gone through: refresh to check.")
    raise clickup.ClickUpError("ClickUp kept asking to slow down; nothing was changed. Try again in a minute.")
