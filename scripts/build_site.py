#!/usr/bin/env python3
"""Bake data/live.json into a single static index.html and (optionally) ship it.

  python scripts/build_site.py            # bake out/index.html from data/live.json
  python scripts/build_site.py --collect  # re-collect from the venues first (no state change)
  python scripts/build_site.py --deploy   # bake -> gate -> push to gh-pages if bytes moved

Stdlib only. The page is self-contained: no fetches, no CDN, no fonts.
The daily cron calls this with --deploy after radar.py writes data/live.json.
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
OUT = os.path.join(ROOT, "out")
OUT_HTML = os.path.join(OUT, "index.html")
TEMPLATE = os.path.join(SCRIPTS, "template.html")
DATA_LIVE = os.path.join(ROOT, "data", "live.json")
CLONE = os.path.join(ROOT, "data", "pages-clone")
REPO_URL = "https://github.com/nwfella/paid-research-radar.git"
MARKER = "__RADAR_DATA__"


def log(msg):
    print("site: " + msg, file=sys.stderr)


def collect_live():
    """Fresh full collection, read-only with respect to seen-state and digest."""
    sys.path.insert(0, ROOT)
    import radar  # noqa: E402
    with open(os.path.join(ROOT, "config.json"), "r", encoding="utf-8") as f:
        cfg = json.load(f)
    radar._CFG = cfg
    st = radar.load_state()
    first = st.get("first_run") is None
    items, errors = radar.collect(cfg)
    watch_all, watch_new = [], []
    try:
        for w in radar.src_watch(cfg):
            if w.get("error"):
                continue
            watch_all.append(w)
            prev = st["hashes"].get(w["id"])
            if prev and prev != w["hash"]:
                watch_new.append(w)
            elif not prev and not first:
                watch_new.append(w)
    except Exception as e:  # noqa: BLE001
        errors.append("watch: %s" % e)
    scored = []
    for it in items:
        tier, score, reasons = radar.classify(it, cfg)
        scored.append({"item": it, "tier": tier, "score": score, "why": reasons})
    payload = radar.build_live(scored, errors, watch_all, watch_new,
                               radar.venue_health(items), st.get("seen") or {}, False)
    radar.write_live(payload)
    log("collected %d panels / %d contests / %d bounties (errors: %d)"
        % (len(payload["panels"]), len(payload["contests"]),
           len(payload["bounties"]), len(payload["errors"])))
    return payload


def bake():
    if not os.path.exists(DATA_LIVE):
        raise SystemExit("missing data/live.json — run scripts/build_site.py --collect first")
    with open(DATA_LIVE, "r", encoding="utf-8") as f:
        payload = json.load(f)
    with open(TEMPLATE, "r", encoding="utf-8") as f:
        html = f.read()
    if MARKER not in html:
        raise SystemExit("template marker %s not found" % MARKER)
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("</", "<\\/")
    html = html.replace(MARKER, blob)
    os.makedirs(OUT, exist_ok=True)
    tmp = OUT_HTML + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    os.replace(tmp, OUT_HTML)
    log("baked out/index.html (%.1f KB, %d listings)"
        % (os.path.getsize(OUT_HTML) / 1024.0,
           len(payload["panels"]) + len(payload["contests"]) + len(payload["bounties"])))
    return OUT_HTML


def gate():
    js = os.path.join(SCRIPTS, "verify_site.js")
    r = subprocess.run(["node", js], cwd=ROOT, capture_output=True, text=True)
    for line in (r.stdout or "").strip().splitlines():
        log(line)
    if r.returncode != 0:
        for line in (r.stderr or "").strip().splitlines():
            log(line)
        raise SystemExit("site gate FAILED — not deploying")
    log("site gate passed")


def run(args, cwd=None, check=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise SystemExit("command failed: %s\n%s\n%s"
                         % (" ".join(args), r.stdout, r.stderr))
    return r


def ensure_clone():
    if os.path.isdir(os.path.join(CLONE, ".git")):
        run(["git", "config", "core.autocrlf", "false"], cwd=CLONE)
        run(["git", "fetch", "--depth=1", "origin", "gh-pages", "-q"], cwd=CLONE)
        run(["git", "checkout", "-B", "gh-pages", "FETCH_HEAD", "-q"], cwd=CLONE)
        run(["git", "reset", "--hard", "FETCH_HEAD", "-q"], cwd=CLONE)
        return
    os.makedirs(os.path.dirname(CLONE), exist_ok=True)
    run(["git", "clone", "--branch", "gh-pages", "--depth", "1", REPO_URL, CLONE])
    run(["git", "config", "core.autocrlf", "false"], cwd=CLONE)


def remote_blob_sha(ref="origin/gh-pages"):
    r = run(["git", "rev-parse", ref], cwd=CLONE)
    return r.stdout.strip()


def deploy():
    ensure_clone()
    with open(OUT_HTML, "rb") as f:
        new = f.read()
    # compare against the committed BLOB (bytes), never the checkout (CRLF)
    prev_run = subprocess.run(["git", "show", "HEAD:index.html"], cwd=CLONE,
                              capture_output=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    prev = prev_run.stdout if prev_run.returncode == 0 else b""
    if prev == new:
        log("gh-pages already carries these exact bytes — nothing to push")
        return False
    with open(os.path.join(CLONE, "index.html"), "wb") as f:
        f.write(new)
    run(["git", "add", "index.html"], cwd=CLONE)
    msg = "site: refresh %s" % payload_stamp()
    run(["git", "-c", "user.name=nwfella", "-c", "user.email=nwfella@users.noreply.github.com",
         "commit", "-m", msg, "-q"], cwd=CLONE)
    run(["git", "push", "-q", "origin", "gh-pages"], cwd=CLONE)
    head = run(["git", "rev-parse", "HEAD"], cwd=CLONE).stdout.strip()
    log("pushed gh-pages %s (%s) — %d bytes" % (head[:8], msg, len(new)))
    return True


def payload_stamp():
    try:
        with open(DATA_LIVE, "r", encoding="utf-8") as f:
            return json.load(f).get("generated", "now")
    except Exception:  # noqa: BLE001
        return "now"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--deploy", action="store_true")
    a = ap.parse_args()
    if a.collect:
        collect_live()
    bake()
    gate()
    if a.deploy:
        deploy()


if __name__ == "__main__":
    main()
