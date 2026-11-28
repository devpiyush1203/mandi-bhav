"""data.gov.in se mandi bhav lata hai -> data/days/<date>.csv.gz me jodta hai -> docs/data/*.json banata hai."""
import os, sys, gzip, csv, json, re, glob, time, shutil, subprocess
from datetime import datetime
from urllib.parse import urlencode
import requests

URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
PAGE = int(os.getenv("FETCH_LIMIT", "100"))
KEEP = int(os.getenv("KEEP_DAYS", "120"))
DAYS_DIR, OUT_DIR = "data/days", "docs/data"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
       "Accept": "application/json"}

def num(x):
    try: return float(x)
    except Exception: return None

def page(key, off):
    params = {"api-key": key, "format": "json", "limit": PAGE, "offset": off}
    for t in range(4):
        try:
            r = requests.get(URL, params=params, headers=HDR, timeout=(10, 40))
            r.raise_for_status(); return r.json()
        except Exception as e:
            print("requests fail", off, str(e)[:100], flush=True)
        try:
            out = subprocess.run([shutil.which("curl"), "-s", "-m", "60", URL + "?" + urlencode(params)],
                                 capture_output=True, text=True, timeout=75)
            return json.loads(out.stdout)
        except Exception as e:
            print("curl fail", str(e)[:100], flush=True)
        time.sleep(3 * (t + 1))
    return None

def fetch_all(key):
    by, off, bad = {}, 0, 0
    while True:
        j = page(key, off)
        if j is None:
            bad += 1
            if bad >= 3: break
            off += PAGE; continue
        bad = 0
        recs = j.get("records", [])
        if not recs: break
        for x in recs:
            try: d = datetime.strptime(x["arrival_date"], "%d/%m/%Y").date().isoformat()
            except Exception: continue
            m = num(x.get("modal_price"))
            if m is None: continue
            k = (x["state"], x["district"], x["market"], x["commodity"], x.get("variety", ""))
            by.setdefault(d, {})[k] = [num(x.get("min_price")), num(x.get("max_price")), m]
        off += PAGE
        print(f"fetched {off} / {j.get('total')}", flush=True)
        if off >= int(j.get("total") or 0): break
    return by

def load_day(path):
    out = {}
    with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
        rd = csv.reader(f); next(rd, None)
        for r in rd: out[tuple(r[:5])] = [num(r[5]), num(r[6]), num(r[7])]
    return out

def save_days(by):
    os.makedirs(DAYS_DIR, exist_ok=True)
    for d, rows in by.items():
        p = f"{DAYS_DIR}/{d}.csv.gz"
        cur = load_day(p) if os.path.exists(p) else {}
        cur.update(rows)
        with gzip.open(p, "wt", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["state", "district", "market", "commodity", "variety", "min", "max", "modal"])
            for k, v in sorted(cur.items()): w.writerow(list(k) + v)

def build():
    files = sorted(glob.glob(f"{DAYS_DIR}/*.csv.gz"))[-KEEP:]
    dates = [os.path.basename(f)[:10] for f in files]
    st = {}
    for i, f in enumerate(files):
        for (s, di, mk, co, va), (mn, mx, md) in load_day(f).items():
            S = st.setdefault(s, {"rows": {}, "ser": {}})
            S["rows"][(di, mk, co, va)] = [di, mk, co, va, mn, mx, md, dates[i]]
            S["ser"].setdefault((di, mk, co), {}).setdefault(i, []).append(md)
    os.makedirs(OUT_DIR, exist_ok=True)
    idx = []
    for s, S in sorted(st.items()):
        slug = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
        ser = {"|".join(k): [round(sum(v[i]) / len(v[i])) if i in v else None for i in range(len(dates))] for k, v in S["ser"].items()}
        with open(f"{OUT_DIR}/{slug}.json", "w", encoding="utf-8") as f:
            json.dump({"dates": dates, "rows": list(S["rows"].values()), "s": ser}, f, ensure_ascii=False, separators=(",", ":"))
        idx.append({"name": s, "file": slug + ".json"})
    with open(f"{OUT_DIR}/index.json", "w", encoding="utf-8") as f:
        json.dump({"states": idx, "updated": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "days": len(dates)}, f)
    print("built", len(idx), "states,", len(dates), "days")

if __name__ == "__main__":
    if os.getenv("SKIP_FETCH") != "1":
        key = os.getenv("DATA_GOV_API_KEY")
        if not key: sys.exit("DATA_GOV_API_KEY secret set nahi hai")
        by = fetch_all(key)
        n = sum(len(v) for v in by.values()); print("rows:", n)
        if n == 0: sys.exit("koi data nahi aaya")
        save_days(by)
    build()
