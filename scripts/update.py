"""Fetch mandi bhav from data.gov.in -> merge into data/days/<date>.csv.gz -> build docs/data/*.json."""
import csv
import glob
import gzip
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DAILY_URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
HIST_URL = "https://api.data.gov.in/resource/35985678-0d79-46b4-9ed6-6f13308a1d24"
PAGE = int(os.getenv("FETCH_LIMIT", "100"))
KEEP = int(os.getenv("KEEP_DAYS", "120"))
DAYS_DIR = os.getenv("DAYS_DIR", "data/days")
OUT_DIR = os.getenv("OUT_DIR", "docs/data")
IST = timezone(timedelta(hours=5, minutes=30))
HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y")


def num(value):
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except Exception:
        return None


def compact_num(value):
    if value is None:
        return None
    return int(value) if value.is_integer() else round(value, 2)


def clean_text(value):
    if value is None:
        return ""
    return str(value).strip().replace("|", "/")


def parse_date_str(value):
    text = clean_text(value)
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_record(record):
    if not isinstance(record, dict):
        return None
    lowered = {str(k).lower(): v for k, v in record.items()}

    iso_date = parse_date_str(lowered.get("arrival_date"))
    modal = num(lowered.get("modal_price"))
    if iso_date is None or modal is None or modal <= 0:
        return None

    state = clean_text(lowered.get("state"))
    district = clean_text(lowered.get("district"))
    market = clean_text(lowered.get("market"))
    commodity = clean_text(lowered.get("commodity"))
    variety = clean_text(lowered.get("variety"))

    if not (state and district and market and commodity):
        return None

    key_tuple = (state, district, market, commodity, variety)
    values = [
        num(lowered.get("min_price")),
        num(lowered.get("max_price")),
        modal,
    ]
    return iso_date, key_tuple, values


def create_session():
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
    return session


def fetch_page(session, url, key, off, extra_params=None, limit=None):
    params = {
        "api-key": key,
        "format": "json",
        "limit": limit or PAGE,
        "offset": off,
    }
    if extra_params:
        params.update(extra_params)

    try:
        response = session.get(url, params=params, headers=HDR, timeout=(10, 60))
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or "records" not in data:
            raise ValueError("Unexpected API response shape")
        return data, True
    except Exception as error:
        print(f"API fetch failed at offset {off}: {error}", flush=True)
        return None, False


def fetch_paginated(session, url, key, extra_params=None, label="daily"):
    by = {}
    off = 0
    bad = 0
    failed_pages = 0

    while True:
        data, ok = fetch_page(session, url, key, off, extra_params=extra_params)
        if not ok:
            bad += 1
            failed_pages += 1
            if bad >= 3:
                break
            off += PAGE
            continue

        bad = 0
        records = data.get("records") or []
        if not records:
            break

        for record in records:
            parsed = parse_record(record)
            if not parsed:
                continue
            iso_date, key_tuple, values = parsed
            by.setdefault(iso_date, {})[key_tuple] = values

        off += PAGE
        total = int(data.get("total") or 0)
        print(f"[{label}] fetched {min(off, total) if total else off} / {total}", flush=True)
        if total and off >= total:
            break

    return by, failed_pages


def probe_hist_schema(session, key):
    data, ok = fetch_page(session, HIST_URL, key, 0, limit=1)
    date_field = "Arrival_Date"
    state_field = "State"
    date_fmt = "%d/%m/%Y"

    if ok and data.get("records"):
        sample = data["records"][0]
        for field_key in sample.keys():
            if field_key.lower() == "arrival_date":
                date_field = field_key
            elif field_key.lower() == "state":
                state_field = field_key

        sample_date = clean_text(sample.get(date_field))
        if re.match(r"^\d{4}-\d{2}-\d{2}$", sample_date):
            date_fmt = "%Y-%m-%d"
        elif re.match(r"^\d{2}-\d{2}-\d{4}$", sample_date):
            date_fmt = "%d-%m-%Y"

    return date_field, state_field, date_fmt


def merge_buckets(target, incoming):
    for iso_date, rows in incoming.items():
        target.setdefault(iso_date, {}).update(rows)


def fetch_historical(
    session,
    key,
    days,
    state_filter="",
    days_dir=DAYS_DIR,
    overwrite=False,
):
    date_field, state_field, date_fmt = probe_hist_schema(session, key)
    alt_fmt = "%Y-%m-%d" if date_fmt != "%Y-%m-%d" else "%d/%m/%Y"
    today = datetime.now(IST).date()

    by = {}
    total_failed = 0
    checked_alt = False

    for offset_days in range(days):
        target_day = today - timedelta(days=offset_days)
        iso = target_day.isoformat()
        day_path = os.path.join(days_dir, f"{iso}.csv.gz")

        if (
            not overwrite
            and not state_filter
            and offset_days > 3
            and os.path.exists(day_path)
        ):
            print(f"[hist] skipping cached {iso}", flush=True)
            continue

        params = {f"filters[{date_field}]": target_day.strftime(date_fmt)}
        if state_filter:
            params[f"filters[{state_field}]"] = state_filter

        day_by, failed = fetch_paginated(
            session,
            HIST_URL,
            key,
            extra_params=params,
            label=f"hist {iso}",
        )

        # If the first probed day returns 0 rows cleanly, verify alternate date format once.
        if not checked_alt and not day_by and failed == 0:
            checked_alt = True
            alt_params = {f"filters[{date_field}]": target_day.strftime(alt_fmt)}
            if state_filter:
                alt_params[f"filters[{state_field}]"] = state_filter
            alt_by, alt_failed = fetch_paginated(
                session,
                HIST_URL,
                key,
                extra_params=alt_params,
                label=f"hist-alt {iso}",
            )
            if alt_by:
                date_fmt = alt_fmt
                day_by = alt_by
                failed = alt_failed

        total_failed += failed
        merge_buckets(by, day_by)

    return by, total_failed


def load_day(path):
    output = {}
    with gzip.open(path, "rt", newline="", encoding="utf-8") as file:
        reader = csv.reader(file)
        next(reader, None)
        for row in reader:
            if len(row) < 8:
                continue
            modal = num(row[7])
            if modal is None:
                continue
            output[tuple(row[:5])] = [
                num(row[5]),
                num(row[6]),
                modal,
            ]
    return output


def save_days(by, days_dir=DAYS_DIR):
    os.makedirs(days_dir, exist_ok=True)
    changed_dates = 0

    for iso_date, rows in sorted(by.items()):
        path = os.path.join(days_dir, f"{iso_date}.csv.gz")
        current = load_day(path) if os.path.exists(path) else {}
        updated = dict(current)
        updated.update(rows)

        if updated == current and os.path.exists(path):
            continue

        with gzip.open(path, "wt", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(
                ["state", "district", "market", "commodity", "variety", "min", "max", "modal"]
            )
            for key_tuple, values in sorted(updated.items()):
                writer.writerow(list(key_tuple) + values)

        changed_dates += 1

    return changed_dates


def write_if_changed(path, content):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as file:
            if file.read() == content:
                return False
    with open(path, "w", encoding="utf-8") as file:
        file.write(content)
    return True


def build(days_dir=DAYS_DIR, out_dir=OUT_DIR, keep=KEEP, force=False):
    files = sorted(glob.glob(os.path.join(days_dir, "*.csv.gz")))[-keep:]
    dates = [os.path.basename(path)[:10] for path in files]
    states = {}

    for index, path in enumerate(files):
        day = load_day(path)
        for (state, district, market, commodity, variety), (
            minimum,
            maximum,
            modal,
        ) in day.items():
            state_data = states.setdefault(state, {"rows": {}, "series": {}})
            state_data["rows"][(district, market, commodity, variety)] = [
                district,
                market,
                commodity,
                variety,
                compact_num(minimum),
                compact_num(maximum),
                compact_num(modal),
                dates[index],
            ]
            state_data["series"].setdefault(
                (district, market, commodity),
                {},
            ).setdefault(index, []).append(modal)

    os.makedirs(out_dir, exist_ok=True)
    index_entries = []
    expected_files = {"index.json"}
    changed = False

    for state, state_data in sorted(states.items()):
        slug = re.sub(r"[^a-z0-9]+", "_", state.lower()).strip("_") or "unknown"
        filename = f"{slug}.json"
        expected_files.add(filename)

        series = {}
        for series_key, values_by_day in state_data["series"].items():
            series["|".join(series_key)] = [
                round(sum(values_by_day[i]) / len(values_by_day[i]))
                if i in values_by_day
                else None
                for i in range(len(dates))
            ]

        payload = json.dumps(
            {
                "dates": dates,
                "rows": list(state_data["rows"].values()),
                "s": series,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if write_if_changed(os.path.join(out_dir, filename), payload):
            changed = True

        index_entries.append({"name": state, "file": filename})

    for existing_path in glob.glob(os.path.join(out_dir, "*.json")):
        if os.path.basename(existing_path) not in expected_files:
            os.remove(existing_path)
            changed = True

    index_path = os.path.join(out_dir, "index.json")
    if changed or force or not os.path.exists(index_path):
        index_payload = json.dumps(
            {
                "states": index_entries,
                "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "days": len(dates),
            }
        )
        with open(index_path, "w", encoding="utf-8") as file:
            file.write(index_payload)

    print(f"built {len(index_entries)} states, {len(dates)} days (changed={changed})", flush=True)
    return changed


def main():
    skip_fetch = os.getenv("SKIP_FETCH") == "1"
    backfill_days = int(os.getenv("BACKFILL_DAYS", "0") or "0")
    backfill_only = os.getenv("BACKFILL_ONLY") == "1"
    backfill_state = os.getenv("BACKFILL_STATE", "").strip()
    backfill_overwrite = os.getenv("BACKFILL_OVERWRITE") == "1"
    force_build = os.getenv("FORCE_REBUILD") == "1"

    changed_dates = 0

    if not skip_fetch:
        key = os.getenv("DATA_GOV_API_KEY")
        if not key:
            sys.exit("DATA_GOV_API_KEY secret set nahi hai")

        session = create_session()
        combined = {}
        failed_pages = 0

        if backfill_days > 0:
            hist_by, hist_failed = fetch_historical(
                session,
                key,
                backfill_days,
                state_filter=backfill_state,
                overwrite=backfill_overwrite,
            )
            merge_buckets(combined, hist_by)
            failed_pages += hist_failed

        if not backfill_only:
            daily_by, daily_failed = fetch_paginated(
                session,
                DAILY_URL,
                key,
                label="daily",
            )
            merge_buckets(combined, daily_by)
            failed_pages += daily_failed

        row_count = sum(len(rows) for rows in combined.values())
        print("rows:", row_count, "failed_pages:", failed_pages, flush=True)

        if row_count == 0:
            if failed_pages > 0:
                sys.exit("API fetch failed and returned 0 rows")
            print(
                "API returned 0 records; retaining existing data and index.json",
                flush=True,
            )
            if not os.path.exists(os.path.join(OUT_DIR, "index.json")):
                build(force=True)
            return

        changed_dates = save_days(combined)
        print("changed_dates:", changed_dates, flush=True)

    build(force=force_build or changed_dates > 0)


if __name__ == "__main__":
    main()
