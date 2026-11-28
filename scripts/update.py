# """data.gov.in se mandi bhav lata hai -> data/days/<date>.csv.gz me jodta hai -> docs/data/*.json banata hai."""
# import os, sys, gzip, csv, json, re, glob, time, shutil, subprocess
# from datetime import datetime
# from urllib.parse import urlencode
# import requests

# URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
# PAGE = int(os.getenv("FETCH_LIMIT", "100"))
# KEEP = int(os.getenv("KEEP_DAYS", "120"))
# DAYS_DIR, OUT_DIR = "data/days", "docs/data"
# HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
#        "Accept": "application/json"}

# def num(x):
#     try: return float(x)
#     except Exception: return None

# def page(key, off):
#     params = {"api-key": key, "format": "json", "limit": PAGE, "offset": off}
#     for t in range(4):
#         try:
#             r = requests.get(URL, params=params, headers=HDR, timeout=(10, 40))
#             r.raise_for_status(); return r.json()
#         except Exception as e:
#             print("requests fail", off, str(e)[:100], flush=True)
#         try:
#             out = subprocess.run([shutil.which("curl"), "-s", "-m", "60", URL + "?" + urlencode(params)],
#                                  capture_output=True, text=True, timeout=75)
#             return json.loads(out.stdout)
#         except Exception as e:
#             print("curl fail", str(e)[:100], flush=True)
#         time.sleep(3 * (t + 1))
#     return None

# def fetch_all(key):
#     by, off, bad = {}, 0, 0
#     while True:
#         j = page(key, off)
#         if j is None:
#             bad += 1
#             if bad >= 3: break
#             off += PAGE; continue
#         bad = 0
#         recs = j.get("records", [])
#         if not recs: break
#         for x in recs:
#             try: d = datetime.strptime(x["arrival_date"], "%d/%m/%Y").date().isoformat()
#             except Exception: continue
#             m = num(x.get("modal_price"))
#             if m is None: continue
#             k = (x["state"], x["district"], x["market"], x["commodity"], x.get("variety", ""))
#             by.setdefault(d, {})[k] = [num(x.get("min_price")), num(x.get("max_price")), m]
#         off += PAGE
#         print(f"fetched {off} / {j.get('total')}", flush=True)
#         if off >= int(j.get("total") or 0): break
#     return by

# def load_day(path):
#     out = {}
#     with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
#         rd = csv.reader(f); next(rd, None)
#         for r in rd: out[tuple(r[:5])] = [num(r[5]), num(r[6]), num(r[7])]
#     return out

# def save_days(by):
#     os.makedirs(DAYS_DIR, exist_ok=True)
#     for d, rows in by.items():
#         p = f"{DAYS_DIR}/{d}.csv.gz"
#         cur = load_day(p) if os.path.exists(p) else {}
#         cur.update(rows)
#         with gzip.open(p, "wt", newline="", encoding="utf-8") as f:
#             w = csv.writer(f); w.writerow(["state", "district", "market", "commodity", "variety", "min", "max", "modal"])
#             for k, v in sorted(cur.items()): w.writerow(list(k) + v)

# def build():
#     files = sorted(glob.glob(f"{DAYS_DIR}/*.csv.gz"))[-KEEP:]
#     dates = [os.path.basename(f)[:10] for f in files]
#     st = {}
#     for i, f in enumerate(files):
#         for (s, di, mk, co, va), (mn, mx, md) in load_day(f).items():
#             S = st.setdefault(s, {"rows": {}, "ser": {}})
#             S["rows"][(di, mk, co, va)] = [di, mk, co, va, mn, mx, md, dates[i]]
#             S["ser"].setdefault((di, mk, co), {}).setdefault(i, []).append(md)
#     os.makedirs(OUT_DIR, exist_ok=True)
#     idx = []
#     for s, S in sorted(st.items()):
#         slug = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
#         ser = {"|".join(k): [round(sum(v[i]) / len(v[i])) if i in v else None for i in range(len(dates))] for k, v in S["ser"].items()}
#         with open(f"{OUT_DIR}/{slug}.json", "w", encoding="utf-8") as f:
#             json.dump({"dates": dates, "rows": list(S["rows"].values()), "s": ser}, f, ensure_ascii=False, separators=(",", ":"))
#         idx.append({"name": s, "file": slug + ".json"})
#     with open(f"{OUT_DIR}/index.json", "w", encoding="utf-8") as f:
#         json.dump({"states": idx, "updated": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "days": len(dates)}, f)
#     print("built", len(idx), "states,", len(dates), "days")

# if __name__ == "__main__":
#     if os.getenv("SKIP_FETCH") != "1":
#         key = os.getenv("DATA_GOV_API_KEY")
#         if not key: sys.exit("DATA_GOV_API_KEY secret set nahi hai")
#         by = fetch_all(key)
#         n = sum(len(v) for v in by.values()); print("rows:", n)
#         if n == 0: sys.exit("koi data nahi aaya")
#         save_days(by)
#     build()
"""data.gov.in se mandi bhav lata hai -> data/days/<date>.csv.gz me jodta hai -> docs/data/*.json banata hai."""
import os
import sys
import gzip
import csv
import json
import re
import glob
import time
from datetime import datetime
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
PAGE = int(os.getenv("FETCH_LIMIT", "100"))
KEEP = int(os.getenv("KEEP_DAYS", "120"))
DAYS_DIR, OUT_DIR = "data/days", "docs/data"
HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept": "application/json",
}


def num(value):
    try:
        return float(value)
    except Exception:
        return None


def page(session, key, off):
    params = {
        "api-key": key,
        "format": "json",
        "limit": PAGE,
        "offset": off,
    }

    try:
        response = session.get(
            URL,
            params=params,
            headers=HDR,
            timeout=(10, 60),
        )
        response.raise_for_status()
        data = response.json()

        if not isinstance(data, dict) or "records" not in data:
            raise ValueError("Unexpected API response")

        return data
    except Exception as error:
        print(f"API fetch failed at offset {off}: {error}", flush=True)
        return None


def fetch_all(key):
    by = {}
    off = 0
    bad = 0

    session = requests.Session()
    session.headers.update(HDR)

    retry = Retry(
        total=4,
        connect=4,
        read=4,
        status=4,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))

    while True:
        data = page(session, key, off)

        if data is None:
            bad += 1
            if bad >= 3:
                break
            off += PAGE
            continue

        bad = 0
        records = data.get("records", [])

        if not records:
            break

        for record in records:
            try:
                date = datetime.strptime(
                    record["arrival_date"],
                    "%d/%m/%Y",
                ).date().isoformat()
            except Exception:
                continue

            modal = num(record.get("modal_price"))
            if modal is None:
                continue

            key_tuple = (
                record["state"],
                record["district"],
                record["market"],
                record["commodity"],
                record.get("variety", ""),
            )

            by.setdefault(date, {})[key_tuple] = [
                num(record.get("min_price")),
                num(record.get("max_price")),
                modal,
            ]

        off += PAGE
        print(f"fetched {off} / {data.get('total')}", flush=True)

        if off >= int(data.get("total") or 0):
            break

    return by


def load_day(path):
    output = {}

    with gzip.open(path, "rt", newline="", encoding="utf-8") as file:
        reader = csv.reader(file)
        next(reader, None)

        for row in reader:
            output[tuple(row[:5])] = [
                num(row[5]),
                num(row[6]),
                num(row[7]),
            ]

    return output


def save_days(by):
    os.makedirs(DAYS_DIR, exist_ok=True)

    for date, rows in by.items():
        path = f"{DAYS_DIR}/{date}.csv.gz"
        current = load_day(path) if os.path.exists(path) else {}

        current.update(rows)

        with gzip.open(path, "wt", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow([
                "state",
                "district",
                "market",
                "commodity",
                "variety",
                "min",
                "max",
                "modal",
            ])

            for key_tuple, values in sorted(current.items()):
                writer.writerow(list(key_tuple) + values)


def build():
    files = sorted(glob.glob(f"{DAYS_DIR}/*.csv.gz"))[-KEEP:]
    dates = [os.path.basename(path)[:10] for path in files]

    states = {}

    for index, path in enumerate(files):
        day = load_day(path)

        for (state, district, market, commodity, variety), (
            minimum,
            maximum,
            modal,
        ) in day.items():
            state_data = states.setdefault(
                state,
                {"rows": {}, "series": {}},
            )

            state_data["rows"][(district, market, commodity, variety)] = [
                district,
                market,
                commodity,
                variety,
                minimum,
                maximum,
                modal,
                dates[index],
            ]

            state_data["series"].setdefault(
                (district, market, commodity),
                {},
            ).setdefault(index, []).append(modal)

    os.makedirs(OUT_DIR, exist_ok=True)
    index = []

    for state, state_data in sorted(states.items()):
        slug = re.sub(
            r"[^a-z0-9]+",
            "_",
            state.lower(),
        ).strip("_")

        series = {}

        for series_key, values_by_day in state_data["series"].items():
            series["|".join(series_key)] = [
                round(
                    sum(values_by_day[index])
                    / len(values_by_day[index])
                )
                if index in values_by_day
                else None
                for index in range(len(dates))
            ]

        with open(
            f"{OUT_DIR}/{slug}.json",
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                {
                    "dates": dates,
                    "rows": list(state_data["rows"].values()),
                    "s": series,
                },
                file,
                ensure_ascii=False,
                separators=(",", ":"),
            )

        index.append({
            "name": state,
            "file": slug + ".json",
        })

    with open(
        f"{OUT_DIR}/index.json",
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            {
                "states": index,
                "updated": datetime.utcnow().strftime(
                    "%Y-%m-%d %H:%M UTC"
                ),
                "days": len(dates),
            },
            file,
        )

    print(
        f"built {len(index)} states, {len(dates)} days",
        flush=True,
    )


if __name__ == "__main__":
    if os.getenv("SKIP_FETCH") != "1":
        key = os.getenv("DATA_GOV_API_KEY")

        if not key:
            sys.exit("DATA_GOV_API_KEY secret set nahi hai")

        by = fetch_all(key)
        row_count = sum(len(rows) for rows in by.values())
        print("rows:", row_count, flush=True)

        if row_count == 0:
            print(
                "No fresh data returned; retaining existing data",
                flush=True,
            )
        else:
            save_days(by)

    build()