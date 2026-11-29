# Mandi Bhav (GitHub Actions + Pages, bina server)
- `.github/workflows/update.yml`: har 3 ghante `data.gov.in` se fetch -> `data/days/*.csv.gz` -> `docs/data/*.json` -> commit
- `docs/`: website (GitHub Pages). Secret: `DATA_GOV_API_KEY`
- **Historical Backfill**: GitHub Actions -> `update-data` -> **Run workflow** me `backfill_days` (e.g. `30` ya `60`) aur optional `backfill_state` (e.g. `Madhya Pradesh`) set karein; ya locally chalayein:
  `BACKFILL_DAYS=30 BACKFILL_STATE="Madhya Pradesh" DATA_GOV_API_KEY=... python scripts/update.py`
- **Local build & tests**: `SKIP_FETCH=1 python scripts/update.py` aur `python -m unittest discover -s tests`
