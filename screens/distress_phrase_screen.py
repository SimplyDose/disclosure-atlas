"""Distress-phrase screen: the wider second pass after going_concern_screen.py.

going_concern_screen.py looks for one phrase ("substantial doubt") in 10-K and
10-Q reports. This screen casts a wider net over the same source:

1. Asks SEC EDGAR full-text search for every 10-K, 10-Q and 8-K filed from
   START to END that contains any of the 7 phrases in PHRASES. The two listing
   phrases ("delisting", "continued listing") are searched in 8-Ks only, and a
   hit counts only if the 8-K reports Item 3.01 (notice of delisting, failure to
   satisfy a listing rule, or transfer of listing). Without that rule they match thousands of
   routine risk-factor sentences.
2. Reduces the hits to unique filers (first CIK on each filing) and records,
   for each filer, which phrases matched and the newest filing for each.
3. Keeps filers whose SIC code is in SICS (the first screen's list plus more
   finance, advertising and services codes).
4. Keeps filers whose latest full-year revenue, from XBRL company facts, is
   REV_MIN to REV_MAX. Uses the first screen's revenue tags plus four more so
   lenders that report interest income are not dropped. For those filers the
   revenue column is interest income; the revenue_xbrl_tag column says which
   tag was used.
5. Writes distress_phrase_results.csv and distress_phrase_funnel.json to
   screens/output/ (ignored by git).

The limits listed at the top of going_concern_screen.py all apply here, and
more strongly: "going concern" and "wind down" appear in many filings that are
not about the filer being in trouble. Every row has to be read by a person. A
row is a lead to look into. It is not a statement that a company is in trouble
or for sale.

Fair access, the User-Agent rule and the request code are shared with
going_concern_screen.py.

Run:  python3 screens/distress_phrase_screen.py
      (self-check only: python3 screens/distress_phrase_screen.py --check)
Edit START, END, PHRASES, SICS, REV_MIN and REV_MAX below to change the screen.
"""
import csv
import json
import sys
import urllib.parse
from datetime import date

import going_concern_screen as base
from going_concern_screen import OUT, get_json, load_user_agent, month_windows

START, END = date(2026, 6, 1), date(2026, 11, 28)
PHRASES = ['"strategic alternatives"', '"explore a sale"', '"going concern"',
           '"wind down"', '"sale of substantially all"',
           '"delisting"', '"continued listing"']
EIGHT_K_ONLY = {'"delisting"', '"continued listing"'}   # keep only Item 3.01
SICS = base.SICS | {6099, 6111, 6159, 6163, 6411, 7310, 7311, 7320, 7375,
                    7377, 7379, 8700, 8744}
REV_TAGS = base.REV_TAGS + [
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "RevenuesNetOfInterestExpense", "InterestAndDividendIncomeOperating",
    "InterestAndFeeIncomeLoansAndLeases"]
REV_MIN, REV_MAX = 2_000_000, 75_000_000
base.REV_TAGS = REV_TAGS   # latest_annual reads the tag list from the first screen


def forms_for(phrase):
    return "8-K" if phrase in EIGHT_K_ONLY else "10-K,10-Q,8-K"


def counts(phrase, source):
    """True if this search hit should count for this phrase."""
    if not source.get("ciks"):
        return False
    return phrase not in EIGHT_K_ONLY or "3.01" in (source.get("items") or [])


def search_hits(ua, phrase):
    url = "https://efts.sec.gov/LATEST/search-index?"
    n = 0
    for a, b in month_windows(START, END):
        frm = 0
        while True:
            q = urllib.parse.urlencode({
                "q": phrase, "forms": forms_for(phrase), "dateRange": "custom",
                "startdt": a.isoformat(), "enddt": b.isoformat(), "from": frm})
            data = get_json(url + q, ua)
            hits, total = data["hits"]["hits"], data["hits"]["total"]["value"]
            if frm == 0:
                n += total
                if total >= 10000:
                    print(f"  WARNING {phrase} {a}: hit the 10,000 cap; window is incomplete")
            yield from hits
            frm += len(hits)
            if not hits or frm >= min(total, 10000):
                break
    print(f"  {phrase} [{forms_for(phrase)}]: {n} matching documents", flush=True)


def selfcheck():
    base.selfcheck()
    assert EIGHT_K_ONLY <= set(PHRASES)
    lender = {"facts": {"us-gaap": {"InterestAndFeeIncomeLoansAndLeases": {"units": {"USD": [
        {"start": "2025-01-01", "end": "2025-12-31", "val": 3, "form": "10-K", "filed": "2026-03-01"}]}}}}}
    assert base.latest_annual(lender) == (3, "2025-12-31", "InterestAndFeeIncomeLoansAndLeases", None)
    assert forms_for('"delisting"') == "8-K"
    assert forms_for('"going concern"') == "10-K,10-Q,8-K"
    assert counts('"going concern"', {"ciks": ["1"]})
    assert not counts('"going concern"', {"ciks": []})
    assert counts('"delisting"', {"ciks": ["1"], "items": ["3.01", "9.01"]})
    assert not counts('"delisting"', {"ciks": ["1"], "items": ["8.01"]})
    assert not counts('"continued listing"', {"ciks": ["1"]})
    print("self-check ok")


def main():
    selfcheck()
    ua = load_user_agent()
    filers, per_phrase, docs = {}, {}, 0
    print("1. full-text search", flush=True)
    for phrase in PHRASES:
        seen = set()
        for h in search_hits(ua, phrase):
            s = h["_source"]
            docs += 1
            if not counts(phrase, s):
                continue
            cik = int(s["ciks"][0])
            seen.add(cik)
            adsh, _, fname = h["_id"].partition(":")
            f = filers.setdefault(cik, {"phrases": {}, "sics": set()})
            f["sics"] |= {int(x) for x in s.get("sics", []) if str(x).isdigit()}
            url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                   f"{adsh.replace('-', '')}/{fname}")
            old = f["phrases"].get(phrase)
            if old is None or s["file_date"] > old[0]:
                f["phrases"][phrase] = (s["file_date"], s.get("form", ""), url)
        per_phrase[phrase.strip('"')] = len(seen)
    funnel = {"documents_hit": docs, "filers_per_phrase": per_phrase,
              "unique_filers": len(filers)}

    print("2. SIC and revenue filters", flush=True)
    rows, no_rev, sic_pass = [], 0, 0
    for cik, f in filers.items():
        if f["sics"] and not (f["sics"] & SICS):
            continue  # first pass on the SIC attached to the search hit
        sub = get_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua)
        if not (sub and str(sub.get("sic", "")).isdigit() and int(sub["sic"]) in SICS):
            continue
        sic_pass += 1
        facts = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ua)
        rev = base.latest_annual(facts or {})
        if not rev or rev[1] < base.MIN_FY_END:
            no_rev += 1
            continue
        if not REV_MIN <= rev[0] <= REV_MAX:
            continue
        ph = sorted(f["phrases"].items(), key=lambda kv: kv[1][0], reverse=True)
        rows.append({
            "company": sub.get("name", ""), "cik": cik,
            "ticker": " ".join(sub.get("tickers") or []),
            "exchange": " ".join(x for x in (sub.get("exchanges") or []) if x),
            "sic": sub["sic"], "sic_description": sub.get("sicDescription", ""),
            "state": (sub.get("addresses", {}).get("business", {}) or {}).get("stateOrCountry", ""),
            "latest_annual_revenue_usd": rev[0], "revenue_fiscal_year_end": rev[1],
            "prior_year_revenue_usd": rev[3] if rev[3] is not None else "",
            "revenue_xbrl_tag": rev[2],
            "phrases": "; ".join(f"{p.strip(chr(34))} ({v[1]} {v[0]})" for p, v in ph),
            "latest_hit_url": ph[0][1][2]})
    funnel.update(after_sic_filter=sic_pass, no_recent_tagged_annual_revenue=no_rev,
                  after_revenue_filter=len(rows),
                  window=f"{START} to {END}", run_date=date.today().isoformat())

    rows.sort(key=lambda r: -r["latest_annual_revenue_usd"])
    OUT.mkdir(exist_ok=True)
    with open(OUT / "distress_phrase_results.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["company"])
        w.writeheader()
        w.writerows(rows)
    (OUT / "distress_phrase_funnel.json").write_text(json.dumps(funnel, indent=2) + "\n")
    print(json.dumps(funnel, indent=2))


if __name__ == "__main__":
    selfcheck() if "--check" in sys.argv else main()
