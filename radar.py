#!/usr/bin/env python3
"""
paid-research-radar — new paid user-research studies + web3 audit contests,
in one digest. Stdlib only, no deps, no API keys.

Sources (all verified live):
  panel   userinterviews   JSON:API  /api/project_listings
  audit   code4rena        RSC payload on /contests
  bounty  immunefi         RSC payload on /bug-bounty/
  audit   sherlock         JSON      /api/contests
  watch   arbitrary pages  content-hash diff

Usage:
  python radar.py              # report only what's new since last run
  python radar.py --all        # report everything currently live
  python radar.py --bootstrap  # first run: seed state, show what's live now
  python radar.py --selftest   # assert every parser still returns records
  python radar.py --json       # machine-readable dump instead of markdown
"""

import json
import os
import re
import sys
import gzip
import hashlib
import urllib.request
import urllib.error
import ssl
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
STATE_PATH = os.path.join(DATA, "state.json")
DIGEST_PATH = os.path.join(DATA, "digest.md")
SNAPSHOT_PATH = os.path.join(DATA, "items.json")
LIVE_PATH = os.path.join(DATA, "live.json")      # everything OPEN, for the site bake
CONFIG_PATH = os.path.join(ROOT, "config.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

NOW = datetime.now(timezone.utc)


# ─────────────────────────── http ───────────────────────────

def _fetch(url, accept="text/html,application/json,*/*"):
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": accept,
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip",
            })
            with urllib.request.urlopen(req, timeout=45, context=_SSL) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", "replace")
        except Exception as e:          # noqa: BLE001 - report, retry once
            last = e
            if attempt == 0:
                continue
    raise RuntimeError("%s: %s: %s" % (url, type(last).__name__, last))


def fetch_json(url):
    return json.loads(_fetch(url, accept="application/json"))


# ─────────────────────────── parsers ───────────────────────────

def rsc_decode(html):
    """Concatenate a Next.js App Router flight payload into plain text.

    Server-rendered pages (code4rena, immunefi) ship their data as
    self.__next_f.push([1,"<escaped json-ish>"]) chunks. Decoding those
    yields newline-delimited records we can json.loads() per line.
    """
    out = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")', html):
        try:
            out.append(json.loads(m.group(1)))
        except Exception:                      # noqa: BLE001
            pass
    return "".join(out)


def json_array_at(text, idx):
    """Scan a balanced JSON array starting at text[idx] == '['."""
    if idx < 0 or idx >= len(text) or text[idx] != "[":
        return None
    depth, in_str, esc = 0, False, False
    for i in range(idx, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[idx:i + 1])
                except Exception:              # noqa: BLE001
                    return None
    return None


def money(s):
    """'$$22,000 in USDC' / '$185.00 via ...' -> float"""
    if s is None:
        return None
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", str(s))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def days_until(ts):
    if not ts:
        return None
    if isinstance(ts, (int, float)):
        d = datetime.fromtimestamp(ts, timezone.utc)
    else:
        d = parse_dt(ts)
        if d is None:
            return None
    return (d - NOW).days


def parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def _recent(ts, days):
    """True if ts is within the last `days`."""
    d = parse_dt(ts)
    if d is None:
        return False
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return (NOW - d) <= timedelta(days=days)


def venue_health(items):
    """Most recent start/launch per audit venue — tells you if a venue is alive."""
    last = {}
    for it in items:
        if it.get("kind") not in ("audit", "bounty"):
            continue
        s = it.get("start") or (it.get("meta") or {}).get("launch")
        d = parse_dt(s)
        if d is None:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        if it["source"] not in last or d > last[it["source"]]:
            last[it["source"]] = d
    return last


# ── source: User Interviews (paid studies panel) ──

def src_userinterviews(cfg):
    items = []
    for page in range(1, 26):        # ~440 live listings, 20/page, empty page ends it
        url = ("https://www.userinterviews.com/api/project_listings"
               "?page%%5Bnumber%%5D=%d&sort=-id" % page)
        d = fetch_json(url)
        rows = d.get("data") or []
        if not rows:
            break
        for r in rows:
            a = r.get("attributes", {})
            pay = a.get("participantCompensationAmount")
            dur = a.get("estimatedTime") or ""
            dead = a.get("applicationDeadlineAt")
            item = {
                "id": "ui:%s" % r.get("id"),
                "source": "userinterviews",
                "kind": "panel",
                "title": (a.get("publicTitle") or "").strip(),
                "org": a.get("teamName") or "User Interviews",
                "pay": float(pay) if isinstance(pay, (int, float)) else None,
                "pay_text": a.get("incentive") or "",
                "duration": dur,
                "format": a.get("studyTypeName") or "",
                "url": "https://www.userinterviews.com" + (a.get("applyUrl") or ""),
                "deadline": dead,
                "days_left": days_until(dead),
                "text": " ".join([a.get("publicTitle") or "",
                                  a.get("publicDescription") or ""]).lower(),
                "meta": {},
            }
            if item["title"]:
                items.append(item)
        if not (d.get("meta", {}).get("pagination", {}) or {}).get("hasMore"):
            break
    return items


# ── source: Code4rena (audit contests) ──

def src_code4rena(cfg):
    html = _fetch("https://code4rena.com/contests")
    text = rsc_decode(html)
    recs = re.findall(r'\n[0-9a-f]{1,3}:(\{"auditType".*?\})\n', text)
    items = []
    for raw in recs:
        try:
            r = json.loads(raw)
        except Exception:                       # noqa: BLE001
            continue
        end = parse_dt(r.get("endTime"))
        items.append({
            "start": r.get("startTime"),
            "ended": bool(end and end < NOW),
            "id": "c4:%s" % r.get("contestId"),
            "source": "code4rena",
            "kind": "audit",
            "title": r.get("slug") or r.get("contestId"),
            "org": r.get("league") or (r.get("org") or {}).get("name") or "",
            "pay": money(r.get("formattedAmount")),
            "pay_text": r.get("formattedAmount") or "",
            "duration": "",
            "format": r.get("auditType") or "Audit",
            "url": "https://code4rena.com/contests/%s" % (r.get("slug") or ""),
            "deadline": r.get("endTime"),
            "days_left": days_until(r.get("endTime")),
            "text": " ".join([str(r.get("slug") or ""),
                              str(r.get("details") or "")]).lower(),
            "meta": {"repo": r.get("repo"), "start": r.get("startTime")},
        })
    return items


# ── source: Immunefi (bug bounty programs) ──

def src_immunefi(cfg):
    html = _fetch("https://immunefi.com/bug-bounty/")
    text = rsc_decode(html)
    idx = text.find('"bounties":[')
    arr = json_array_at(text, text.find("[", idx)) if idx > 0 else None
    if not arr:
        return []
    eco_ok = set(cfg["profile"]["audit_ecosystems"])
    floor = cfg["profile"]["min_max_bounty"]
    items = []
    for b in arr:
        tags = b.get("tags") or {}
        progs = tags.get("programType") or []
        if progs and "Smart Contract" not in progs:
            continue
        if b.get("pausedAt"):
            continue
        cap = b.get("maxBounty") or 0
        if cap < floor:
            continue
        ecos = [e for e in (tags.get("ecosystem") or []) if e in eco_ok]
        if tags.get("ecosystem") and not ecos:
            continue
        items.append({
            "id": "imm:%s" % (b.get("contentfulId") or b.get("slug")),
            "source": "immunefi",
            "kind": "bounty",
            "title": b.get("project") or b.get("slug"),
            "org": ",".join(ecos) or "multi",
            "pay": float(cap) if cap else None,
            "pay_text": "max $%s" % format(int(cap), ",") if cap else "",
            "duration": "",
            "format": "Bug bounty" + ("" if not b.get("kyc") else " · KYC"),
            "url": "https://immunefi.com" + (b.get("url") or ""),
            "deadline": None,
            "days_left": None,
            "text": " ".join([str(b.get("project") or ""),
                              " ".join(tags.get("language") or []),
                              " ".join(tags.get("projectType") or [])]).lower(),
            "meta": {"launch": b.get("launchDate"), "updated": b.get("updatedDate"),
                     "langs": tags.get("language") or []},
        })
    return items


# ── source: Sherlock (audit contests) ──

def src_sherlock(cfg):
    items = []
    for page in range(1, 5):
        d = fetch_json("https://audits.sherlock.xyz/api/contests"
                       "?per_page=100&page=%d" % page)
        for r in d.get("items") or []:
            status = (r.get("status") or "").upper()
            ends = r.get("ends_at")
            starts = r.get("starts_at")
            prize = r.get("prize_pool") or r.get("rewards") or 0
            items.append({
                "start": (datetime.fromtimestamp(starts, timezone.utc).isoformat()
                          if isinstance(starts, (int, float)) else None),
                "ended": bool(isinstance(ends, (int, float)) and ends < NOW.timestamp()),
                "id": "sh:%s" % r.get("id"),
                "source": "sherlock",
                "kind": "audit",
                "title": r.get("title") or str(r.get("id")),
                "org": (r.get("type_label") or "").replace("Public ", ""),
                "pay": float(prize) if prize else None,
                "pay_text": "$%s pool" % format(int(prize), ",") if prize else "",
                "duration": "",
                "format": status.title() or "Contest",
                "url": "https://audits.sherlock.xyz/contests/%s" % r.get("id"),
                "deadline": (datetime.fromtimestamp(ends, timezone.utc).isoformat()
                             if isinstance(ends, (int, float)) else ends),
                "days_left": days_until(ends),
                "text": " ".join([str(r.get("title") or ""),
                                  str(r.get("short_description") or "")]).lower(),
                "meta": {"token": r.get("token"), "status": status},
            })
        if not d.get("has_next"):
            break
    return items


# ── source: watch pages (content hash) ──

def _normalize(html):
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = re.sub(r"&nbsp;|&#\d+;", " ", t)
    t = re.sub(r"\d+", "#", t)          # ignore counters/timestamps
    return re.sub(r"\s+", " ", t).strip()


def src_watch(cfg):
    out = []
    for w in cfg.get("watch", []):
        try:
            norm = _normalize(_fetch(w["url"]))
        except Exception as e:                  # noqa: BLE001
            out.append({"id": "watch:%s" % w["name"], "source": "watch",
                        "kind": "watch", "title": w["name"],
                        "url": w["url"], "error": str(e)[:120],
                        "hash": None, "pay": None})
            continue
        out.append({
            "id": "watch:%s" % w["name"],
            "source": "watch",
            "kind": "watch",
            "title": w["name"],
            "url": w["url"],
            "hash": hashlib.sha256(norm.encode()).hexdigest()[:16],
            "snippet": norm[:400],
            "pay": None,
        })
    return out


SOURCES = [
    ("userinterviews", src_userinterviews),
    ("code4rena", src_code4rena),
    ("immunefi", src_immunefi),
    ("sherlock", src_sherlock),
]


# ─────────────────────────── relevance ───────────────────────────

def _kw_re(term):
    """Word-boundary matcher with plural tolerance — 'bsc' must not fire
    inside 'subscribe', but 'dashboard' should match 'dashboards'."""
    t = term.strip().lower()
    return re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?:s|es)?(?![a-z0-9])")


_KW_CACHE = {}


def _kw_hits(terms, text):
    hits = []
    for t in terms:
        rx = _KW_CACHE.get(t)
        if rx is None:
            rx = _KW_CACHE[t] = _kw_re(t)
        if rx.search(text):
            hits.append(t)
    return hits


def classify(item, cfg):
    """-> (tier, score, reasons). tier in {'crypto','dev','other','audit'}"""
    if item["kind"] in ("audit", "bounty"):
        return "audit", 0, []
    text = item.get("text") or ""
    hits_s = _kw_hits(cfg["profile"]["strong"], text)
    hits_m = _kw_hits(cfg["profile"]["medium"], text)
    title = (item.get("title") or "").lower()
    # where a keyword appears matters: the title says what the study IS about
    title_s = _kw_hits(hits_s, title)
    title_m = _kw_hits(hits_m, title)
    score = (2 * len(title_s) + len(hits_s)
             + 1.5 * len(title_m) + 0.5 * len(hits_m))
    if title_s or len(hits_s) >= 2:
        tier = "crypto"
    elif title_m or len(hits_m) >= 2 or (len(hits_s) >= 1 and score >= 2.0):
        tier = "dev"
    else:
        tier = "other"
    return tier, score, sorted(set(title_s + title_m + hits_s))[:6]


# ─────────────────────────── state ───────────────────────────

def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:                       # noqa: BLE001
            pass
    return {"seen": {}, "hashes": {}, "runs": 0, "first_run": None}


def save_state(st):
    seen = {}
    cutoff = NOW - timedelta(days=cfg_digest("state_ttl_days", 180))
    for src, ids in st.get("seen", {}).items():
        keep = {}
        for k, v in ids.items():
            dt = parse_dt(v)
            if dt is None or dt > cutoff:
                keep[k] = v
        seen[src] = dict(sorted(keep.items(), key=lambda kv: kv[1])[-3000:])
    st["seen"] = seen
    st["runs"] = st.get("runs", 0) + 1
    os.makedirs(DATA, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


_CFG = {}


def cfg_digest(key, default):
    return (_CFG.get("digest", {}) or {}).get(key, default)


# ─────────────────────────── report ───────────────────────────

def fmt_pay(item):
    pay = item.get("pay")
    kind = item.get("kind")
    if not pay:
        return ""
    amt = "$%s" % format(int(pay) if float(pay).is_integer() else round(pay, 2), ",")
    if kind == "bounty":
        return "max " + amt
    if kind == "audit":
        return amt + " pool"
    txt = (item.get("pay_text") or "").lower()
    for key, label in (("usdc", "USDC"), ("ethereum", "ETH"), ("crypto", "crypto"),
                       ("paypal", "PayPal"), ("bank", "bank"), ("gift", "gift card"),
                       ("venmo", "Venmo"), ("amazon", "Amazon")):
        if key in txt:
            return "%s · %s" % (amt, label)
    return amt


def short_dur(item):
    d = (item.get("duration") or "").strip()
    m = re.match(r"^(\d+)\s*min", d)
    if not m:
        return d
    mins = int(m.group(1))
    if mins >= 90:
        return "%dh%02d" % (mins // 60, mins % 60)
    return "%d min" % mins


def line_panel(it):
    bits = []
    pay = fmt_pay(it)
    if pay:
        bits.append("**%s**" % pay)
    if short_dur(it):
        bits.append(short_dur(it))
    if it.get("format"):
        bits.append(it["format"])
    head = " · ".join(bits)
    dl = ""
    if it.get("days_left") is not None:
        dl = ("closes today" if it["days_left"] <= 0
              else "closes in %dd" % it["days_left"])
    tail = " — %s" % it.get("org") if it.get("org") else ""
    return "- %s — [%s](%s)%s%s" % (head or "listing", it["title"], it["url"],
                                    tail, (" · " + dl) if dl else "")


def line_audit(it):
    bits = []
    if fmt_pay(it):
        bits.append(fmt_pay(it))
    if it.get("format"):
        bits.append(it["format"])
    if it.get("days_left") is not None:
        bits.append("ends in %dd" % it["days_left"] if it["days_left"] >= 0
                    else "ended")
    org = " — %s" % it["org"] if it.get("org") else ""
    return "- %s — [%s](%s)%s" % (" · ".join(bits) or "new", it["title"],
                                  it["url"], org)


def build_digest(scored, watch_new, seeded, venues=None):
    cfg = _CFG
    cap = cfg_digest("max_items_per_section", 12)
    min_dev = cfg_digest("min_pay_dev", 100)
    min_crypto = cfg_digest("min_pay_crypto", 0)

    panels = [x for x in scored if x["item"]["kind"] == "panel"]
    crypto = [x for x in panels if x["tier"] == "crypto"
              and (x["item"]["pay"] or 0) >= min_crypto]
    dev = [x for x in panels if x["tier"] == "dev"
           and (x["item"].get("pay") or 0) >= min_dev]
    contests = [x for x in scored if x["item"]["kind"] == "audit"]
    bounties = [x for x in scored if x["item"]["kind"] == "bounty"]

    crypto.sort(key=lambda x: (-(x["item"].get("pay") or 0), x["score"]))
    dev.sort(key=lambda x: (-(x["item"].get("pay") or 0), x["score"]))
    contests.sort(key=lambda x: (x["item"].get("deadline") or "~",
                                 -(x["item"].get("pay") or 0)))
    bounties.sort(key=lambda x: -(x["item"].get("pay") or 0))

    out = []
    stamp = datetime.now().strftime("%a %d %b %Y %H:%M")
    total = len(crypto) + len(dev) + len(contests) + len(bounties) + len(watch_new)
    out.append("**Paid research radar** — %s · %d new item%s"
               % (stamp, total, "" if total == 1 else "s"))
    if seeded:
        out.append("_first run: state seeded — showing what is live right now_")

    if crypto:
        out.append("\n**Crypto / wallet studies (%d)**" % len(crypto))
        out += [line_panel(x["item"]) for x in crypto[:cap]]

    if dev:
        out.append("\n**Well-paid dev / fintech studies (%d)**" % len(dev))
        out += [line_panel(x["item"]) for x in dev[:cap]]

    if contests:
        out.append("\n**Audit contests (%d)**" % len(contests))
        out += [line_audit(x["item"]) for x in contests[:cap]]

    if bounties:
        out.append("\n**New bounty programs (%d)**" % len(bounties))
        out += [line_audit(x["item"]) for x in bounties[:cap]]

    if watch_new:
        out.append("\n**Watchlist changed**")
        for w in watch_new:
            out.append("- [%s](%s) — page content changed" % (w["title"], w["url"]))

    if not total:
        out.append("\nNothing new.")

    if venues:
        bits = ["%s last %s" % (k, v.strftime("%d %b"))
                for k, v in sorted(venues.items()) if v]
        if bits:
            out.append("_venue heartbeat: " + " · ".join(bits) + "_")

    out.append("\n_panels: User Interviews · contests: Code4rena, Sherlock · "
               "bounties: Immunefi_")
    return "\n".join(out), total


# ─────────────────────────── run ───────────────────────────

def collect(cfg):
    items, errors = [], []
    for name, fn in SOURCES:
        try:
            got = fn(cfg)
            items += got
            print("  [ok]   %-15s %3d records" % (name, len(got)), file=sys.stderr)
        except Exception as e:                  # noqa: BLE001
            errors.append("%s: %s" % (name, e))
            print("  [FAIL] %-15s %s" % (name, str(e)[:90]), file=sys.stderr)
    return items, errors


# ─────────────────────────── live snapshot (site bake) ───────────────────────────

def _slim(it, x, seen_at=None):
    """Compact, display-only copy of one item for the static site."""
    meta = it.get("meta") or {}
    return {
        "id": it["id"],
        "source": it["source"],
        "kind": it["kind"],
        "title": it.get("title") or "",
        "org": it.get("org") or "",
        "pay": it.get("pay"),
        "pay_text": fmt_pay(it) or it.get("pay_text") or "",
        "duration": short_dur(it) or "",
        "format": it.get("format") or "",
        "url": it.get("url") or "",
        "deadline": it.get("deadline"),
        "days_left": it.get("days_left"),
        "launch": meta.get("launch"),
        "updated": meta.get("updated"),
        "langs": meta.get("langs") or [],
        "tier": x["tier"] if x else "audit",
        "score": round(x["score"], 2) if x else 0,
        "why": x["why"] if x else [],
        "text": (it.get("text") or "").strip()[:420],
        "seen_at": seen_at,
    }


def build_live(scored, errors, watch_all, watch_new, venues, seen, seeded):
    """Everything currently OPEN and relevant — the static site's payload.

    Deliberately NOT the 'new since last run' set: the page is a live board,
    the digest is a changelog.
    """
    min_dev = cfg_digest("min_pay_dev", 100)
    min_crypto = cfg_digest("min_pay_crypto", 0)
    panels, contests, bounties = [], [], []
    changed_ids = {w["id"] for w in watch_new}
    for x in scored:
        it = x["item"]
        seen_at = (seen.get(it["source"]) or {}).get(it["id"])
        if it["kind"] == "panel":
            dl = it.get("days_left")
            if dl is not None and dl < 0:
                continue
            floor = min_crypto if x["tier"] == "crypto" else min_dev
            if x["tier"] not in ("crypto", "dev"):
                continue
            if (it.get("pay") or 0) < floor:
                continue
            panels.append(_slim(it, x, seen_at))
        elif it["kind"] == "audit":
            if it.get("ended"):
                continue
            if it.get("days_left") is not None and it["days_left"] < 0:
                continue
            contests.append(_slim(it, x, seen_at))
        elif it["kind"] == "bounty":
            bounties.append(_slim(it, x, seen_at))
    panels.sort(key=lambda r: (-(r.get("pay") or 0), -(r.get("score") or 0)))
    contests.sort(key=lambda r: (r.get("deadline") or "~", -(r.get("pay") or 0)))
    bounties.sort(key=lambda r: -(r.get("pay") or 0))
    return {
        "generated": iso(NOW),
        "seeded": bool(seeded),
        "errors": list(errors),
        "sources": {
            "userinterviews": {"label": "User Interviews", "kind": "panel",
                               "url": "https://www.userinterviews.com/"},
            "code4rena": {"label": "Code4rena", "kind": "audit",
                          "url": "https://code4rena.com/contests"},
            "sherlock": {"label": "Sherlock", "kind": "audit",
                         "url": "https://audits.sherlock.xyz/contests"},
            "immunefi": {"label": "Immunefi", "kind": "bounty",
                         "url": "https://immunefi.com/bug-bounty/"},
        },
        "venues": {k: v.isoformat() for k, v in (venues or {}).items()},
        "watch": [{"name": w.get("title") or w.get("id"), "url": w.get("url"),
                   "changed": w.get("id") in changed_ids}
                  for w in (watch_all or []) if not w.get("error")],
        "panels": panels,
        "contests": contests,
        "bounties": bounties,
    }


def write_live(payload):
    os.makedirs(DATA, exist_ok=True)
    tmp = LIVE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1)
    os.replace(tmp, LIVE_PATH)


def main(argv):
    global _CFG
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        _CFG = json.load(f)

    mode_all = "--all" in argv
    bootstrap = "--bootstrap" in argv
    as_json = "--json" in argv
    selftest = "--selftest" in argv
    quiet = "--quiet" in argv or selftest

    st = load_state()
    first = st.get("first_run") is None
    if first:
        st["first_run"] = iso(NOW)

    print("collecting…", file=sys.stderr)
    items, errors = collect(_CFG)

    # watch pages: hash compare
    watch_all, watch_new = [], []
    try:
        for w in src_watch(_CFG):
            if w.get("error"):
                print("  [FAIL] watch %-24s %s" % (w["title"], w["error"]),
                      file=sys.stderr)
                continue
            watch_all.append(w)
            prev = st["hashes"].get(w["id"])
            if prev and prev != w["hash"]:
                watch_new.append(w)
            elif not prev and not first:
                watch_new.append(w)
            st["hashes"][w["id"]] = w["hash"]
    except Exception as e:                      # noqa: BLE001
        errors.append("watch: %s" % e)

    if selftest:
        return selftest_report(items, errors)

    # freshness / relevance
    scored = []
    for it in items:
        tier, score, reasons = classify(it, _CFG)
        it["tier"], it["score"] = tier, score
        scored.append({"item": it, "tier": tier, "score": score, "why": reasons})

    # new-ness (+ recency gate: a venue that has been quiet since May must not
    # dump its whole archive when you run this for the first time)
    fresh = []
    for x in scored:
        it = x["item"]
        src_seen = st["seen"].setdefault(it["source"], {})
        is_new = it["id"] not in src_seen
        if not (mode_all or is_new):
            continue
        if not mode_all:
            if it["kind"] == "audit" and it.get("ended") \
                    and not _recent(it.get("start"), 45):
                src_seen[it["id"]] = iso(NOW)
                continue
            if it["kind"] == "bounty" and not _recent(
                    (it.get("meta") or {}).get("launch"), 60):
                src_seen[it["id"]] = iso(NOW)
                continue
        fresh.append(x)
        src_seen[it["id"]] = src_seen.get(it["id"], iso(NOW))

    # the static site's board snapshot: every OPEN relevant item, not just new.
    # Written before the cron silence check so a quiet day still refreshes it.
    if not as_json:
        try:
            write_live(build_live(scored, errors, watch_all, watch_new,
                                  venue_health(items), st.get("seen") or {},
                                  first or bootstrap))
        except Exception as e:                  # noqa: BLE001
            print("  [FAIL] live snapshot: %s" % e, file=sys.stderr)

    if not quiet:
        for e in errors:
            print("  source error: %s" % e, file=sys.stderr)

    digest, shown = build_digest(fresh, watch_new, seeded=(first or bootstrap),
                                 venues=venue_health(items))

    # cron contract: stdout IS the delivered message, so a run with nothing to
    # say must print nothing at all. Key off what RENDERS, not off what was
    # collected — a fresh row that no section shows is still silence.
    if "--cron" in argv and shown == 0:
        save_state(st)
        return 0

    os.makedirs(DATA, exist_ok=True)
    if as_json:
        payload = {"generated": iso(NOW), "errors": errors,
                   "counts": {"total_scanned": len(items), "new": len(fresh)},
                   "items": [x["item"] for x in fresh]}
        print(json.dumps(payload, indent=1)[:400000])
    else:
        print(digest)
        with open(DIGEST_PATH, "w", encoding="utf-8") as f:
            f.write(digest + "\n")
        with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
            json.dump({"generated": iso(NOW), "errors": errors,
                       "items": [x["item"] for x in fresh]}, f, indent=1)

    save_state(st)
    if errors and len(errors) == len(SOURCES):
        return 2                                # everything broke -> alert
    return 0


def selftest_report(items, errors):
    """Gate: every parser must return records with the fields we rely on."""
    print("\nSELFTEST", file=sys.stderr)
    by = {}
    for it in items:
        by.setdefault(it["source"], []).append(it)
    checks = [
        ("userinterviews", 50, ("title", "url", "pay")),
        ("code4rena", 20, ("title", "url", "pay")),
        ("immunefi", 20, ("title", "url", "pay")),
        ("sherlock", 50, ("title", "url")),
    ]
    bad = 0
    for src, min_n, fields in checks:
        rows = by.get(src, [])
        missing = [f for f in fields if rows and any(not r.get(f) for r in rows[:5])]
        ok = len(rows) >= min_n and not missing
        bad += 0 if ok else 1
        print("  %-5s %-15s %3d rows  fields%s"
              % ("PASS" if ok else "FAIL", src, len(rows),
                 " ok" if not missing else " MISSING:" + ",".join(missing)),
              file=sys.stderr)
    print("  %-5s errors: %s" % ("PASS" if not errors else "FAIL",
                                 "; ".join(errors) if errors else "none"),
          file=sys.stderr)
    print("selftest: %s" % ("PASS" if bad == 0 and not errors else "FAIL"))
    return 0 if bad == 0 and not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
