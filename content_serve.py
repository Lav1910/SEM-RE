#!/usr/bin/env python3
"""Content module staging app (change 100): its own local app and database, apart from live Keystone.

  .venv/bin/python content_serve.py            # http://127.0.0.1:8110

Reads settings from .env in this folder (never printed). DATABASE_URL there should be the Neon *branch* made for
staging: a full copy with real data, so nothing done here touches live Keystone. Without DATABASE_URL it uses an
empty local database in .content-staging/ (for building only, no real data).
Background jobs are off here (HBM_NO_JOBS=1): no audits, syncs or AI calls run unless a person presses a button.
"""
import logging
import os
import sys
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))


def load_env(path):
    """KEY=value lines; quotes stripped; existing environment wins. Values are never logged."""
    if not os.path.exists(path):
        return []
    names = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v
            names.append(k)
    return names


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("hbm.content")
    loaded = load_env(os.path.join(HERE, ".env"))
    os.environ.setdefault("HBM_CONTENT", "1")
    os.environ.setdefault("HBM_COMMAND_CENTER", "1")
    os.environ.setdefault("HBM_NO_JOBS", "1")
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
    if url:
        if "DATABASE_URL" not in loaded and "POSTGRES_URL" not in loaded:
            sys.exit("DATABASE_URL came from your shell, not from .env. Put the Neon branch in .env so staging can't touch live Keystone by accident.")
        log.info("Staging database: %s (from .env). Make sure this is the Neon branch, not the live database.", urlparse(url).hostname)
    else:
        os.environ.setdefault("HBM_DATA_DIR", os.path.join(HERE, ".content-staging"))
        log.warning("No DATABASE_URL in .env: using a local database in %s (not the Neon branch, so no real Keystone data).", os.environ["HBM_DATA_DIR"])
    if not os.environ.get("COMMAND_CENTER_EMAILS"):
        log.warning("COMMAND_CENTER_EMAILS isn't set, so nobody is a content admin. Add it to .env.")
    from waitress import serve
    from webapp.app import create_app
    app = create_app()
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("CONTENT_PORT", "8110"))
    log.info("Content staging on http://%s:%s/content", host, port)
    serve(app, host=host, port=port, threads=8)
