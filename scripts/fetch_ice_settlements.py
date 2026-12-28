"""Fetch and snapshot ICE Clear Credit (ICC) single-name CDS EOD settlement prices.

Usage:
    python scripts/fetch_ice_settlements.py
    python scripts/fetch_ice_settlements.py --out-dir data/ice_settlements --tag 2026-12-22
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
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


def _write_parquet_atomic(df: pd.DataFrame, out_path: Path) -> None:
    """Write DataFrame atomically to Parquet with zstd compression (snappy fallback)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".parquet.tmp")
    try:
        df.to_parquet(tmp_path, index=False, compression="zstd")
    except Exception:
        df.to_parquet(tmp_path, index=False, compression="snappy")
    os.replace(tmp_path, out_path)


def _records_to_parsed_rows(records: list[dict]) -> tuple[list[dict], dict]:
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
    stats = {
        "unparsed_instrument_names": unparsed,
        "currency_counts": dict(ccy_counts.most_common()),
        "seniority_counts": dict(sen_counts.most_common()),
        "coupon_bps_counts": dict(cpn_counts.most_common()),
        "maturity_date_counts": dict(mat_counts.most_common()),
    }
    return parsed_rows, stats


def update_ice_archive(
    new_rows_df: pd.DataFrame,
    archive_path: Path,
    seed_dirs: list[Path] | None = None,
) -> pd.DataFrame:
    """Merge existing rolling Parquet archive, seed CSV snapshots, and new rows atomically."""
    frames: list[pd.DataFrame] = []
    if archive_path.exists():
        try:
            frames.append(pd.read_parquet(archive_path))
        except Exception as exc:
            print(f"[warn] Could not read existing ICE archive {archive_path}: {exc}", file=sys.stderr)

    seen_csvs: set[Path] = set()
    for sdir in seed_dirs or []:
        if not sdir.exists():
            continue
        for csv_p in sorted(sdir.glob("icc_single_names_*.csv")):
            resolved = csv_p.resolve()
            if resolved in seen_csvs:
                continue
            seen_csvs.add(resolved)
            try:
                frames.append(pd.read_csv(csv_p))
            except Exception as exc:
                print(f"[warn] Could not read ICE seed CSV {csv_p}: {exc}", file=sys.stderr)

    if new_rows_df is not None and not new_rows_df.empty:
        frames.append(new_rows_df)

    if not frames:
        return pd.DataFrame(columns=CSV_COLUMNS)

    combined = pd.concat(frames, ignore_index=True)
    for col in CSV_COLUMNS:
        if col not in combined.columns:
            combined[col] = ""
    combined = combined[CSV_COLUMNS].copy()
    combined["clearing_date"] = combined["clearing_date"].fillna("").astype(str).str.strip()
    combined["instrument_name"] = combined["instrument_name"].fillna("").astype(str).str.strip()
    combined["name"] = combined["name"].fillna("").astype(str).str.strip()
    combined["eod_price"] = pd.to_numeric(combined["eod_price"], errors="coerce")
    combined["coupon_bps"] = pd.to_numeric(combined["coupon_bps"], errors="coerce")

    combined = combined[
        (combined["clearing_date"] != "")
        & (combined["instrument_name"] != "")
        & combined["eod_price"].notna()
    ].copy()
    combined = (
        combined.sort_values(["clearing_date", "instrument_name"], kind="mergesort")
        .drop_duplicates(subset=["clearing_date", "instrument_name"], keep="last")
        .reset_index(drop=True)
    )
    _write_parquet_atomic(combined, archive_path)
    return combined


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

    parsed_rows, stats = _records_to_parsed_rows(records)

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(parsed_rows)

    summary = {
        "fetched_at_utc": fetched_at,
        "instrument_count": len(records),
        "unique_entity_count": len(unique_entities),
        "clearing_date_counts": clearing_counts,
        **stats,
        "sample_rows": parsed_rows[:5],
    }
    return json_path, csv_path, summary


def _resolve_snapshot_tag(records: list[dict], explicit_tag: str | None) -> str:
    if explicit_tag:
        return explicit_tag
    iso_dates = [
        str(r.get("clearingDate") or "").strip()
        for r in records
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("clearingDate") or "").strip())
    ]
    if iso_dates:
        return max(iso_dates)
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Snapshot ICE Clear Credit single-name CDS EOD settlement prices.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for JSON and CSV snapshots.")
    parser.add_argument(
        "--seed-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Optional directory containing existing icc_single_names_*.csv snapshots to seed the rolling archive.",
    )
    parser.add_argument(
        "--archive-parquet",
        type=Path,
        default=None,
        help="Optional rolling Parquet archive path to merge and update atomically.",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default=None,
        help="Date/label suffix for snapshot filenames (default: max clearingDate in snapshot, else today UTC).",
    )
    parser.add_argument("--timeout", type=int, default=30, help="HTTP request timeout in seconds.")
    parser.add_argument(
        "--soft-fail",
        action="store_true",
        help="Log a warning and exit 0 if fetching from ICE fails (useful in CI).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        records = fetch_records(timeout=args.timeout)
    except Exception as exc:
        if args.soft_fail:
            print(f"[warn] ICE settlement fetch failed (soft-fail): {exc}", file=sys.stderr)
            if args.archive_parquet is not None and not args.archive_parquet.exists():
                seed_dirs = [d for d in (args.seed_dir, args.out_dir) if d is not None]
                seeded = update_ice_archive(pd.DataFrame(columns=CSV_COLUMNS), args.archive_parquet, seed_dirs=seed_dirs)
                if not seeded.empty:
                    print(
                        f"[warn] Seeded ICE archive from local snapshots: {len(seeded):,} rows -> {args.archive_parquet}",
                        file=sys.stderr,
                    )
            return 0
        raise

    tag = _resolve_snapshot_tag(records, args.tag)
    json_path, csv_path, summary = save_snapshot(records, out_dir=args.out_dir, tag=tag)
    print(f"Saved JSON: {json_path} ({json_path.stat().st_size:,} bytes)")
    print(f"Saved CSV:  {csv_path} ({csv_path.stat().st_size:,} bytes)")

    if args.archive_parquet is not None:
        parsed_rows, _ = _records_to_parsed_rows(records)
        new_df = pd.DataFrame(parsed_rows)
        seed_dirs = [d for d in (args.seed_dir, args.out_dir) if d is not None]
        arch_df = update_ice_archive(new_df, args.archive_parquet, seed_dirs=seed_dirs)
        n_dates = int(arch_df["clearing_date"].nunique()) if not arch_df.empty else 0
        arch_kb = args.archive_parquet.stat().st_size / 1024.0 if args.archive_parquet.exists() else 0.0
        print(
            f"Updated ICE archive: {len(arch_df):,} rows across {n_dates} clearing date(s) "
            f"-> {args.archive_parquet} ({arch_kb:,.1f} KB)"
        )
        summary["archive_rows"] = int(len(arch_df))
        summary["archive_clearing_dates"] = n_dates

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
