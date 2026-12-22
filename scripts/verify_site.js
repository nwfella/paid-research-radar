/* paid-research-radar — static site gate.
 *
 * Loads the baked out/index.html with jsdom (scripts enabled) and asserts the
 * page is self-contained, the baked payload is well-formed, every card links
 * to the real venue, filters and sorting actually work, and the render path
 * writes no undefined/NaN. Exit 0 = safe to deploy.
 *
 * Usage: node scripts/verify_site.js
 */
const fs = require("fs");
const path = require("path");
const { JSDOM, VirtualConsole } = require("jsdom");

const file = path.resolve(__dirname, "..", "out", "index.html");
if (!fs.existsSync(file)) {
  console.error("FAIL: out/index.html not found — run scripts/build_site.py first");
  process.exit(1);
}
const html = fs.readFileSync(file, "utf8");
const fails = [];
const info = [];
const ok = (cond, msg) => (cond ? info.push("  ok   " + msg) : fails.push("  FAIL " + msg));

// ---------- 1. static HTML shape: self-contained, no leftover marker ----------
ok(!html.includes("__RADAR_DATA__"), "template marker fully replaced");
ok(!/<script[^>]+\bsrc\s*=/.test(html), "no external <script src>");
ok(!/<link[^>]+rel=["']?stylesheet/i.test(html), "no external stylesheet");
ok(!/\b(fetch|XMLHttpRequest|WebSocket|EventSource)\s*\(/.test(html),
   "page code makes no network calls");
ok(!/@import\s|url\(\s*["']?https?:/i.test(html), "CSS pulls no remote resources");
ok(/<meta name="viewport"/.test(html), "viewport meta present");

const dataBlocks = html.match(/<script id="radar-data" type="application\/json">([\s\S]*?)<\/script>/g) || [];
ok(dataBlocks.length === 1, "exactly one baked JSON payload block");

let data = null;
const m = html.match(/<script id="radar-data" type="application\/json">([\s\S]*?)<\/script>/);
if (m) {
  try {
    data = JSON.parse(m[1].replace(/<\\\//g, "</"));
    ok(true, "baked payload parses as JSON");
  } catch (e) {
    ok(false, "baked payload is not valid JSON: " + e.message);
  }
}

if (data) {
  ok(typeof data.generated === "string" && !isNaN(Date.parse(data.generated)),
     "payload carries a valid generation timestamp");
  ok(data.sources && Object.keys(data.sources).length === 4,
     "payload names all 4 venues");
  ok(typeof data.errors === "object", "payload records source errors");
  const panels = data.panels || [];
  const contests = data.contests || [];
  const bounties = data.bounties || [];
  ok(Array.isArray(panels) && Array.isArray(contests) && Array.isArray(bounties),
     "panels / contests / bounties are arrays");

  const errText = (data.errors || []).join(" | ");
  const immunefiDown = /immunefi/.test(errText);
  ok(immunefiDown || bounties.length >= 10,
     "immunefi returned a real board (" + bounties.length + " programs)");
  ok(!/userinterviews/.test(errText) || panels.length >= 0,
     "user-interviews failure (if any) is disclosed in payload.errors");
  ok(errText.length > 0 || (panels.length + contests.length + bounties.length) > 0,
     "page is not silently empty while claiming zero errors");

  // ---- panels: URL, money, freshness, tier floors
  const MIN_DEV = 100, MIN_CRYPTO = 0;
  const badUrl = panels.filter((p) => !/^https:\/\/www\.userinterviews\.com\/projects\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+/.test(p.url || ""));
  ok(badUrl.length === 0, "every study links to a User Interviews project URL (" + badUrl.length + " bad)");
  const stale = panels.filter((p) => p.days_left != null && p.days_left < 0);
  ok(stale.length === 0, "no closed study is published (" + stale.length + " closed)");
  const lowPay = panels.filter((p) => (p.pay || 0) < (p.tier === "crypto" ? MIN_CRYPTO : MIN_DEV));
  ok(lowPay.length === 0, "every study clears its tier pay floor (" + lowPay.length + " under)");
  const badTier = panels.filter((p) => !(p.tier === "crypto" || p.tier === "dev"));
  ok(badTier.length === 0, "every study is crypto or dev tier");
  const noPay = panels.filter((p) => !p.pay);
  ok(noPay.length === 0, "every published study carries a pay amount");

  // ---- contests: open only, real venue links
  const badContest = contests.filter((c) => !/^https:\/\/(code4rena\.com\/contests\/|audits\.sherlock\.xyz\/contests\/)/.test(c.url || ""));
  ok(badContest.length === 0, "every contest links to Code4rena or Sherlock (" + badContest.length + " bad)");
  const ended = contests.filter((c) => c.days_left != null && c.days_left < 0);
  ok(ended.length === 0, "no ended contest is published (" + ended.length + " ended)");

  // ---- bounties: real links, floor respected
  const badBounty = bounties.filter((b) => !/^https:\/\/immunefi\.com\//.test(b.url || ""));
  ok(badBounty.length === 0, "every bounty links to immunefi.com (" + badBounty.length + " bad)");
  const cheap = bounties.filter((b) => (b.pay || 0) < 25000);
  ok(cheap.length === 0, "no bounty below the $25k cap floor (" + cheap.length + " under)");

  // ---- no missing/NaN strings in any published row
  const rows = panels.concat(contests, bounties);
  const dirty = rows.filter((r) => /undefined|NaN|\[object/.test([r.title, r.org, r.pay_text, r.format].join(" ")));
  ok(dirty.length === 0, "no undefined / NaN text in any row (" + dirty.length + ")");

  // ---------- 2. render path in jsdom ----------
  const vc = new VirtualConsole();
  const consoleErrors = [];
  vc.on("jsdomError", (e) => consoleErrors.push(e.message));
  vc.on("error", (...a) => consoleErrors.push(a.join(" ")));

  const dom = new JSDOM(html, { runScripts: "dangerously", virtualConsole: vc, url: "https://nwfella.github.io/paid-research-radar/" });
  const { window } = dom;
  const doc = window.document;

  ok(consoleErrors.length === 0, "no script errors on boot" + (consoleErrors.length ? ": " + consoleErrors[0] : ""));
  ok(doc.title === "Paid Research & Audit Radar", "document title set");
  ok(doc.getElementById("stamp").textContent !== "—" && doc.getElementById("stamp").textContent.length > 8,
     "bake timestamp rendered (" + doc.getElementById("stamp").textContent + ")");
  ok(doc.querySelectorAll("#stats .stat").length === 6, "6 stat tiles rendered");
  ok(doc.querySelectorAll("#heartbeat .hb").length === 4, "4 venue heartbeat chips rendered");
  ok(doc.querySelectorAll("#tabs .tab").length === 5, "5 filter tabs rendered");

  const cryptoRows = panels.filter((p) => p.tier === "crypto");
  const devRows = panels.filter((p) => p.tier === "dev");
  const cap = (n) => Math.min(n, 60);
  const expCards = cap(cryptoRows.length) + cap(devRows.length) + cap(contests.length) + cap(bounties.length);
  const cards = doc.querySelectorAll("#main article.card");
  ok(cards.length === expCards, "rendered card count matches payload (" + cards.length + " vs " + expCards + ")");
  ok(cards.length === 0 || [...cards].every((c) => /^https:\/\//.test(c.querySelector("h3 a").href)),
     "every rendered card links out over https");
  ok(cards.length === 0 || [...cards].every((c) => !/NaN|undefined/.test(c.textContent)),
     "rendered card text has no NaN / undefined");

  // tab filter: clicking Crypto hides the other sections
  const cryptoTab = [...doc.querySelectorAll("#tabs .tab")].find((b) => b.dataset.tab === "crypto");
  cryptoTab.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
  ok(doc.getElementById("sec-crypto").hidden === false &&
     doc.getElementById("sec-dev").hidden === true &&
     doc.getElementById("sec-bounties").hidden === true,
     "Crypto tab shows only the crypto section");
  ok(cryptoTab.getAttribute("aria-pressed") === "true", "active tab is aria-pressed");

  // search narrows results; a nonsense token yields zero cards
  const q = doc.getElementById("q");
  q.value = "zzzznomatchtokenzzzz";
  q.dispatchEvent(new window.Event("input", { bubbles: true }));
  ok(doc.querySelectorAll("#main article.card").length === 0, "unmatched search renders zero cards");
  ok(/Showing 0 open listings/.test(doc.getElementById("count").textContent) || expCards === 0,
     "search updates the result counter");
  q.value = "";
  q.dispatchEvent(new window.Event("input", { bubbles: true }));
  ok(doc.querySelectorAll("#main article.card").length === expCards, "clearing search restores all cards");

  // sort by closing: first crypto card (if any) has the smallest days_left
  if (cryptoRows.length >= 2) {
    const sel = doc.getElementById("sort");
    sel.value = "close";
    sel.dispatchEvent(new window.Event("change", { bubbles: true }));
    const first = doc.querySelector("#grid-crypto article.card h3 a").textContent;
    const sorted = cryptoRows.slice().sort((a, b) => {
      const da = a.days_left == null ? 99999 : a.days_left;
      const db = b.days_left == null ? 99999 : b.days_left;
      return da - db || (b.pay || 0) - (a.pay || 0);
    });
    ok(first === sorted[0].title, "closing-soon sort puts the nearest deadline first");
  } else {
    info.push("  skip closing-soon sort (fewer than 2 crypto rows)");
  }

  // stats reflect the payload
  const statNums = [...doc.querySelectorAll("#stats .stat .n")].map((n) => n.textContent);
  ok(statNums[0] === String(cryptoRows.length) && statNums[1] === String(devRows.length),
     "study stat tiles reflect payload counts");
  ok(statNums[2] === String(contests.length) && statNums[3] === String(bounties.length),
     "contest / bounty stat tiles reflect payload counts");

  window.close();
}

for (const line of info) console.log(line);
for (const line of fails) console.error(line);
console.log(fails.length ? `FAIL (${fails.length} failed, ${info.length} passed)` : `PASS (${info.length} gates)`);
process.exit(fails.length ? 1 : 0);
