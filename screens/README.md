# Screens: finding companies in SEC filings

Disclosure Atlas studies the language of SEC filings. These three scripts use the same
source, SEC EDGAR, for a different job: finding companies worth a closer look. One reads
the notices private companies file when they raise money. Two search the reports of small
public companies for signs of strain.

Each is one plain Python file with nothing to install. Every row a screen produces is a
lead for a person to read. It is not a statement that a company is in trouble or for sale.

## What each screen does

| Screen | Reads | Finds |
|---|---|---|
| [`formd_plateau_screen.py`](formd_plateau_screen.py) | Form D, the notice a private company files when it sells securities | Private companies that reported raising $10M or more in 2019 to 2022 and have filed no Form D since mid-2023 |
| [`distress_phrase_screen.py`](distress_phrase_screen.py) | 10-K, 10-Q and 8-K reports | Small public companies whose reports contain any of 7 phrases, such as "going concern" and "strategic alternatives" |
| [`going_concern_screen.py`](going_concern_screen.py) | 10-K and 10-Q reports | The narrower first pass: small public companies whose latest reports contain "substantial doubt" |

## Last recorded runs

Counts move as new filings arrive. Company names are not published here; the output files stay local.

**Private companies (`formd_plateau_screen.py`, run 2026-11-29)**

| Step | Count |
|---|---:|
| Form D filings read, 2019 Q1 to 2026 Q3 | 428,308 |
| Issuers | 236,267 |
| Operating companies in the industry groups kept (funds dropped) | 49,959 |
| Reported $10M or more sold in a filing dated 2019 to 2022 | 6,563 |
| And no Form D after June 30, 2023, in the data sets through Sept 30, 2026 | 4,826 |
| Still none in EDGAR's filing index through Nov 27, 2026 | 4,810 |

Form D gives only a broad industry group, so the screen also checks a watchlist of brands
you supply. For each brand it reports the company's own filings and any investor vehicle
named after it. Many venture-backed companies never file a Form D themselves, but a
syndicate that bought into the round does.

**Public companies (`distress_phrase_screen.py`, run 2026-11-29 for 2026-06-01 to 2026-11-28)**

| Step | Count |
|---|---:|
| Search hits summed over the 7 phrases (before the Item 3.01 rule) | 13,504 |
| Companies | 3,341 |
| In the industry codes kept | 565 |
| With latest full-year revenue of $2M to $75M | 115 |

**Public companies, first pass (`going_concern_screen.py`, run 2026-11-27 for 2026-07-01 to 2026-11-27)**

| Step | Count |
|---|---:|
| Filings containing "substantial doubt" | 2,886 |
| Companies | 1,519 |
| In the industry codes kept | 265 |
| With latest full-year revenue of $1M to $75M | 74 |

## Run

```sh
python3 screens/formd_plateau_screen.py --check        # self-check, no network
python3 screens/formd_plateau_screen.py screens/cache  # downloads the SEC data sets, then screens
python3 screens/formd_plateau_screen.py screens/cache --watchlist my_list.json

python3 screens/distress_phrase_screen.py --check      # self-check, no network
python3 screens/distress_phrase_screen.py              # about 10 minutes

python3 screens/going_concern_screen.py --check        # self-check, no network
python3 screens/going_concern_screen.py
```

The screens make live requests to SEC.gov, so each needs `SEC_USER_AGENT` set in the
repository's `.env` (a name and an email, as the SEC asks). The value is read at run time
and never printed. Results are written to `screens/output/`. That folder and
`screens/cache/` are ignored by git. The watchlist format is in `watchlist.example.json`.

## Limits

- All three screens match words and names. A person has to read every row before it means anything.
- "Going concern" and "wind down" also appear in filings that are not about the filer's own
  trouble, and in filings that say a doubt was resolved.
- Many funding rounds are never reported on Form D. "No filing since" does not mean "no money since".
- An investor vehicle match is a name match. A short or common brand name will also match unrelated funds.
- Industry codes and industry groups are self-reported and coarse.

The full list of limits is at the top of each script. These screens are separate from the
paper, the app and the evaluation in the rest of this repository.
