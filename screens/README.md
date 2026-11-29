# Screens

Two small add-ons to Disclosure Atlas. They use the same source, SEC EDGAR, to find
companies instead of studying language. Both are plain Python with nothing to install.

They are separate from the paper, the app and the evaluation. Unlike the rest of this
repository they make live requests to SEC.gov, so each needs `SEC_USER_AGENT` set in the
repository's `.env` (a name and an email, as the SEC asks). The value is read at run time
and never printed.

| Screen | Reads | Finds |
|---|---|---|
| `going_concern_screen.py` | 10-K and 10-Q reports of public companies | Small public companies, in the industry codes you choose, whose latest reports contain "substantial doubt" |
| `formd_plateau_screen.py` | Form D notices, which private companies file when they raise money | Private companies that raised $10M or more in 2019 to 2022 and have filed nothing since mid-2023 |

## Run

```sh
python3 screens/going_concern_screen.py --check        # self-check, no network
python3 screens/going_concern_screen.py                # runs the screen

python3 screens/formd_plateau_screen.py --check        # self-check, no network
python3 screens/formd_plateau_screen.py screens/cache  # downloads the SEC data sets, then screens
python3 screens/formd_plateau_screen.py screens/cache --watchlist my_list.json
```

Results are written to `screens/output/`. That folder and `screens/cache/` are ignored by git.

## Limits

- Both screens match words and names. Every row has to be read by a person before it means anything.
- A going-concern phrase also appears in filings that say the doubt was resolved.
- Form D has no field for what a company sells. To find companies in one line of business,
  supply a watchlist of brands and the legal names they file under (see `watchlist.example.json`).
- Many funding rounds are never reported on Form D. "No filing since" does not mean "no money since".
- A row is a lead to look into. It is not a statement that a company is in trouble or for sale.

The full list of limits is at the top of each script.
