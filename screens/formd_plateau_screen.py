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
   b. drop issuers that marked themselves as pooled investment funds, and
      industry groups that cannot hold a software or financial-services
      company (KEEP_GROUPS). This is the issuer's own label: some funds and
      partnerships that did not tick the fund box remain.
   c. keep issuers with at least one filing dated PEAK_START..PEAK_END that
      reports TOTALAMOUNTSOLD >= MIN_SOLD (the "raised at the peak" test)
   d. keep issuers whose LAST Form D or D/A of any size, as primary issuer,
      is on or before STALE_AFTER (the "nothing since" test)
   e. flag names that hit SCOPE_WORDS, and names on WATCH (a list you supply
      of brands and the legal names they file under)
   f. check the survivors of d, and the WATCH rows, against EDGAR's quarterly
      filing index for the quarters after the newest data set, so "nothing
      since" is current to the last business day and not only to the last
      quarter end. The index lists every filer on a Form D, not only the
      primary issuer.
4. For every WATCH brand, also lists other Form D filers that carry the brand
   in their name: pooled funds, "series of" entities and any issuer with the
   brand somewhere other than the start, for example "Syndicate Example Books
   LLC". Many venture-backed companies never file a Form D themselves, but a
   syndicate vehicle that bought into the round does. This is a name match
   and a lead to check by hand. It also catches unrelated companies and funds
   that share a word with the brand.
5. Writes formd_plateau.csv (everything that passes d), formd_watchlist.csv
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
- The newest data set ends at a quarter end. Step f covers the gap with the
  filing index, which lists who filed a Form D but not how much was sold.
- A vehicle's amount is that vehicle's stake, not the size of the round, so
  a name match never counts toward the $10M test and the "nothing since" test
  is not applied to the brand through it. A short or common brand name will
  match unrelated funds and companies; read the names.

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
import urllib.error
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


def whole(pattern):
    """The pattern as a whole word or phrase anywhere in a name."""
    return r"(?<!\w)(?:%s)(?!\w)" % pattern


_any_brand = [None]


def prepare_watch():
    """Build the one-pass prefilter for vehicle_brand. Call after WATCH changes."""
    pats = [p for ps in WATCH.values() for p in ps]
    _any_brand[0] = re.compile("|".join(whole(p) for p in pats)) if pats else None


def vehicle_brand(name):
    """Brand named anywhere inside another filer's name ("Syndicate Example Books LLC")."""
    n = name.lower()
    if not _any_brand[0] or not _any_brand[0].search(n):
        return ""
    for brand, pats in WATCH.items():
        if any(re.search(whole(p), n) for p in pats):
            return brand
    return ""


def later_form_d_filers(index_text):
    """CIKs with a D or D/A in one EDGAR master.idx, and the newest such filing date."""
    ciks, newest = set(), ""
    for line in index_text.splitlines():
        p = line.split("|")
        if len(p) == 5 and p[2] in ("D", "D/A"):
            ciks.add(p[0].lstrip("0"))
            newest = max(newest, p[3])
    return ciks, newest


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
    saved = dict(WATCH)               # test on a clean list, then put the user's back
    WATCH.clear()
    WATCH.update({"Example Books": [r"example books"], "Dotted": [r"dotted inc\."]})
    prepare_watch()
    assert watch_brand("Example Books, Inc.") == "Example Books" and watch_brand("An Example Books Co") == ""
    assert vehicle_brand("Syndicate Example Books LLC") == "Example Books"
    assert vehicle_brand("Example Bookstore Fund LP") == "" and vehicle_brand("Other Fund LP") == ""
    assert vehicle_brand("SPV for Dotted Inc. LLC") == "Dotted"
    WATCH.clear()
    prepare_watch()
    assert vehicle_brand("Syndicate Example Books LLC") == ""
    WATCH.update(saved)
    prepare_watch()
    idx = "CIK|Company Name|Form Type|Date Filed|Filename\n0000012|A|D|2026-10-09|x\n34|B|10-Q|2026-11-16|y\n56|C|D/A|2026-11-05|z"
    assert later_form_d_filers(idx) == ({"12", "56"}, "2026-11-05")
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
    vehicles = defaultdict(list)      # brand -> [(last date, name, cik, largest sold, filings)]
    for cik, fl in filings.items():
        info = issuers[cik]
        brand = next((b for b in map(watch_brand, info["names"]) if b), "")
        # a fund, a "series of" entity, or any issuer that carries the brand
        # somewhere other than the start of its name ("Syndicate Example Books LLC")
        if not brand or any(f[5] for f in fl) or " series of " in info["name"].lower():
            vb = next((b for b in map(vehicle_brand, info["names"]) if b), "")
            if vb:
                vehicles[vb].append((max(f[0] for f in fl), info["name"], cik,
                                     max(f[1] for f in fl), len(fl)))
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
    for r in watch_rows:
        v = sorted(vehicles.get(r["brand_on_watchlist"], []))
        r["other_filers_with_brand_in_name"] = len(v)
        r["last_other_filer_form_d_date"] = v[-1][0] if v else ""
        r["other_filer_names"] = "; ".join(
            f"{n} (CIK {c}, {k} filing{'s' if k != 1 else ''}, last {d}, ${s:,})" for d, n, c, s, k in v)
        if v and r["brand_on_watchlist"] not in found:
            r["result"] = (f"no Form D under the names tried; brand appears in {len(v)} other filer name(s), "
                           f"last {v[-1][0]} (possible investor vehicle; name match, check by hand)")
        elif v and v[-1][0] > STALE_AFTER and r["result"].startswith("PASS"):
            r["result"] += f"; but another filer with the brand in its name filed {v[-1][0]} (check by hand)"

    # step f: who has filed a Form D since the newest data set
    y, qn = int(quarters[-1][:4]), int(quarters[-1][5])
    now = (date.today().year, (date.today().month - 1) // 3 + 1)
    later, through = set(), ""
    while True:
        y, qn = (y, qn + 1) if qn < 4 else (y + 1, 1)
        if (y, qn) > now:
            break
        try:
            text = get_bytes(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{qn}/master.idx",
                             ua).decode("latin-1")
        except urllib.error.HTTPError as e:
            if (y, qn) == now and e.code in (403, 404):
                break                 # the current quarter's index is not published yet
            raise
        ciks, newest = later_form_d_filers(text)
        later |= ciks
        through = max(through, newest)
    for r in stage_d + watch_rows:
        if r.get("cik"):
            r["form_d_after_data_sets"] = r["cik"] in later
    funnel.update({
        "b_operating_company_in_kept_industry_groups": stage_b,
        "c_filing_of_10m_plus_dated_2019_to_2022": stage_c,
        "d_and_no_form_d_after_2023_06_30": len(stage_d),
        "e_of_d_name_keyword_hits": sum(r["name_keyword_hit"] for r in stage_d),
        "e_of_d_on_watchlist": sum(bool(r["brand_on_watchlist"]) for r in stage_d),
        "f_of_d_with_no_form_d_in_edgar_index_since": sum(not r["form_d_after_data_sets"] for r in stage_d),
        "f_index_checked_through": through,
        "watchlist_brands": len(WATCH), "watchlist_brands_with_a_form_d": len(found),
        "watchlist_brands_named_only_in_other_filers":
            sum(1 for b in set(WATCH) - found if vehicles.get(b)),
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
