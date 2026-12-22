"""Fetch and snapshot ICE Clear Credit (ICC) single-name CDS EOD settlement prices.

Usage:
    python scripts/fetch_ice_settlements.py
    python scripts/fetch_ice_settlements.py --out-dir data/ice_settlements --tag 2026-12-22
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

SOURCE_URL = "https://www.ice.com/api/cds-settlement-prices/icc-single-names"
PAGE_URL = "https://www.ice.com/cds-settlement-prices/icc/single-name-instruments"
DEFAULT_OUT_DIR = Path("data/ice_settlements")
REQUIRED_KEYS = {"clearingDate", "name", "instrumentName", "eodPrice"}
CSV_COLUMNS = [
    "clearing_date",
    "name",
    "instrument_name",
    "eod_price",
    "ticker",
    "seniority",
    "currency",
    "doc_clause",
    "coupon_bps",
    "maturity_date",
]


def parse_instrument_name(instrument_name: str) -> dict[str, str]:
    """Defensively parse `TICKER.SENIORITY.CURRENCY.DOC_CLAUSE.COUPON_BPS.MATURITY_DATE`."""
    parts = [p.strip() for p in instrument_name.strip().split(".")]
    if len(parts) == 6:
        return {
            "ticker": parts[0],
            "seniority": parts[1],
            "currency": parts[2],
            "doc_clause": parts[3],
            "coupon_bps": parts[4],
            "maturity_date": parts[5],
        }
    return {
        "ticker": "",
        "seniority": "",
        "currency": "",
        "doc_clause": "",
        "coupon_bps": "",
        "maturity_date": "",
    }


def _to_float_or_str(val: object) -> float | str:
    if val is None or val == "":
        return ""
    try:
        return float(val)
    except (TypeError, ValueError):
        return str(val).strip()


def fetch_records(timeout: int = 30) -> list[dict]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Referer": PAGE_URL,
    }
    resp = requests.get(SOURCE_URL, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data:
        raise RuntimeError(f"Expected non-empty JSON list from {SOURCE_URL}, got {type(data).__name__}.")
    for i, item in enumerate(data[:20]):
        if not isinstance(item, dict) or not REQUIRED_KEYS.issubset(item.keys()):
            raise RuntimeError(
                f"Unexpected record schema at index {i}: keys={sorted(item.keys()) if isinstance(item, dict) else type(item).__name__}"
            )
    return data


def save_snapshot(records: list[dict], out_dir: Path, tag: str) -> tuple[Path, Path, dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    clearing_counts = dict(sorted(Counter(str(r.get("clearingDate") or "").strip() for r in records).items()))
    unique_entities = sorted({str(r.get("name") or "").strip() for r in records if str(r.get("name") or "").strip()})

    metadata = {
        "fetched_at_utc": fetched_at,
        "source_url": SOURCE_URL,
        "page_url": PAGE_URL,
        "clearing_dates": list(clearing_counts.keys()),
        "clearing_date_counts": clearing_counts,
        "instrument_count": len(records),
        "unique_entity_count": len(unique_entities),
        "records": records,
    }

    json_path = out_dir / f"icc_single_names_{tag}.json"
    csv_path = out_dir / f"icc_single_names_{tag}.csv"

    json_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    parsed_rows = []
    unparsed = 0
    ccy_counts: Counter[str] = Counter()
    sen_counts: Counter[str] = Counter()
    cpn_counts: Counter[str] = Counter()
    mat_counts: Counter[str] = Counter()

    for r in records:
        inst = str(r.get("instrumentName") or "").strip()
        parsed = parse_instrument_name(inst)
        if not parsed["ticker"]:
            unparsed += 1
        else:
            ccy_counts[parsed["currency"]] += 1
            sen_counts[parsed["seniority"]] += 1
            cpn_counts[parsed["coupon_bps"]] += 1
            mat_counts[parsed["maturity_date"]] += 1
        parsed_rows.append(
            {
                "clearing_date": str(r.get("clearingDate") or "").strip(),
                "name": str(r.get("name") or "").strip(),
                "instrument_name": inst,
                "eod_price": _to_float_or_str(r.get("eodPrice")),
                **parsed,
            }
        )

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(parsed_rows)

    summary = {
        "fetched_at_utc": fetched_at,
        "instrument_count": len(records),
        "unique_entity_count": len(unique_entities),
        "clearing_date_counts": clearing_counts,
        "unparsed_instrument_names": unparsed,
        "currency_counts": dict(ccy_counts.most_common()),
        "seniority_counts": dict(sen_counts.most_common()),
        "coupon_bps_counts": dict(cpn_counts.most_common()),
        "maturity_date_counts": dict(mat_counts.most_common()),
        "sample_rows": parsed_rows[:5],
    }
    return json_path, csv_path, summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Snapshot ICE Clear Credit single-name CDS EOD settlement prices.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for JSON and CSV snapshots.")
    parser.add_argument(
        "--tag",
        type=str,
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Date/label suffix for snapshot filenames (default: today UTC YYYY-MM-DD).",
    )
    parser.add_argument("--timeout", type=int, default=30, help="HTTP request timeout in seconds.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    records = fetch_records(timeout=args.timeout)
    json_path, csv_path, summary = save_snapshot(records, out_dir=args.out_dir, tag=args.tag)
    print(f"Saved JSON: {json_path} ({json_path.stat().st_size:,} bytes)")
    print(f"Saved CSV:  {csv_path} ({csv_path.stat().st_size:,} bytes)")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
