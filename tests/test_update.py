import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from scripts import update


class TestUpdatePipeline(unittest.TestCase):
    def test_parse_record_daily_and_historical_schemas(self):
        daily = {
            "state": "Madhya Pradesh",
            "district": "Sehore",
            "market": "Bherunda (Nasrullaganj) APMC",
            "commodity": "Paddy(Common)",
            "variety": "Paddy",
            "arrival_date": "28/11/2026",
            "min_price": "2000",
            "max_price": "2001",
            "modal_price": "2001",
        }
        parsed_daily = update.parse_record(daily)
        self.assertEqual(
            parsed_daily,
            (
                "2026-11-28",
                ("Madhya Pradesh", "Sehore", "Bherunda (Nasrullaganj) APMC", "Paddy(Common)", "Paddy"),
                [2000.0, 2001.0, 2001.0],
            ),
        )

        historical = {
            "State": "Madhya Pradesh",
            "District": "Bhopal",
            "Market": "Bhopal|APMC",
            "Commodity": "Tomato",
            "Variety": "Desi",
            "Arrival_Date": "2026-11-27",
            "Min_Price": "1200",
            "Max_Price": "1800",
            "Modal_Price": "1500",
        }
        parsed_hist = update.parse_record(historical)
        self.assertEqual(
            parsed_hist,
            (
                "2026-11-27",
                ("Madhya Pradesh", "Bhopal", "Bhopal/APMC", "Tomato", "Desi"),
                [1200.0, 1800.0, 1500.0],
            ),
        )

    def test_parse_record_rejects_invalid_modal_or_date(self):
        self.assertIsNone(
            update.parse_record(
                {
                    "state": "MP",
                    "district": "Sehore",
                    "market": "Bherunda",
                    "commodity": "Tomato",
                    "arrival_date": "bad-date",
                    "modal_price": "1000",
                }
            )
        )
        self.assertIsNone(
            update.parse_record(
                {
                    "state": "MP",
                    "district": "Sehore",
                    "market": "Bherunda",
                    "commodity": "Tomato",
                    "arrival_date": "28/11/2026",
                    "modal_price": "0",
                }
            )
        )

    def test_save_days_idempotent_and_build_skips_unchanged_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            days_dir = os.path.join(tmp, "days")
            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            # Stale file should be cleaned up by build()
            stale_path = os.path.join(out_dir, "stale_state.json")
            with open(stale_path, "w", encoding="utf-8") as f:
                f.write("{}")

            by = {
                "2026-11-28": {
                    ("Madhya Pradesh", "Sehore", "Bherunda APMC", "Wheat", "Lokwan"): [
                        2400.0,
                        2600.0,
                        2500.0,
                    ]
                }
            }
            self.assertEqual(update.save_days(by, days_dir=days_dir), 1)
            # Re-saving identical rows reports 0 changed dates
            self.assertEqual(update.save_days(by, days_dir=days_dir), 0)

            self.assertTrue(update.build(days_dir=days_dir, out_dir=out_dir, keep=120))
            self.assertFalse(os.path.exists(stale_path))

            mp_path = os.path.join(out_dir, "madhya_pradesh.json")
            self.assertTrue(os.path.exists(mp_path))
            with open(mp_path, encoding="utf-8") as f:
                mp_data = json.load(f)
            self.assertEqual(mp_data["dates"], ["2026-11-28"])
            self.assertEqual(
                mp_data["rows"],
                [["Sehore", "Bherunda APMC", "Wheat", "Lokwan", 2400, 2600, 2500, "2026-11-28"]],
            )
            self.assertEqual(mp_data["s"], {"Sehore|Bherunda APMC|Wheat": [2500]})

            # Second build with identical inputs should report changed=False and keep index.json timestamp
            idx_path = os.path.join(out_dir, "index.json")
            with open(idx_path, encoding="utf-8") as f:
                idx_before = f.read()
            self.assertFalse(update.build(days_dir=days_dir, out_dir=out_dir, keep=120))
            with open(idx_path, encoding="utf-8") as f:
                idx_after = f.read()
            self.assertEqual(idx_before, idx_after)

    def test_fetch_historical_detects_schema_and_format(self):
        session = MagicMock()

        def fake_get(url, params=None, headers=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            if params.get("limit") == 1:
                resp.json.return_value = {
                    "records": [
                        {
                            "State": "Madhya Pradesh",
                            "District": "Bhopal",
                            "Market": "Bhopal APMC",
                            "Commodity": "Tomato",
                            "Variety": "Desi",
                            "Arrival_Date": "2026-11-28",
                            "Min_Price": "1200",
                            "Max_Price": "1600",
                            "Modal_Price": "1400",
                        }
                    ],
                    "total": 1,
                }
            elif params.get("filters[Arrival_Date]"):
                resp.json.return_value = {
                    "records": [
                        {
                            "State": "Madhya Pradesh",
                            "District": "Bhopal",
                            "Market": "Bhopal APMC",
                            "Commodity": "Tomato",
                            "Variety": "Desi",
                            "Arrival_Date": params["filters[Arrival_Date]"],
                            "Min_Price": "1200",
                            "Max_Price": "1600",
                            "Modal_Price": "1400",
                        }
                    ],
                    "total": 1,
                }
            else:
                resp.json.return_value = {"records": [], "total": 0}
            return resp

        session.get.side_effect = fake_get
        with tempfile.TemporaryDirectory() as tmp:
            by, failed = update.fetch_historical(
                session,
                key="dummy",
                days=2,
                state_filter="Madhya Pradesh",
                days_dir=tmp,
            )
            self.assertEqual(failed, 0)
            self.assertEqual(len(by), 2)

    def test_main_exits_nonzero_on_api_failure(self):
        with patch.dict(os.environ, {"DATA_GOV_API_KEY": "k", "BACKFILL_DAYS": "0"}, clear=False):
            with patch("scripts.update.create_session") as mk_sess:
                sess = MagicMock()
                sess.get.side_effect = RuntimeError("network down")
                mk_sess.return_value = sess
                with self.assertRaises(SystemExit) as ctx:
                    update.main()
                self.assertIn("failed", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
