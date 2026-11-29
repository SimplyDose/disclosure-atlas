"""Going-concern screen: small public companies, in chosen industry codes, whose
latest reports contain the phrase "substantial doubt".

An add-on to Disclosure Atlas. It uses the same source (SEC EDGAR) and looks
for the same going-concern language the paper studies, but it is a separate
tool: it makes live requests to SEC.gov and is not part of the archived paper,
the app or the evaluation.

What it does, in order:
1. Asks SEC EDGAR full-text search for every 10-K and 10-Q (and amendments)
   filed from START to END whose text contains the exact phrase
   "substantial doubt". Searches one calendar month at a time because EDGAR
   returns at most 10,000 hits per query.
   Endpoint: efts.sec.gov/LATEST/search-index, the one SEC's own search page
   calls. The older /LatestSearch/rest/ path returns HTTP 403.
2. Reduces the hits to unique filers (first CIK on each filing) and keeps the
   most recent matching filing for each.
3. Keeps filers whose SIC code is in SICS. The SIC list on the search hit is
   used as a cheap first pass; the SIC, name, ticker and state written to the
   CSV come from data.sec.gov/submissions for every filer that passes.
4. Pulls the latest full-year revenue from XBRL company facts (tags in
   REV_TAGS, 10-K facts covering 330 to 380 days, fiscal year ending on or
   after MIN_FY_END) and keeps REV_MIN to REV_MAX.
5. Writes going_concern_results.csv and going_concern_funnel.json to
   screens/output/ (ignored by git).

Limits (read these before trusting a row):
- The phrase match is dumb. It also catches filings that say substantial
  doubt was "alleviated" or does "not" exist, and risk-factor boilerplate.
  Every row has to be read by a person.
- SIC codes are self-reported and coarse. 7372 and 7374 contain crypto
  miners, shells and biotech-adjacent filers. Real software companies filed
  under other codes are missed.
- Revenue comes from three XBRL tags only. Filers that tag revenue another
  way (lenders reporting interest income, for example) drop out at step 4.
  Foreign filers on 20-F or 40-F are not searched at all.
- Only the first CIK on a filing is used; co-registrants are ignored.
- Results change as new filings arrive. Rerun to refresh.

Fair access: one request at a time, at most 4.5 per second, with the declared
User-Agent read at run time from SEC_USER_AGENT in this repository's .env.
The value is never printed or written anywhere.

Run:  python3 screens/going_concern_screen.py
      (self-check only: python3 screens/going_concern_screen.py --check)
Edit START, END, SICS, REV_MIN and REV_MAX below to change the screen.
"""
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
ENV_FILE = HERE.parent / ".env"
START, END = date(2026, 7, 1), date(2026, 11, 27)
SICS = {7361, 7363, 7370, 7371, 7372, 7373, 7374, 7389, 8721, 8741, 8742,
        6141, 6153, 6199, 7380, 7381, 7382}
REV_TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet"]
REV_MIN, REV_MAX = 1_000_000, 75_000_000
MIN_FY_END = "2025-01-01"
MIN_INTERVAL = 1 / 4.5


def load_user_agent():
    """Read SEC_USER_AGENT from the .env file. Stop if it is not there."""
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            key, _, val = line.strip().partition("=")
            if key.removeprefix("export ").strip() == "SEC_USER_AGENT":
                val = val.strip().strip("'\"")
                if val:
                    return val
    sys.exit(f"SEC_USER_AGENT is missing from {ENV_FILE}. Stopping; "
             "not inventing a name or email.")


_last = [0.0]


def get_json(url, ua, tries=5):
    """GET JSON, throttled. Returns None on 404."""
    for attempt in range(tries):
        wait = MIN_INTERVAL - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
        time.sleep(2 ** (attempt + 1))


def month_windows(start, end):
    cur = start
    while cur <= end:
        nxt = date(cur.year + cur.month // 12, cur.month % 12 + 1, 1)
        yield cur, min(end, date.fromordinal(nxt.toordinal() - 1))
        cur = nxt


def search_hits(ua):
    """Yield every full-text search hit (one per matching document)."""
    base = "https://efts.sec.gov/LATEST/search-index?"
    for a, b in month_windows(START, END):
        frm = 0
        while True:
            q = urllib.parse.urlencode({
                "q": '"substantial doubt"', "forms": "10-K,10-Q",
                "dateRange": "custom", "startdt": a.isoformat(),
                "enddt": b.isoformat(), "from": frm})
            data = get_json(base + q, ua)
            hits = data["hits"]["hits"]
            total = data["hits"]["total"]["value"]
            if frm == 0:
                print(f"  {a} to {b}: {total} matching documents", flush=True)
                if total >= 10000:
                    print("  WARNING: hit the 10,000 cap; window is incomplete")
            yield from hits
            frm += len(hits)
            if not hits or frm >= min(total, 10000):
                break


def latest_annual(facts):
    """Return (value, fy_end, tag, prior_value) for the newest full-year revenue."""
    best = None
    for tag in REV_TAGS:
        rows = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}) \
                    .get("units", {}).get("USD", [])
        annual = {}
        for r in rows:
            if not r.get("start") or not r.get("form", "").startswith("10-K"):
                continue
            days = (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days
            if 330 <= days <= 380:
                old = annual.get(r["end"])
                if old is None or r.get("filed", "") > old.get("filed", ""):
                    annual[r["end"]] = r
        if not annual:
            continue
        end = max(annual)
        prior = [annual[e]["val"] for e in sorted(annual)
                 if 330 <= (date.fromisoformat(end) - date.fromisoformat(e)).days <= 400]
        cand = (annual[end]["val"], end, tag, prior[-1] if prior else None)
        if best is None or end > best[1]:
            best = cand
    return best


def selfcheck():
    f = {"facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [
            {"start": "2023-01-01", "end": "2023-12-31", "val": 5, "form": "10-K", "filed": "2024-03-01"},
            {"start": "2024-10-01", "end": "2024-12-31", "val": 2, "form": "10-K", "filed": "2025-03-01"}]}},
        "SalesRevenueNet": {"units": {"USD": [
            {"start": "2024-01-01", "end": "2024-12-31", "val": 8, "form": "10-K", "filed": "2025-03-01"},
            {"start": "2025-01-01", "end": "2025-12-31", "val": 9, "form": "10-K", "filed": "2026-03-01"},
            {"start": "2025-01-01", "end": "2025-12-31", "val": 10, "form": "10-K/A", "filed": "2026-05-01"},
            {"start": "2025-01-01", "end": "2025-09-30", "val": 7, "form": "10-Q", "filed": "2025-11-01"}]}}}}}
    assert latest_annual(f) == (10, "2025-12-31", "SalesRevenueNet", 8), latest_annual(f)
    assert latest_annual({}) is None
    assert [w[1].day for w in month_windows(date(2026, 7, 1), date(2026, 11, 27))] == [31, 31, 30, 31, 27]
    print("self-check ok")


def main():
    selfcheck()
    ua = load_user_agent()
    filings, filers = set(), {}
    print("1. full-text search", flush=True)
    for h in search_hits(ua):
        s = h["_source"]
        if not s.get("ciks"):
            continue
        filings.add(s["adsh"])
        cik = s["ciks"][0]
        main_doc = s.get("file_type", "").startswith("10-")
        key = (s["file_date"], main_doc)
        if cik not in filers or key > filers[cik]["key"]:
            adsh, _, fname = h["_id"].partition(":")
            filers[cik] = {
                "key": key, "form": s.get("form", ""), "date": s["file_date"],
                "sics": {int(x) for x in s.get("sics", []) if str(x).isdigit()},
                "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                       f"{adsh.replace('-', '')}/{fname}"}
    funnel = {"filings_hit": len(filings), "unique_filers": len(filers)}

    print("2. SIC filter (submissions API)", flush=True)
    sic_pass = {}
    for cik, f in filers.items():
        if f["sics"] and not (f["sics"] & SICS):
            continue  # first pass on the SIC attached to the search hit
        sub = get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", ua)
        if sub and str(sub.get("sic", "")).isdigit() and int(sub["sic"]) in SICS:
            sic_pass[cik] = (f, sub)
    funnel["after_sic_filter"] = len(sic_pass)

    print(f"3. revenue filter on {len(sic_pass)} filers", flush=True)
    rows, no_rev = [], 0
    for cik, (f, sub) in sic_pass.items():
        facts = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json", ua)
        rev = latest_annual(facts or {})
        if not rev or rev[1] < MIN_FY_END:
            no_rev += 1
            continue
        if not REV_MIN <= rev[0] <= REV_MAX:
            continue
        rows.append({
            "company": sub.get("name", ""), "cik": int(cik),
            "ticker": " ".join(sub.get("tickers") or []),
            "exchange": " ".join(x for x in (sub.get("exchanges") or []) if x),
            "sic": sub["sic"], "sic_description": sub.get("sicDescription", ""),
            "state": (sub.get("addresses", {}).get("business", {}) or {}).get("stateOrCountry", ""),
            "latest_annual_revenue_usd": rev[0], "revenue_fiscal_year_end": rev[1],
            "prior_year_revenue_usd": rev[3] if rev[3] is not None else "",
            "revenue_xbrl_tag": rev[2], "form": f["form"], "filing_date": f["date"],
            "filing_url": f["url"]})
    funnel["no_recent_tagged_annual_revenue"] = no_rev
    funnel["after_revenue_filter"] = len(rows)
    funnel["run_date"] = date.today().isoformat()
    funnel["window"] = f"{START} to {END}"

    rows.sort(key=lambda r: -r["latest_annual_revenue_usd"])
    OUT.mkdir(exist_ok=True)
    with open(OUT / "going_concern_results.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["company"])
        w.writeheader()
        w.writerows(rows)
    (OUT / "going_concern_funnel.json").write_text(json.dumps(funnel, indent=2) + "\n")
    print(json.dumps(funnel, indent=2))


if __name__ == "__main__":
    selfcheck() if "--check" in sys.argv else main()
