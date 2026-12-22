# paid-research-radar

Watches for **new paid user-research studies** and **new web3 audit contests /
bug bounty programs**, and prints one line per new item. Runs daily from cron;
silent when there is nothing new.

```bash
python radar.py              # only what's new since the last run
python radar.py --all        # everything currently live (ignores seen-state)
python radar.py --cron       # silent when nothing is new (cron mode)
python radar.py --selftest   # live parser gate, per source
python radar.py --json       # machine-readable
python tests/test_radar.py   # offline gates (no network, <1s)
```

Stdlib only. No API keys. No dependencies.

## Sources

| Source | Endpoint | Method |
|---|---|---|
| User Interviews (paid studies) | `www.userinterviews.com/api/project_listings?page[number]=N&sort=-id` | JSON:API, ~440 live listings over ~22 pages |
| Code4rena (audit contests) | `code4rena.com/contests` | Next.js flight payload, newline-delimited records |
| Immunefi (bug bounties) | `immunefi.com/bug-bounty/` | same flight payload, `"bounties":[...]` |
| Sherlock (audit contests) | `audits.sherlock.xyz/api/contests?per_page=100&page=N` | plain JSON |
| Watchlist | Kraken research page, MetaMask news, Phantom | content-hash diff |

### Known gaps (deliberate, not bugs)

- **Cantina** — the competitions page renders an empty shell; the list is
  client-fetched and no public endpoint was found. Link out manually.
- **Focus Group Placement** — Cloudflare 403 on every header set tried.
- **Coinbase help centre** (`help.coinbase.com`) — same 403; dropped from the
  watchlist for that reason.
- **Respondent / UserTesting** — require an authenticated participant account.

## Venue health

The digest carries a heartbeat line:

```
_venue heartbeat: code4rena last 24 Apr · immunefi last 03 Dec · sherlock last 20 Jul_
```

That line exists because silence is ambiguous. Record counts alone cannot tell
you whether a venue is quiet or dead, and the two need opposite responses:

- **Code4rena** — all 50 records carry `status: Completed`, newest started
  24 Apr 2026. Dormant. Do not loosen the date filter to "find" contests.
- **Sherlock** — newest contest ended 20 Jul 2026. Effectively dormant.
- **Immunefi** — the only live feed: programs launching weekly, including
  $2M-cap programs.

A source whose parser returns 0 rows means the decode broke; a source whose
parser returns 50 rows that all fail the date filter means the venue is asleep.
The `[ok] <source> N records` line on stderr is printed **before** filtering so
the two are never confused.

## Relevance

`config.json` drives everything — no thresholds in code.

- **strong** terms → crypto tier (title hit, or 2+ body hits)
- **medium** terms → dev/fintech tier (title hit, 2+ body hits, or a strong body
  hit scoring ≥ 2.0)
- Matching is word-boundary with plural tolerance:
  `(?<![a-z0-9])term(?:s|es)?(?![a-z0-9])`. Without this, `bsc` scores inside
  "subscribe" and `eth` inside "whether".
- Body-only single hits are deliberately rejected — that is what kept a mock-jury
  ad out of the developer section.

Tune `min_pay_dev`, `min_pay_crypto`, `min_max_bounty`, `audit_ecosystems`,
`max_items_per_section` in `config.json`.

## State

`data/state.json` holds `id -> first_seen` per source (source-native ids, never
URLs or titles) plus watch-page hashes. Ids older than `state_ttl_days` (180) are
pruned. `data/digest.md` and `data/items.json` are the last rendered output.

Deleting `data/state.json` re-bootstraps: the next run re-seeds and prints
`_first run: state seeded_`. It will **not** dump the archive — every date-scoped
source is recency-gated to 45 days (contests) / 60 days (bounties).

## Cron

- Launcher: `~/.hermes/scripts/paid_research_radar.py` (adds `--cron`, runs the
  repo's `radar.py` via `runpy`, then re-bakes + gates + deploys the site; site
  logs go to `data/publish.log` so stdout stays the digest)
- Job: `paid-research-radar`, daily 07:30 local, `no_agent=true`, `workdir=repo`
- stdout is the delivered message; nothing new ⇒ nothing printed
- Exit 2 only when *every* source failed (raises the alert); partial failures
  degrade to a `[FAIL]` line on stderr

## Live page

**https://nwfella.github.io/paid-research-radar/** — a static board of everything
currently OPEN (not just new): crypto/dev studies sorted by pay, open contests,
bounty programs, venue health, search/tabs/sort. Single self-contained HTML file,
zero network calls at load time.

```
radar.py            writes data/live.json — every open, relevant item (before the cron silence check)
scripts/template.html   page shell with a __RADAR_DATA__ slot
scripts/build_site.py   --collect (optional) | bake out/index.html | gate | --deploy
scripts/verify_site.js  42 jsdom gates (payload shape, URLs, floors, render, tabs, search, sort)
```

```bash
python scripts/build_site.py --collect   # refresh live.json from the venues (read-only on state)
python scripts/build_site.py --deploy    # bake → gate → push gh-pages when bytes changed
```

The gate runs before every deploy: a page that fails any check is never pushed.
The deployed artifact embeds its bake timestamp, so the byte-compare always differs
and each daily run makes one commit on `gh-pages` — that is expected, not a data signal.

## Layout

```
radar.py                 collector + digest (single file, stdlib)
config.json              profile keywords, pay floors, watchlist
scripts/                 template.html, build_site.py, verify_site.js
tests/test_radar.py      25 offline gates
data/state.json          seen-ids + watch hashes (gitignored)
data/digest.md           last digest
data/items.json          last digest, machine-readable
data/live.json           open-items board snapshot (site input)
out/index.html           baked site artifact (gitignored)
```
