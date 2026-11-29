"""Form D "stale funding" screen: private companies that raised at the peak and
have filed nothing since.

An add-on to Disclosure Atlas. Same source (SEC EDGAR), different filings: the
notices private companies file when they sell securities. It makes live
requests to SEC.gov and is not part of the archived paper, the app or the
evaluation.

What it does, in order:
1. Reads the SEC's quarterly Form D data sets (one zip per quarter, linked from
   INDEX_URL) from FIRST_QUARTER to the newest one published. Zips are cached
   in the folder given as the first argument so a rerun does not download again.
2. Builds one history per issuer (the primary issuer's CIK on each Form D or
   D/A): filing dates, amount sold, industry group, state.
3. Funnel:
   a. every primary issuer with a Form D or D/A in the window
   b. drop pooled investment funds and industry groups that cannot hold a
      software or financial-services company (KEEP_GROUPS)
   c. keep issuers with at least one filing dated PEAK_START..PEAK_END that
      reports TOTALAMOUNTSOLD >= MIN_SOLD (the "raised at the peak" test)
   d. keep issuers whose LAST Form D or D/A of any size is on or before
      STALE_AFTER (the "nothing since" test)
   e. flag names that hit SCOPE_WORDS, and names on WATCH (a list you supply
      of brands and the legal names they file under)
4. Writes formd_plateau.csv (everything that passes d), formd_watchlist.csv
   (every WATCH brand, pass or fail, with the reason) and formd_funnel.json
   to screens/output/ (ignored by git).

Limits (read these before trusting a row):
- Form D has no field for what a company sells. Step e is a name match, so a
  payroll company with a neutral legal name is only found if it is on WATCH.
  WATCH is written by hand and is the real ceiling of this screen.
- Many venture rounds are never reported on Form D, and some companies file
  under a legal name that looks nothing like the brand. "No Form D found" does
  not mean "no round".
- "No filing since" is not "no money since": debt, SAFEs, insider bridge
  notes and unreported rounds do not show. Check each name by hand.
- A stale issuer may have been acquired or shut down. Form D does not say.
- Amounts are what the issuer typed. D/A filings restate running totals.
- The newest data set ends at a quarter end; filings after that are not in it.

Fair access: one request at a time, under 4.5 per second, with the declared
User-Agent read at run time by going_concern_screen.load_user_agent(). Never
printed.

Run:  python3 screens/formd_plateau_screen.py CACHE_DIR [--watchlist FILE.json]
      (self-check: python3 screens/formd_plateau_screen.py --check)
"""
import csv
import io
import json
import re
import sys
import time
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from going_concern_screen import load_user_agent

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
INDEX_URL = "https://www.sec.gov/data-research/sec-markets-data/form-d-data-sets"
FIRST_QUARTER = "2019q1"
PEAK_START, PEAK_END = date(2019, 1, 1), date(2022, 12, 31)
STALE_AFTER = date(2023, 6, 30)
MIN_SOLD = 10_000_000
KEEP_GROUPS = {"Other Technology", "Computers", "Telecommunications",
               "Other Banking and Financial Services", "Commercial Banking",
               "Insurance", "Business Services", "Other", "Other Health Care",
               "Health Insurance", "Investing"}
SCOPE_WORDS = re.compile(
    r"payroll|bookkeep|\bbooks\b|ledger|\btax(?!i)|invoic|\bhr\b|benefit|payable|"
    r"expens|\bspend|\bwage|accounting|\bcfo\b|cap ?table|incorporat|"
    r"compliance|\bfiling|backoffice|back office|timesheet|\bpeo\b|workforce")

# Brand -> regexes tried against the lowercased issuer name (match from start).
# Empty by default. Supply your own with --watchlist FILE.json; the format is in
# watchlist.example.json.
WATCH = {}


def parse_date(s):
    s = s.strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s[:11] if fmt == "%d-%b-%Y" else s[:10], fmt).date()
        except ValueError:
            pass
    return None


def to_int(s):
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return 0


def watch_brand(name):
    n = name.lower()
    for brand, pats in WATCH.items():
        if any(re.match(p, n) for p in pats):
            return brand
    return ""


def classify(filings):
    """filings: list of (date, sold). Returns (passes_peak, passes_stale, peak_sold, peak_date, last_date)."""
    peak = [(d, s) for d, s in filings if PEAK_START <= d <= PEAK_END and s >= MIN_SOLD]
    last = max(d for d, _ in filings)
    if not peak:
        return False, last <= STALE_AFTER, 0, None, last
    pd_, ps = max(peak, key=lambda x: (x[1], x[0]))
    return True, last <= STALE_AFTER, ps, pd_, last


def selfcheck():
    d = date
    assert classify([(d(2021, 5, 1), 30_000_000)]) == (True, True, 30_000_000, d(2021, 5, 1), d(2021, 5, 1))
    assert classify([(d(2021, 5, 1), 30_000_000), (d(2024, 2, 1), 1)])[:2] == (True, False)
    assert classify([(d(2021, 5, 1), 9_999_999)])[:2] == (False, True)
    assert classify([(d(2018, 5, 1), 50_000_000), (d(2023, 6, 30), 0)])[:2] == (False, True)
    assert parse_date("30-DEC-2021") == d(2021, 12, 30) and parse_date("2021-12-30") == d(2021, 12, 30)
    WATCH["Example Books"] = [r"example books"]
    assert watch_brand("Example Books, Inc.") == "Example Books" and watch_brand("An Example Books Co") == ""
    del WATCH["Example Books"]
    assert SCOPE_WORDS.search("acme payroll inc") and not SCOPE_WORDS.search("taxi co")
    print("self-check ok")


_last = [0.0]


def get_bytes(url, ua):
    wait = 0.25 - (time.monotonic() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def table(z, suffix):
    name = next(n for n in z.namelist() if n.upper().endswith(suffix))
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"),
                                  delimiter="\t", quoting=csv.QUOTE_NONE)


def main(cache):
    selfcheck()
    cache.mkdir(parents=True, exist_ok=True)
    ua = load_user_agent()
    index = get_bytes(INDEX_URL, ua).decode("utf-8", "replace")
    links = {m.group(2).lower(): m.group(1) for m in
             re.finditer(r'href="([^"]+/(\d{4}q\d)_d[^"/]*\.zip)"', index, re.I)}
    quarters = sorted(q for q in links if q >= FIRST_QUARTER)
    print(f"1. {len(quarters)} quarterly data sets, {quarters[0]} to {quarters[-1]}", flush=True)

    issuers = {}                      # cik -> dict
    filings = defaultdict(list)       # cik -> [(date, sold, accession, type, group, pooled)]
    n_filings = 0
    for q in quarters:
        path = cache / f"{q}_d.zip"
        if not path.exists():
            path.write_bytes(get_bytes("https://www.sec.gov" + links[q], ua))
        z = zipfile.ZipFile(path)
        sub = {r["ACCESSIONNUMBER"]: r for r in table(z, "FORMDSUBMISSION.TSV")}
        off = {r["ACCESSIONNUMBER"]: r for r in table(z, "OFFERING.TSV")}
        for r in table(z, "ISSUERS.TSV"):
            if r.get("IS_PRIMARYISSUER_FLAG") != "YES":
                continue
            a = r["ACCESSIONNUMBER"]
            s, o = sub.get(a), off.get(a)
            d = parse_date(s["FILING_DATE"]) if s else None
            if not d or not o:
                continue
            n_filings += 1
            cik = r["CIK"].lstrip("0")
            pooled = (o.get("ISPOOLEDINVESTMENTFUNDTYPE") == "true"
                      or o.get("INDUSTRYGROUPTYPE") == "Pooled Investment Fund")
            filings[cik].append((d, to_int(o.get("TOTALAMOUNTSOLD")), a,
                                 s["SUBMISSIONTYPE"], o.get("INDUSTRYGROUPTYPE", ""), pooled))
            cur = issuers.get(cik)
            if cur is None or d >= cur["_d"]:
                issuers[cik] = {"_d": d, "name": r["ENTITYNAME"], "state": r["STATEORCOUNTRY"],
                                "year_inc": r.get("YEAROFINC_VALUE_ENTERED", ""),
                                "names": (cur["names"] if cur else set()) | {r["ENTITYNAME"]}}
            else:
                cur["names"].add(r["ENTITYNAME"])
        print(f"   {q}: {len(sub)} filings", flush=True)

    funnel = {"data_sets": f"{quarters[0]} to {quarters[-1]}", "filings_read": n_filings,
              "a_unique_primary_issuers": len(issuers)}
    stage_b, stage_c, stage_d, watch_rows = 0, 0, [], []
    for cik, fl in filings.items():
        info = issuers[cik]
        brand = next((b for b in map(watch_brand, info["names"]) if b), "")
        operating = (not any(f[5] for f in fl)) and any(f[4] in KEEP_GROUPS for f in fl)
        pk, st, sold, pdate, last = classify([(f[0], f[1]) for f in fl])
        row = {"brand_on_watchlist": brand, "issuer": info["name"], "cik": cik,
               "state": info["state"], "year_inc": info["year_inc"],
               "industry_group": max(fl)[4], "n_form_d": len(fl),
               "peak_sold_usd": sold, "peak_filing_date": pdate or "",
               "last_form_d_date": last, "last_form_d_sold_usd": max(fl)[1],
               "name_keyword_hit": bool(SCOPE_WORDS.search(info["name"].lower())),
               "_acc": max(fl)[2],
               "edgar": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=D"}
        if brand and (any(f[5] for f in fl) or " series of " in info["name"].lower()):
            brand = ""  # a fund or SPV that only shares the brand name
            row["brand_on_watchlist"] = ""
        if brand:
            why = ("PASS: raised at peak, nothing since" if pk and st else
                   "raised since mid-2023" if pk else
                   "no filing of $10M+ in 2019-2022" + ("" if st else "; filed since mid-2023"))
            watch_rows.append({**row, "result": why,
                               "all_filings": "; ".join(f"{f[0]} {f[3]} ${f[1]:,}" for f in sorted(fl))})
        if not operating:
            continue
        stage_b += 1
        if not pk:
            continue
        stage_c += 1
        if st:
            stage_d.append(row)

    # executives and directors on the latest filing of each surviving issuer
    need = {r["_acc"] for r in stage_d} | {r["_acc"] for r in watch_rows}
    people = defaultdict(list)
    for q in quarters:
        for r in table(zipfile.ZipFile(cache / f"{q}_d.zip"), "RELATEDPERSONS.TSV"):
            if r["ACCESSIONNUMBER"] in need:
                rel = "/".join(x for x in (r.get("RELATIONSHIP_1"), r.get("RELATIONSHIP_2"),
                                           r.get("RELATIONSHIP_3")) if x)
                people[r["ACCESSIONNUMBER"]].append(
                    f"{r.get('FIRSTNAME', '')} {r.get('LASTNAME', '')} ({rel})".strip())
    for r in stage_d + watch_rows:
        r["related_persons_last_filing"] = "; ".join(people.get(r.pop("_acc"), []))

    found = {r["brand_on_watchlist"] for r in watch_rows}
    for b in sorted(set(WATCH) - found):
        watch_rows.append({"brand_on_watchlist": b, "result": "no Form D found under the names tried"})
    funnel.update({
        "b_operating_company_in_kept_industry_groups": stage_b,
        "c_filing_of_10m_plus_dated_2019_to_2022": stage_c,
        "d_and_no_form_d_after_2023_06_30": len(stage_d),
        "e_of_d_name_keyword_hits": sum(r["name_keyword_hit"] for r in stage_d),
        "e_of_d_on_watchlist": sum(bool(r["brand_on_watchlist"]) for r in stage_d),
        "watchlist_brands": len(WATCH), "watchlist_brands_with_a_form_d": len(found),
        "run_date": date.today().isoformat()})

    stage_d.sort(key=lambda r: (not r["brand_on_watchlist"], not r["name_keyword_hit"], -r["peak_sold_usd"]))
    watch_rows.sort(key=lambda r: (r["result"], r["brand_on_watchlist"]))
    for fname, rows in (("formd_plateau.csv", stage_d), ("formd_watchlist.csv", watch_rows)):
        cols = list(dict.fromkeys(k for r in rows for k in r))
        OUT.mkdir(exist_ok=True)
        with open(OUT / fname, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    (OUT / "formd_funnel.json").write_text(json.dumps(funnel, indent=2) + "\n")
    print(json.dumps(funnel, indent=2))


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--check" in args:
        selfcheck()
    else:
        if "--watchlist" in args:
            i = args.index("--watchlist")
            WATCH.update(json.loads(Path(args[i + 1]).read_text()))
            del args[i:i + 2]
        if len(args) != 1:
            sys.exit("usage: python3 screens/formd_plateau_screen.py CACHE_DIR [--watchlist FILE.json]")
        main(Path(args[0]))
