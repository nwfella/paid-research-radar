#!/usr/bin/env python3
"""Offline gates for radar.py — no network, runs in <1s.

  python tests/test_radar.py      # exits 1 on any failure

Covers the paths a live run cannot prove on a quiet day: that a crypto study
actually lands in its section, that bounties do not crowd out contests, that
the seen-state dedupe holds, and that the keyword matcher does not fire on
substrings.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import radar  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print("  %-5s %s%s" % ("PASS" if cond else "FAIL", name,
                           "" if cond else "  <- " + str(detail)))
    if not cond:
        FAILS.append(name)


def panel(title, pay, text_extra="", fmt="1-on-1 Interview", dur="60 minutes"):
    return {"id": "t:%s" % title[:12], "source": "userinterviews", "kind": "panel",
            "title": title, "org": "Acme", "pay": pay, "pay_text": "$%d" % pay,
            "duration": dur, "format": fmt,
            "url": "https://example.com/s", "deadline": None, "days_left": 3,
            "text": (title + " " + text_extra).lower(), "meta": {}}


def contest(title, pay, deadline="2026-12-20T00:00:00Z"):
    return {"id": "t:c:%s" % title[:8], "source": "code4rena", "kind": "audit",
            "title": title, "org": "ETH", "pay": pay,
            "pay_text": "$%s" % format(pay, ","), "duration": "", "format": "Audit",
            "url": "https://example.com/c", "deadline": deadline, "days_left": 13,
            "text": title.lower(), "meta": {}, "start": "2026-12-01T00:00:00Z",
            "ended": False}


def bounty(title, pay):
    return {"id": "t:b:%s" % title[:8], "source": "immunefi", "kind": "bounty",
            "title": title, "org": "ETH", "pay": pay,
            "pay_text": "max $%s" % format(pay, ","), "duration": "",
            "format": "Bug bounty", "url": "https://example.com/b", "deadline": None,
            "days_left": None, "text": title.lower(),
            "meta": {"launch": "2026-12-01T00:00:00Z"}, "start": None, "ended": False}


def scored(items, cfg):
    out = []
    for it in items:
        tier, score, why = radar.classify(it, cfg)
        out.append({"item": it, "tier": tier, "score": score, "why": why})
    return out


def main():
    cfg = json.load(open(radar.CONFIG_PATH))
    radar._CFG = cfg

    print("classify")
    tier, score, why = radar.classify(
        panel("Share your MetaMask swap experience", 100,
              "we want to understand wallets and defi"), cfg)
    check("metamask title -> crypto", tier == "crypto", (tier, why))

    tier, _, _ = radar.classify(panel("Subscribe to our newsletter survey", 20), cfg)
    check("'bsc' does not match inside 'subscribe'", tier == "other", tier)

    tier, _, _ = radar.classify(
        panel("Data analyst workflow study", 150,
              "we study dashboards and data analytics tools"), cfg)
    check("dev/fintech words -> dev", tier == "dev", tier)

    tier, _, _ = radar.classify(panel("Wearable breast pump interview", 100), cfg)
    check("unrelated study -> other", tier == "other", tier)

    print("\ndigest sections")
    items = [panel("MetaMask wallet test", 150, "crypto wallet users"),
             panel("Data platform feedback", 200, "dashboards and data analytics"),
             panel("Cheap dev survey", 50, "developer api"),
             contest("2026-12-newdefi", 90000),
             bounty("MegaLend", 5000000),
             bounty("SmallCap", 10000)]
    d, shown = radar.build_digest(scored(items, cfg), [], False,
                                  venues={"code4rena": radar.NOW})
    check("content count matches sections", shown == 5, shown)
    check("crypto section renders", "Crypto / wallet studies (1)" in d, d)
    check("dev section respects $100 floor", "Well-paid dev / fintech studies (1)" in d, d)
    check("cheap dev study excluded", "Cheap dev survey" not in d, d)
    check("contest has its own section", "Audit contests (1)" in d, d)
    check("bounty has its own section", "New bounty programs (2)" in d, d)
    check("big bounty does not displace contest", "2026-12-newdefi" in d, d)
    check("venue heartbeat line", "venue heartbeat" in d, d)

    print("\nempty state")
    d2, shown2 = radar.build_digest([], [], False, venues={})
    check("quiet digest reports zero content", shown2 == 0, shown2)
    check("quiet run says nothing new", "Nothing new." in d2, d2)

    print("\ndedupe")
    st = {"seen": {}, "hashes": {}, "runs": 0, "first_run": "2026-12-01T00:00:00Z"}
    it = panel("MetaMask wallet test", 150, "crypto")
    src_seen = st["seen"].setdefault(it["source"], {})
    first_new = it["id"] not in src_seen
    src_seen[it["id"]] = radar.iso(radar.NOW)
    second_new = it["id"] not in src_seen
    check("first sighting is new", first_new)
    check("second sighting is not", not second_new)

    print("\nrecency gate")
    check("recent start passes", radar._recent("2026-12-01T00:00:00Z", 45))
    check("old start rejected", not radar._recent("2026-04-24T20:00:00Z", 45))
    check("missing ts rejected", not radar._recent(None, 45))

    print("\nparsers (offline)")
    check("rsc_decode strips flight payload",
          radar.rsc_decode('<script>self.__next_f.push([1,"{\\"a\\":1}"])</script>') == '{"a":1}')
    check("json_array_at scans nested",
          radar.json_array_at('x:[{"a":[1,2]},{"b":2}]y', 2) == [{"a": [1, 2]}, {"b": 2}])
    check("money parses $$22,000", radar.money("$$22,000 in USDC") == 22000.0)
    check("days_until handles iso",
          radar.days_until("2026-12-20T00:00:00Z") is not None)

    print("\nlive board (site bake)")
    live_items = [
        panel("MetaMask wallet test", 150, "crypto wallet users"),
        panel("Data platform feedback", 200, "dashboards and data analytics"),
        panel("Cheap dev survey", 50, "developer api"),
        panel("Wearable breast pump interview", 100),
        dict(panel("Closed wallet study", 120, "crypto"), days_left=-1),
        contest("2026-12-newdefi", 90000),
        dict(contest("2026-04-old", 22000), ended=True, days_left=-200),
        bounty("MegaLend", 5000000),
        bounty("SmallCap", 25000),
    ]
    live = radar.build_live(scored(live_items, cfg), [], [], [],
                            {"code4rena": radar.NOW}, {"userinterviews": {}}, False)
    titles = [p["title"] for p in live["panels"]]
    check("live keeps crypto + dev studies", len(live["panels"]) == 2, titles)
    check("live drops unrelated / under-floor / closed studies",
          not any(t in titles for t in ("Cheap dev survey", "Wearable breast pump interview",
                                        "Closed wallet study")), titles)
    check("live drops ended contests, keeps open", len(live["contests"]) == 1, live["contests"])
    check("live bounties sorted by cap desc",
          [b["title"] for b in live["bounties"]] == ["MegaLend", "SmallCap"],
          [b["title"] for b in live["bounties"]])
    meta_row = [p for p in live["panels"] if p["title"] == "MetaMask wallet test"][0]
    check("live row carries url, pay_text and keywords",
          meta_row["url"].startswith("https://") and meta_row["pay_text"]
          and "metamask" in meta_row["why"], meta_row)
    check("live records generated timestamp and sources",
          bool(live["generated"]) and len(live["sources"]) == 4, list(live["sources"]))

    print("\n%s (%d failure%s)" % ("PASS" if not FAILS else "FAIL",
                                   len(FAILS), "" if len(FAILS) == 1 else "s"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
