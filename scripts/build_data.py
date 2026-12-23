"""Download, parse, and export DTCC SEC Cumulative CDS Reports for the static dashboard."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
import zipfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_FMT = (
    "https://pddata.dtcc.com/ppd/api/report/cumulative/sec/"
    "SEC_CUMULATIVE_CREDITS_{y:04d}_{m:02d}_{d:02d}.zip"
)
SLICE_API_FMT = (
    "https://pddata.dtcc.com/ppd/api/report/intraday/sec/"
    "SEC_SLICE_CREDITS_{y:04d}_{m:02d}_{d:02d}_{seq}.zip"
)
DATE_RE = re.compile(r"(\d{4})[_-](\d{2})[_-](\d{2})")

# Canonical Core AI watchlist: label -> (regex, trades_wide_of_coupon)
AI_WATCHLIST: dict[str, tuple[str, bool]] = {
    "Oracle": (r"\bORACLE\b|6EC42L", True),
    "CoreWeave": (r"COREWEAVE", True),
    "Meta": (r"\bMETA PLATFORMS\b", True),
    "Amazon": (r"\bAMAZON\b", False),
    "Alphabet": (r"\bALPHABET\b|\bGOOGLE\b", False),
    "Microsoft": (r"\bMICROSOFT\b", False),
    "Equinix": (r"\bEQUINIX\b", False),
    "Digital Realty": (r"DIGITAL REALTY", False),
    "Vistra": (r"\bVISTRA\b", True),
    "Constellation": (r"CONSTELLATION ENERGY", False),
}

INDEX_EXCLUDE_RE = re.compile(
    r"\b(?:CDX|ITRAXX|CMBX|MCDX|ABX|LCDX|SOVX|MBX|TRX|PRIMEX|BASKET|INDEX|TRANCHE|BESPOKE|DDTL|DELAYED\s+TL|TERM\s+LOAN|TL\s+B|TLB)\b",
    re.I,
)

CDS_SN_FISN_RE = re.compile(
    r"(?=.*\bCDS\b)(?=.*\bSN\b)(?!.*\b(?:TRTN|BASKET|BSKT|IDX|INDEX|OTHR|OTH|NSTD|LN)\b)",
    re.I,
)
SUB_FISN_RE = re.compile(r"\b(?:SUB|JR|MZ)\b", re.I)

BOND_GARBAGE_RE = re.compile(
    r"^(?:NO NAME OBTAINABLE|BASKET|BD|NT|BOND\b.*|NOTES?|LOAN|TRANCHE|INDEX|GOVT|TREASURY|"
    r"(?:SR|SUB|JR|GTD|1ST|2ND|3RD|GLOBAL|SHORT TERM|MEDIUM TERM|FIXED|FLTG|VAR|CONV|SECD|UNSECD|MTN|CALL|PUT|BORROWER|REGS)\b.*|"
    r"(?:USD|EUR|GBP|JPY|CHF|CAD|AUD|US\$)\s+[\d.,]+.*|"
    r"[A-Z]{2}[A-Z0-9]{9}\d|[0-9A-Z]{9}|[A-Z0-9]{6})$",
    re.I,
)
PLACEHOLDER_ID_RE = re.compile(r"^XS(?:SNR|SUB|NO)REFOBL", re.I)
DUMMY_PACKAGE_PRICES = {"0.000005", "0.000001", "9.9999999999"}

ARCHIVE_RAW_COLS = [
    "asset_name",
    "upi_underlier",
    "underlier_id",
    "ref_entity",
    "product_name",
    "is_sub",
    "dissem_id",
    "orig_id",
    "action",
    "event_type",
    "event_ts",
    "exec_ts",
    "exp_dt",
    "eff_dt",
    "notional_raw",
    "notional_ccy",
    "coupon_bps",
    "price",
    "price_unit",
    "spread_raw",
    "spread_unit",
    "other_pmt",
    "other_pmt_type",
    "other_pmt_ccy",
    "upi",
    "report_date",
]

RAW_EXTRA_PREFIX = "raw__"
CORE_NATIVE_CSV_COLS_LOWER = {
    "execution timestamp",
    "event timestamp",
    "action type",
    "event type",
    "fixed rate-leg 1",
    "notional amount-leg 1",
    "notional currency-leg 1",
    "other payment amount",
    "other payment type",
    "other payment currency",
    "spread-leg 1",
    "spread notation-leg 1",
    "spread unit of measure-leg 1",
    "price",
    "price unit of measure",
    "price notation",
    "expiration date",
    "underlying asset name",
    "upi underlier name",
    "underlier id-leg 1",
    "upi reference entity",
    "product name",
    "unique product identifier",
    "dissemination identifier",
    "original dissemination identifier",
}

TENOR_ORDER = ["6M", "1Y", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y", ">10Y"]
SOURCE_ORDER = [
    "direct_bps",
    "direct_spread",
    "clean_price",
    "ufro_signed",
    "ufro_unambiguous",
    "ufro_anchored",
    "ufro_prior",
    "ufro_capped_verified",
    "ufro_ambiguous",
    "low_confidence_capped",
    "ufro_capped_block_outlier",
    "ufro_capped_unanchored",
    "bilateral_action",
    "chum_bucket",
]
FLAGGED_NULL_SPREAD_SOURCES = {"bilateral_action", "chum_bucket"}
DEFAULT_ICE_DIR = Path("data/ice_settlements")

UNDERLIER_COLS = [
    "Underlying Asset Name",
    "UPI Underlier Name",
    "Underlier ID-Leg 1",
    "UPI Reference Entity",
    "Product name",
]

BPS_UNIT_RE = re.compile(r"^(?:4|BASIS|BASP|BPS)$|BASIS|BASP|BPS", re.I)
PCT_UNIT_RE = re.compile(r"^(?:2|PRCT|PERCENT|PCT|PRICE|CLEAN)$|PRCT|PERCENT|PCT|PRICE|CLEAN", re.I)
DEC_UNIT_RE = re.compile(r"^(?:3|DECM|DECIMAL)$", re.I)
MONETARY_UNIT_RE = re.compile(r"^(?:1|MONE|MONETARY)$|MONE|MONETARY|USD|EUR|GBP|JPY|CHF|CURR", re.I)

SEC_SINGLE_NAME_CAP_USD = 5_000_000.0
DEFAULT_FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "JPY": 0.0064,
    "CHF": 1.15,
    "CAD": 0.72,
    "AUD": 0.65,
    "NZD": 0.59,
    "SEK": 0.095,
    "NOK": 0.092,
    "DKK": 0.145,
    "HKD": 0.128,
    "SGD": 0.74,
    "KRW": 0.00072,
    "TWD": 0.031,
    "CNY": 0.138,
    "CNH": 0.138,
    "INR": 0.0118,
    "IDR": 0.000062,
    "MXN": 0.050,
    "BRL": 0.17,
    "ZAR": 0.055,
    "TRY": 0.028,
    "PLN": 0.25,
    "CZK": 0.043,
    "HUF": 0.0027,
    "ILS": 0.27,
    "THB": 0.029,
    "MYR": 0.225,
    "PHP": 0.017,
    "CLP": 0.00105,
    "COP": 0.00024,
    "PEN": 0.27,
    "SAR": 0.2667,
    "AED": 0.2723,
    "ARS": 0.00095,
}
STANDARD_INST_CLIP_BY_CCY: dict[str, tuple[float, str]] = {
    "USD": (5_000_000.0, "usd_5m_clip"),
    "EUR": (5_000_000.0, "eur_5m_clip"),
    "GBP": (5_000_000.0, "gbp_5m_clip"),
    "CHF": (5_000_000.0, "chf_5m_clip"),
    "CAD": (5_000_000.0, "cad_5m_clip"),
    "AUD": (5_000_000.0, "aud_5m_clip"),
    "JPY": (1_000_000_000.0, "jpy_1b_clip"),
}


def fetch_spot_fx_rates_to_usd(
    cache_dir: Path | None = None,
    allow_network: bool = True,
) -> tuple[dict[str, float], str, str | None]:
    """Return (rates_to_usd, source, as_of_iso), caching live spot FX for 24h."""
    merged: dict[str, float] = dict(DEFAULT_FX_TO_USD)
    cache_path = (cache_dir / "fx_rates.json") if cache_dir is not None else None

    if cache_path is not None and cache_path.exists():
        try:
            age_sec = time.time() - cache_path.stat().st_mtime
            if age_sec < 86_400:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                rates = cached.get("rates_to_usd") or {}
                for k, v in rates.items():
                    fv = float(v)
                    if np.isfinite(fv) and fv > 0:
                        merged[str(k).upper()] = fv
                merged["USD"] = 1.0
                return merged, "cached_spot", cached.get("as_of")
        except Exception:
            pass

    if allow_network:
        endpoints = (
            "https://open.er-api.com/v6/latest/USD",
            "https://api.frankfurter.app/latest?from=USD",
        )
        for url in endpoints:
            try:
                resp = requests.get(url, timeout=(5, 10))
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                raw_rates = payload.get("rates")
                if not isinstance(raw_rates, dict) or not raw_rates:
                    continue
                live: dict[str, float] = {"USD": 1.0}
                for ccy, per_usd in raw_rates.items():
                    try:
                        val = float(per_usd)
                    except (TypeError, ValueError):
                        continue
                    if np.isfinite(val) and val > 0:
                        live[str(ccy).upper()] = 1.0 / val
                if len(live) > 5:
                    merged.update(live)
                    as_of = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    if cache_path is not None:
                        try:
                            cache_path.parent.mkdir(parents=True, exist_ok=True)
                            tmp = cache_path.with_suffix(".json.tmp")
                            tmp.write_text(
                                json.dumps(
                                    {"as_of": as_of, "source": url, "rates_to_usd": live},
                                    separators=(",", ":"),
                                ),
                                encoding="utf-8",
                            )
                            os.replace(tmp, cache_path)
                        except Exception:
                            pass
                    return merged, "live_spot", as_of
            except Exception:
                continue

    return merged, "static_fallback", None


def compute_notional_usd(
    df: pd.DataFrame,
    spot_fx_to_usd: dict[str, float] | None = None,
) -> tuple[pd.Series, pd.Series, dict[str, float]]:
    """Convert raw notionals to USD using DTCC $5M-cap-implied trade-date FX, then spot/fallback."""
    spot: dict[str, float] = dict(DEFAULT_FX_TO_USD)
    if spot_fx_to_usd:
        for k, v in spot_fx_to_usd.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv) and fv > 0:
                spot[str(k).upper()] = fv
    spot["USD"] = 1.0

    n = len(df)
    if n == 0:
        empty = pd.Series(dtype=float, index=df.index)
        return empty, empty, {}

    notional = pd.to_numeric(df["notional"], errors="coerce").to_numpy(dtype=float)
    ccy_arr = (
        df["notional_ccy"].fillna("").astype(str).str.strip().str.upper().to_numpy(dtype=object)
        if "notional_ccy" in df.columns
        else np.full(n, "USD", dtype=object)
    )
    capped_arr = (
        df["is_capped"].fillna(False).astype(bool).to_numpy(dtype=bool)
        if "is_capped" in df.columns
        else np.zeros(n, dtype=bool)
    )
    if "trade_date" in df.columns:
        td_list = df["trade_date"].tolist()
    elif "exec_ts" in df.columns:
        td_list = pd.to_datetime(df["exec_ts"], utc=True, errors="coerce").dt.date.tolist()
    else:
        td_list = [None] * n

    ord_arr = np.full(n, -1, dtype=np.int64)
    for i, td in enumerate(td_list):
        if td is None or (isinstance(td, float) and np.isnan(td)):
            continue
        if isinstance(td, pd.Timestamp):
            if not pd.isna(td):
                ord_arr[i] = td.date().toordinal()
        elif isinstance(td, datetime):
            ord_arr[i] = td.date().toordinal()
        elif isinstance(td, date):
            ord_arr[i] = td.toordinal()

    # Build DTCC trade-date implied FX curves from non-USD $5M-capped prints
    implied_by_ccy_day: dict[str, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    implied_all_by_ccy: dict[str, list[float]] = defaultdict(list)
    for i in range(n):
        if not capped_arr[i]:
            continue
        ccy = str(ccy_arr[i])
        val = notional[i]
        if ccy in ("", "USD") or not np.isfinite(val) or val <= 0:
            continue
        implied = SEC_SINGLE_NAME_CAP_USD / val
        if not np.isfinite(implied) or implied <= 0:
            continue
        ref = spot.get(ccy)
        if ref is not None and not (0.33 * ref <= implied <= 3.0 * ref):
            continue
        implied_all_by_ccy[ccy].append(implied)
        if ord_arr[i] >= 0:
            implied_by_ccy_day[ccy][int(ord_arr[i])].append(implied)

    dtcc_curves: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for ccy, day_map in implied_by_ccy_day.items():
        ords = np.array(sorted(day_map.keys()), dtype=np.int64)
        rates = np.array([float(np.median(day_map[int(o)])) for o in ords], dtype=float)
        dtcc_curves[ccy] = (ords, rates)
    overall_implied = {ccy: float(np.median(vals)) for ccy, vals in implied_all_by_ccy.items() if vals}

    fx_out = np.full(n, np.nan, dtype=float)
    fx_samples: dict[str, list[float]] = defaultdict(list)
    for i in range(n):
        ccy = str(ccy_arr[i])
        if ccy in ("", "USD"):
            fx_out[i] = 1.0
            continue
        rate = np.nan
        curve = dtcc_curves.get(ccy)
        o_i = ord_arr[i]
        if curve is not None and o_i >= 0:
            ords, rates = curve
            pos = int(np.searchsorted(ords, o_i))
            best_dist = 31
            best_r = np.nan
            for cand in (pos - 1, pos):
                if 0 <= cand < len(ords):
                    dist = abs(int(ords[cand]) - int(o_i))
                    if dist <= 30 and dist < best_dist:
                        best_dist = dist
                        best_r = float(rates[cand])
            if np.isfinite(best_r):
                rate = best_r
        if not np.isfinite(rate) and ccy in spot:
            rate = spot[ccy]
        if not np.isfinite(rate) and ccy in overall_implied:
            rate = overall_implied[ccy]
        fx_out[i] = rate
        if np.isfinite(rate) and rate > 0:
            fx_samples[ccy].append(rate)

    notional_usd = np.where(np.isfinite(notional) & np.isfinite(fx_out), notional * fx_out, np.nan)
    eff_fx = {ccy: round(float(np.nanmedian(vals)), 8) for ccy, vals in sorted(fx_samples.items()) if vals}
    if any(str(c) in ("", "USD") for c in ccy_arr):
        eff_fx["USD"] = 1.0
    return (
        pd.Series(notional_usd, index=df.index, dtype=float),
        pd.Series(fx_out, index=df.index, dtype=float),
        eff_fx,
    )


def get_eastern_today() -> date:
    """Return today's date in US Eastern time with a fixed EST fallback."""
    try:
        tz = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        tz = timezone(timedelta(hours=-5))
    return datetime.now(tz).date()


def build_http_session() -> requests.Session:
    """Create a requests Session configured with retry/backoff and browser-like headers."""
    retry = Retry(
        total=4,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/zip,application/octet-stream,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://pddata.dtcc.com/ppd/secdashboard",
        }
    )
    return session


def _extract_valid_zip(zip_path: Path, csv_dir: Path) -> int:
    """Extract CSV members from zip_path into csv_dir; raise BadZipFile if invalid or empty."""
    extracted = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_members = [m for m in zf.namelist() if m.lower().endswith(".csv") and not m.endswith("/")]
        if not csv_members:
            raise zipfile.BadZipFile(f"No CSV entries in {zip_path.name}")
        for member in csv_members:
            target = csv_dir / Path(member).name
            if not target.exists():
                tmp_target = target.with_suffix(".csv.tmp")
                tmp_target.write_bytes(zf.read(member))
                os.replace(tmp_target, target)
            extracted += 1
    return extracted


def _download_single_zip(session: requests.Session, url: str, zip_path: Path) -> tuple[bool, int | str]:
    """Download one ZIP atomically, validating PK header and ZIP integrity."""
    try:
        resp = session.get(url, timeout=(15, 60))
    except requests.RequestException as exc:
        return False, f"request_error:{type(exc).__name__}"

    if resp.status_code != 200:
        return False, resp.status_code
    if not resp.content.startswith(b"PK"):
        return False, "not_zip"

    tmp_zip = zip_path.with_suffix(".zip.tmp")
    tmp_zip.write_bytes(resp.content)
    try:
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            if not any(m.lower().endswith(".csv") for m in zf.namelist()):
                tmp_zip.unlink(missing_ok=True)
                return False, "empty_zip"
    except zipfile.BadZipFile:
        tmp_zip.unlink(missing_ok=True)
        return False, "bad_zip"

    os.replace(tmp_zip, zip_path)
    return True, 200


def _extract_report_date(path: Path) -> str | None:
    """Extract YYYY-MM-DD report date from a DTCC CSV filename or parent directory."""
    for candidate in (path.name, path.parent.name):
        m = DATE_RE.search(candidate)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
            except ValueError:
                continue
    return None


def _normalize_report_date(val: object) -> str | float:
    """Normalize report_date values to ISO YYYY-MM-DD strings or NaN."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return np.nan
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return np.nan
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.isoformat()
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat"}:
        return np.nan
    m = DATE_RE.search(s)
    if not m:
        return np.nan
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return np.nan


def _filter_csvs_by_window(csv_paths: list[Path], days_back: int, today_et: date) -> list[Path]:
    """Keep CSVs inside [today_et - days_back, today_et] when filenames carry YYYY_MM_DD."""
    cutoff = today_et - timedelta(days=days_back)
    selected: list[Path] = []
    for path in sorted(csv_paths):
        m = DATE_RE.search(path.name)
        if m:
            file_dt = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if file_dt < cutoff or file_dt > today_et:
                continue
        selected.append(path)
    return selected


def download_dtcc_reports(cache_dir: Path, days_back: int = 90) -> list[Path]:
    """Download weekday DTCC cumulative CDS ZIPs into cache_dir and return CSV paths in window."""
    zip_dir = cache_dir / "zips"
    csv_dir = cache_dir / "csvs"
    zip_dir.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)

    today_et = get_eastern_today()
    session = build_http_session()
    downloaded = 0
    failed: dict[int | str, int] = {}

    for offset in range(1, days_back + 1):
        dt = today_et - timedelta(days=offset)
        if dt.weekday() >= 5:
            continue

        url = API_FMT.format(y=dt.year, m=dt.month, d=dt.day)
        zip_path = zip_dir / Path(url).name

        need_download = not zip_path.exists()
        if not need_download:
            try:
                _extract_valid_zip(zip_path, csv_dir)
            except zipfile.BadZipFile:
                print(f"[warn] Corrupt cached ZIP {zip_path.name}; deleting and re-downloading.")
                zip_path.unlink(missing_ok=True)
                need_download = True

        if need_download:
            ok, status = _download_single_zip(session, url, zip_path)
            time.sleep(0.2)
            if not ok:
                failed[status] = failed.get(status, 0) + 1
                continue
            downloaded += 1
            try:
                _extract_valid_zip(zip_path, csv_dir)
            except zipfile.BadZipFile:
                print(f"[warn] Newly downloaded ZIP {zip_path.name} failed extraction; removing.")
                zip_path.unlink(missing_ok=True)
                failed["bad_zip"] = failed.get("bad_zip", 0) + 1

    csv_files = _filter_csvs_by_window(list(csv_dir.glob("*.csv")), days_back, today_et)
    print(
        f"DTCC fetch complete: new ZIPs={downloaded}, CSVs in {days_back}d window={len(csv_files)}, "
        f"skipped={failed}"
    )
    return csv_files


def _prune_slice_dirs(cache_dir: Path, max_age_days: int | None = None, today_et: date | None = None) -> None:
    """Remove slice folders superseded by an EOD cumulative ZIP or older than max_age_days."""
    slices_root = cache_dir / "slices"
    zip_dir = cache_dir / "zips"
    if not slices_root.exists():
        return
    cutoff = (today_et - timedelta(days=max_age_days)) if (max_age_days is not None and today_et is not None) else None
    for sub in list(slices_root.iterdir()):
        if not sub.is_dir():
            continue
        m = DATE_RE.search(sub.name)
        if not m:
            continue
        folder_dt = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        cum_zip = zip_dir / f"SEC_CUMULATIVE_CREDITS_{folder_dt:%Y_%m_%d}.zip"
        if cum_zip.exists() or (cutoff is not None and folder_dt < cutoff):
            shutil.rmtree(sub, ignore_errors=True)


def _collect_cached_slices(cache_dir: Path) -> tuple[list[Path], dict]:
    """Prune superseded slice dirs and return cached slice CSV paths + metadata."""
    _prune_slice_dirs(cache_dir)
    slices_root = cache_dir / "slices"
    if not slices_root.exists():
        return [], {"slice_date": None, "slice_count": 0}
    csvs = sorted(slices_root.glob("*/*.csv"))
    latest_date: str | None = None
    for p in csvs:
        m = DATE_RE.search(p.parent.name) or DATE_RE.search(p.name)
        if m:
            iso = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            if latest_date is None or iso > latest_date:
                latest_date = iso
    return csvs, {"slice_date": latest_date, "slice_count": len(csvs)}


def download_dtcc_slices(
    cache_dir: Path,
    today_et: date | None = None,
    max_workers: int = 8,
) -> tuple[list[Path], dict]:
    """Download DTCC SEC intraday slice ZIPs for recent trading days missing cumulative EOD files."""
    today_et = today_et or get_eastern_today()
    _prune_slice_dirs(cache_dir, max_age_days=3, today_et=today_et)

    slices_root = cache_dir / "slices"
    zip_dir = cache_dir / "zips"
    slices_root.mkdir(parents=True, exist_ok=True)
    zip_dir.mkdir(parents=True, exist_ok=True)

    tls = threading.local()

    def _get_session() -> requests.Session:
        sess = getattr(tls, "session", None)
        if sess is None:
            sess = build_http_session()
            tls.session = sess
        return sess

    downloaded = 0
    for offset in (0, 1):
        dt = today_et - timedelta(days=offset)
        if dt.weekday() >= 5:
            continue
        if (zip_dir / f"SEC_CUMULATIVE_CREDITS_{dt:%Y_%m_%d}.zip").exists():
            continue

        slice_day_dir = slices_root / f"{dt:%Y_%m_%d}"
        slice_day_dir.mkdir(parents=True, exist_ok=True)

        cached_seqs: set[int] = set()
        for zp in slice_day_dir.glob(f"SEC_SLICE_CREDITS_{dt:%Y_%m_%d}_*.zip"):
            m = re.search(r"_(\d+)\.zip$", zp.name, re.I)
            if not m:
                continue
            try:
                _extract_valid_zip(zp, slice_day_dir)
                cached_seqs.add(int(m.group(1)))
            except zipfile.BadZipFile:
                zp.unlink(missing_ok=True)

        cached_max = max(cached_seqs, default=0)

        def _fetch_slice(seq: int, day_dir: Path = slice_day_dir, target_dt: date = dt) -> bool:
            zip_path = day_dir / f"SEC_SLICE_CREDITS_{target_dt:%Y_%m_%d}_{seq}.zip"
            if zip_path.exists():
                try:
                    _extract_valid_zip(zip_path, day_dir)
                    return True
                except zipfile.BadZipFile:
                    zip_path.unlink(missing_ok=True)
            url = SLICE_API_FMT.format(y=target_dt.year, m=target_dt.month, d=target_dt.day, seq=seq)
            ok, _status = _download_single_zip(_get_session(), url, zip_path)
            if not ok:
                return False
            try:
                _extract_valid_zip(zip_path, day_dir)
                return True
            except zipfile.BadZipFile:
                zip_path.unlink(missing_ok=True)
                return False

        def _probe_exists(seq: int) -> bool:
            return _fetch_slice(seq) or _fetch_slice(seq + 1)

        probe_start = max(1, cached_max + 1)
        if not _probe_exists(probe_start):
            max_seq = cached_max
        else:
            lo = probe_start
            hi = 4096
            step = 16
            while lo + step <= 4096:
                cand = lo + step
                if _probe_exists(cand):
                    lo = cand
                    step *= 2
                else:
                    hi = cand - 1
                    break
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if _probe_exists(mid):
                    lo = mid
                else:
                    hi = mid - 1
            max_seq = lo

        missing = [
            seq
            for seq in range(1, max_seq + 1)
            if not (slice_day_dir / f"SEC_SLICE_CREDITS_{dt:%Y_%m_%d}_{seq}.zip").exists()
            or not (slice_day_dir / f"SEC_SLICE_CREDITS_{dt:%Y_%m_%d}_{seq}.csv").exists()
        ]
        if missing:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(_fetch_slice, s) for s in missing]
                for fut in as_completed(futures):
                    if fut.result():
                        downloaded += 1

        if not any(slice_day_dir.glob("*.csv")):
            shutil.rmtree(slice_day_dir, ignore_errors=True)

    csvs, slice_meta = _collect_cached_slices(cache_dir)
    print(
        f"DTCC slices complete: new={downloaded}, total_slice_csvs={slice_meta['slice_count']}, "
        f"latest_slice_date={slice_meta['slice_date']}"
    )
    return csvs, slice_meta


def solve_par_spread_vec(
    upfront_pct,
    coupon_bps,
    tenor_yrs,
    r: float = 0.042,
    recovery: float = 0.40,
) -> np.ndarray:
    """Safeguarded damped Newton-Raphson solver: (Clean Upfront %, Coupon bps, Tenor) -> Par Spread (bps).

    Solves g(s) = (s - c) * RPV01(s) - u = 0 with RPV01 = (1 - exp(-k*T)) / k,
    k = r + s / (1 - recovery). Returns NaN when inputs are invalid, infeasible,
    or outside interior bounds (1e-5, 4.99).
    """
    upf = np.asarray(upfront_pct, dtype=float)
    cpn = np.asarray(coupon_bps, dtype=float) / 10_000.0
    t = np.asarray(tenor_yrs, dtype=float)

    valid = np.isfinite(upf) & np.isfinite(cpn) & np.isfinite(t) & (t > 0.25) & (np.abs(upf) < 0.95)
    out = np.full(len(upf), np.nan, dtype=float)
    if not valid.any():
        return out

    u = upf[valid]
    c = cpn[valid]
    tv = t[valid]
    denom = 1.0 - recovery

    lo, hi = 1e-5, 5.0
    s = np.clip(c + u / np.maximum(tv * 0.85, 0.5), 1e-4, 4.5)

    for _ in range(25):
        lam = s / denom
        k = r + lam
        exp_kt = np.exp(-k * tv)
        rpv01 = (1.0 - exp_kt) / k
        drpv01_dk = (k * tv * exp_kt - (1.0 - exp_kt)) / (k * k)
        drpv01_ds = drpv01_dk / denom

        g = (s - c) * rpv01 - u
        dg = rpv01 + (s - c) * drpv01_ds

        step = np.where(np.abs(dg) > 1e-8, g / dg, 0.0)
        max_step = np.maximum(0.5 * s, 0.05)
        step = np.clip(step, -max_step, max_step)
        s = np.clip(s - step, lo, hi)

    lam = s / denom
    k = r + lam
    rpv01 = (1.0 - np.exp(-k * tv)) / k
    residual = np.abs((s - c) * rpv01 - u)

    ok = np.isfinite(s) & (residual <= 1e-4) & (s > lo) & (s < 4.99)
    res = np.full(len(u), np.nan, dtype=float)
    res[ok] = s[ok] * 10_000.0
    out[valid] = res
    return out


def _roll_imm_date(year: int, month: int) -> date:
    """Return standard quarterly IMM date (20th of Mar/Jun/Sep/Dec), rolled forward to Monday on weekends."""
    d = date(year, month, 20)
    if d.weekday() == 5:  # Saturday -> Monday
        return d + timedelta(days=2)
    if d.weekday() == 6:  # Sunday -> Monday
        return d + timedelta(days=1)
    return d


def bucket_tenor(tenor_yrs: pd.Series) -> pd.Series:
    """Map remaining years to full single-name CDS curve pillars using half-year-centered IMM cutoffs."""
    y = pd.to_numeric(tenor_yrs, errors="coerce").to_numpy(dtype=float)
    conds = [
        (y > 0) & (y < 0.75),
        (y >= 0.75) & (y < 1.50),
        (y >= 1.50) & (y < 2.50),
        (y >= 2.50) & (y < 3.50),
        (y >= 3.50) & (y < 4.50),
        (y >= 4.50) & (y < 6.00),
        (y >= 6.00) & (y < 8.50),
        (y >= 8.50) & (y <= 12.00),
        y > 12.00,
    ]
    labels = ["6M", "1Y", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y", ">10Y"]
    return pd.Series(np.select(conds, labels, default="Other"), index=tenor_yrs.index, dtype="object")


def _norm_entity_key(name: str) -> str:
    """Normalize issuer/entity name for cross-source matching (DTCC <-> ICE EOD)."""
    base = re.sub(r"\s*\(Sub\)\s*$", "", str(name or ""), flags=re.I)
    wl = _match_watchlist(base)
    if wl is not None:
        return wl[0].upper()
    s = re.sub(r"[^A-Z0-9]+", " ", base.upper()).strip()
    s = re.sub(
        r"\b(?:INC|INCORPORATED|CORP|CORPORATION|COP|CO|COMPANY|LTD|LIMITED|PLC|LLC|LP|NV|SA|SE|AG|BV|SPA|AB|ASA|GROUP|HOLDINGS|HLDGS|INTL|INTERNATIONAL|THE)\b",
        "",
        s,
    )
    return re.sub(r"\s+", " ", s).strip()


def load_ice_eod_priors(
    ice_dir: Path = DEFAULT_ICE_DIR,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
) -> dict[tuple[str, bool], tuple[float, float, float]]:
    """Load ICE Clear Credit 5Y single-name EOD settlement snapshots as optional anchor priors.

    Returns {(norm_entity_key, is_sub): (par_spread_bps, tenor_yrs, clearing_ts_sec)}.
    """
    if not ice_dir.exists():
        return {}
    csv_paths = sorted(ice_dir.glob("icc_single_names_*.csv"))
    if not csv_paths:
        return {}

    frames: list[pd.DataFrame] = []
    for p in csv_paths:
        try:
            frames.append(pd.read_csv(p))
        except Exception:
            continue
    if not frames:
        return {}

    ice = pd.concat(frames, ignore_index=True)
    needed = {"clearing_date", "name", "eod_price", "coupon_bps", "maturity_date", "seniority"}
    if not needed.issubset(ice.columns):
        return {}

    clr_dt = pd.to_datetime(ice["clearing_date"], utc=True, errors="coerce")
    mat_dt = pd.to_datetime(ice["maturity_date"], utc=True, errors="coerce")
    ten_yrs = (mat_dt - clr_dt).dt.days / 365.25
    eod_px = pd.to_numeric(ice["eod_price"], errors="coerce")
    cpn_bps = pd.to_numeric(ice["coupon_bps"], errors="coerce")
    upf_pct = (100.0 - eod_px) / 100.0
    par_bps = solve_par_spread_vec(
        upf_pct.to_numpy(dtype=float),
        cpn_bps.to_numpy(dtype=float),
        ten_yrs.to_numpy(dtype=float),
        r=risk_free_rate,
        recovery=recovery,
    )

    ice["_par_bps"] = par_bps
    ice["_ten_yrs"] = ten_yrs
    ice["_clr_ts"] = (clr_dt - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
    ice["_key"] = ice["name"].map(lambda v: _norm_entity_key(str(v)) if pd.notna(v) else "")
    ice["_is_sub"] = ice["seniority"].fillna("").astype(str).str.upper().str.startswith("SUB")
    ice["_std_cpn"] = cpn_bps.isin([100.0, 500.0])

    valid = ice[
        (ice["_key"] != "")
        & np.isfinite(ice["_par_bps"])
        & (ice["_par_bps"] > 0.5)
        & (ice["_par_bps"] <= 10_000.0)
        & ice["_clr_ts"].notna()
    ].copy()
    if valid.empty:
        return {}

    priors: dict[tuple[str, bool], tuple[float, float, float]] = {}
    for (ekey, is_sub), grp in valid.groupby(["_key", "_is_sub"], sort=False):
        std_grp = grp[grp["_std_cpn"]]
        use = std_grp if not std_grp.empty else grp
        priors[(str(ekey), bool(is_sub))] = (
            float(np.median(use["_par_bps"].to_numpy(dtype=float))),
            float(np.median(use["_ten_yrs"].to_numpy(dtype=float))),
            float(np.max(use["_clr_ts"].to_numpy(dtype=float))),
        )
    return priors


def compute_isda_accrued_pct(
    trade_dates: pd.Series,
    coupon_bps: np.ndarray,
    effective_dates: pd.Series | None = None,
) -> np.ndarray:
    """Compute ISDA A004 (Act/360) accrued coupon fraction from weekend-rolled prior IMM date to Effective Date."""
    n = len(trade_dates)
    acc_days = np.zeros(n, dtype=float)
    date_cache: dict[date, int] = {}

    eff_list = list(effective_dates) if effective_dates is not None else [None] * n
    for idx, (dt, eff_val) in enumerate(zip(trade_dates, eff_list)):
        ref_dt: date | None = None
        if eff_val is not None and not pd.isna(eff_val):
            if isinstance(eff_val, pd.Timestamp):
                ref_dt = eff_val.date()
            elif isinstance(eff_val, datetime):
                ref_dt = eff_val.date()
            elif isinstance(eff_val, date):
                ref_dt = eff_val
        if ref_dt is None:
            if pd.isna(dt) or not isinstance(dt, date):
                continue
            ref_dt = dt + timedelta(days=1)

        days = date_cache.get(ref_dt)
        if days is None:
            y = ref_dt.year
            imms = (
                _roll_imm_date(y - 1, 12),
                _roll_imm_date(y, 3),
                _roll_imm_date(y, 6),
                _roll_imm_date(y, 9),
                _roll_imm_date(y, 12),
            )
            prev_imm = max(d for d in imms if d <= ref_dt)
            days = max(0, (ref_dt - prev_imm).days)
            date_cache[ref_dt] = days
        acc_days[idx] = float(days)

    cpn = np.asarray(coupon_bps, dtype=float)
    return np.where(np.isfinite(cpn) & (cpn > 0), (cpn / 10_000.0) * (acc_days / 360.0), 0.0)


def _to_numeric_clean(series: pd.Series) -> pd.Series:
    """Convert string series with optional thousands commas to float64."""
    cleaned = series.astype("object").map(lambda v: v.replace(",", "").strip() if isinstance(v, str) else v)
    return pd.to_numeric(cleaned, errors="coerce")


def normalize_coupon_bps(series: pd.Series) -> pd.Series:
    """Normalize CDS fixed coupon into basis points from decimal, percent, or bps inputs."""
    val = _to_numeric_clean(series)
    out = np.where(
        val < 0,
        np.nan,
        np.where(val <= 0.15, val * 10_000.0, np.where(val <= 15.0, val * 100.0, val)),
    )
    return pd.Series(out, index=series.index, dtype=float)


def _clean_entity_string(val: object) -> str | None:
    """Clean raw DTCC entity text and reject generic bond titles, ISINs, and index labels."""
    if not isinstance(val, str):
        return None
    s = val.replace(";", ", ")
    s = re.sub(r"\s+CDS\s+(?:USD|EUR|GBP|JPY|CHF)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -|,;.")
    if len(s) < 2 or s.upper() in {"NAN", "NONE", "N/A", "NA", "OTHER", "NULL"}:
        return None
    if BOND_GARBAGE_RE.match(s) or INDEX_EXCLUDE_RE.search(s):
        return None
    return s


def _extract_id_keys(raw_id: object) -> list[str]:
    """Extract normalized lookup keys (full ID ahead of 6-char RED6/CUSIP6 prefix) from Underlier ID."""
    if not isinstance(raw_id, str):
        return []
    keys: list[str] = []
    for part in raw_id.split(";"):
        p = part.strip().upper()
        if not p or PLACEHOLDER_ID_RE.match(p):
            continue
        keys.append(f"FULL:{p}")
        if re.match(r"^(?:US|CA)[A-Z0-9]{9}\d$", p):
            keys.append(f"PREFIX6:{p[2:8]}")
        elif re.match(r"^[A-Z0-9]{9}$", p):
            keys.append(f"PREFIX6:{p[:6]}")
        elif re.match(r"^[A-Z0-9]{6}$", p):
            keys.append(f"PREFIX6:{p}")
    return keys


def _match_watchlist(text: str) -> tuple[str, bool] | None:
    """Return (canonical_label, wide_default) if text matches AI_WATCHLIST, else None."""
    for label, (pattern, wide_flag) in AI_WATCHLIST.items():
        if re.search(pattern, text, flags=re.IGNORECASE):
            return label, wide_flag
    return None


def clean_issuer_name(primary: str | float | None, blob: str | float | None) -> tuple[str | None, bool, bool]:
    """Resolve canonical issuer name, wide_default flag, and core AI watchlist membership."""
    blob_str = "" if blob is None or (isinstance(blob, float) and np.isnan(blob)) else str(blob)
    if INDEX_EXCLUDE_RE.search(blob_str):
        return None, True, False

    wl = _match_watchlist(blob_str)
    if wl is not None:
        return wl[0], wl[1], True

    name = _clean_entity_string(primary)
    if name is None:
        return None, True, False
    return name, True, False


def _get_col(raw: pd.DataFrame, cols_map: dict[str, str], *names: str) -> pd.Series:
    """Return the first matching column from raw, or an all-NaN Series."""
    for name in names:
        col = cols_map.get(name.lower())
        if col is not None:
            return raw[col]
    return pd.Series(np.nan, index=raw.index, dtype="object")


def _resolve_issuers_two_pass(df: pd.DataFrame) -> pd.DataFrame:
    """Resolve canonical entity names across all rows using direct match + cross-CSV ID lookup."""
    asset = df["asset_name"].fillna("").astype(str)
    upi_name = df["upi_underlier"].fillna("").astype(str)
    uid = df["underlier_id"].fillna("").astype(str)
    ref_ent = df["ref_entity"].fillna("").astype(str)
    prod_name = df["product_name"].fillna("").astype(str)

    blob = asset + " | " + upi_name + " | " + uid + " | " + ref_ent + " | " + prod_name
    not_index = ~blob.str.contains(INDEX_EXCLUDE_RE, na=False)
    df = df[not_index].copy()
    if df.empty:
        return df

    blob = blob[not_index]
    n = len(df)
    issuers: list[str | None] = [None] * n
    wide_defaults = np.ones(n, dtype=bool)
    is_cores = np.zeros(n, dtype=bool)

    asset_clean = [_clean_entity_string(v) for v in df["asset_name"].tolist()]
    upi_clean = [_clean_entity_string(v) for v in df["upi_underlier"].tolist()]
    ref_clean = [_clean_entity_string(v) for v in df["ref_entity"].tolist()]
    blob_list = blob.tolist()

    has_prev = "_prev_issuer" in df.columns
    prev_list = df["_prev_issuer"].tolist() if has_prev else [None] * n

    for idx in range(n):
        wl = _match_watchlist(blob_list[idx])
        if wl is not None:
            issuers[idx], wide_defaults[idx] = wl
            is_cores[idx] = True
            continue
        direct = asset_clean[idx] or upi_clean[idx] or ref_clean[idx]
        if direct is not None:
            issuers[idx] = direct
            continue
        prev_val = prev_list[idx]
        if isinstance(prev_val, str) and prev_val.strip():
            base_prev = prev_val[:-6] if prev_val.endswith(" (Sub)") else prev_val
            wl_prev = _match_watchlist(base_prev)
            if wl_prev is not None:
                issuers[idx], wide_defaults[idx] = wl_prev
                is_cores[idx] = True
            else:
                issuers[idx] = base_prev

    # Build cross-CSV majority-vote Underlier ID -> Entity Name dictionary
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    uid_list = df["underlier_id"].tolist()
    for idx, resolved_name in enumerate(issuers):
        if resolved_name is not None:
            for key in _extract_id_keys(uid_list[idx]):
                votes[key][resolved_name] += 1
    id_lookup = {k: cnt.most_common(1)[0][0] for k, cnt in votes.items()}

    # Second pass: rescue rows whose bond description lacked an entity name via RED6/CUSIP6/ISIN
    for idx in range(n):
        if issuers[idx] is not None:
            continue
        rescued = next((id_lookup[k] for k in _extract_id_keys(uid_list[idx]) if k in id_lookup), None)
        if rescued is None:
            continue
        wl = _match_watchlist(rescued)
        if wl is not None:
            issuers[idx], wide_defaults[idx] = wl
            is_cores[idx] = True
        else:
            issuers[idx] = rescued

    df["issuer"] = issuers
    df["wide_default"] = wide_defaults
    df["is_core"] = is_cores
    df = df[df["issuer"].notna()].copy()
    if df.empty:
        return df

    # Separate subordinated CDS prints from Senior Unsecured benchmarks
    sub_mask = df["is_sub"].astype(bool)
    if sub_mask.any():
        df.loc[sub_mask, "issuer"] = df.loc[sub_mask, "issuer"].astype(str) + " (Sub)"
        df.loc[sub_mask, "is_core"] = False

    return _unify_issuer_case(df)


def _unify_issuer_case(df: pd.DataFrame) -> pd.DataFrame:
    """Merge case and punctuation duplicates for non-watchlist issuers using the most frequent form."""
    if df.empty:
        return df
    non_core = df[~df["is_core"]]
    if non_core.empty:
        return df

    def _canon_key(name: str, is_sub: bool) -> tuple[bool, str]:
        base = name[:-6] if is_sub and name.endswith(" (Sub)") else name
        norm = re.sub(r"[^A-Z0-9&]+", " ", base.upper().replace(".", "")).strip()
        return (is_sub, norm or base.upper())

    counts = non_core.groupby(["issuer", "is_sub"]).size().sort_values(ascending=False)
    canonical_map: dict[tuple[bool, str], str] = {}
    for (name, is_sub), _cnt in counts.items():
        k = _canon_key(str(name), bool(is_sub))
        if k not in canonical_map:
            canonical_map[k] = str(name)

    mask = ~df["is_core"]
    df.loc[mask, "issuer"] = [
        canonical_map.get(_canon_key(str(nm), bool(sb)), str(nm))
        for nm, sb in zip(df.loc[mask, "issuer"], df.loc[mask, "is_sub"])
    ]
    return df


def _filter_portfolio_bursts(df: pd.DataFrame) -> pd.DataFrame:
    """Neutralize multi-issuer CDX skew / basket package allocations from single-name pricing."""
    if df.empty:
        return df

    # 1. Equal-penny UFRO bursts: >= 3 distinct issuers sharing (trade_date, notional, other_pmt)
    ufro_mask = (
        df["other_pmt"].notna()
        & (df["other_pmt"] > 0)
        & df["notional"].notna()
        & (df["notional"] > 0)
        & df["trade_date"].notna()
    )
    if ufro_mask.any():
        ufro_df = df.loc[ufro_mask, ["issuer", "trade_date"]].copy()
        ufro_df["_not"] = np.round(df.loc[ufro_mask, "notional"].values, 0)
        ufro_df["_pmt"] = np.round(df.loc[ufro_mask, "other_pmt"].values, 2)
        issuer_cnt = ufro_df.groupby(["trade_date", "_not", "_pmt"])["issuer"].transform("nunique")
        burst_idx = ufro_df.index[issuer_cnt >= 3]
        if len(burst_idx) > 0:
            df.loc[burst_idx, "other_pmt"] = np.nan

    # 2. Simultaneous direct-spread bursts: >= 4 distinct issuers sharing (5min bucket, notional, spread)
    spr_mask = (
        df["spread_raw"].notna()
        & (df["spread_raw"] > 0)
        & df["notional"].notna()
        & (df["notional"] > 0)
        & df["exec_ts"].notna()
    )
    if spr_mask.any():
        spr_df = df.loc[spr_mask, ["issuer"]].copy()
        spr_df["_bucket"] = df.loc[spr_mask, "exec_ts"].dt.floor("5min").values
        spr_df["_not"] = np.round(df.loc[spr_mask, "notional"].values, 0)
        spr_df["_spr"] = np.round(df.loc[spr_mask, "spread_raw"].values, 5)
        issuer_cnt = spr_df.groupby(["_bucket", "_not", "_spr"])["issuer"].transform("nunique")
        burst_idx = spr_df.index[issuer_cnt >= 4]
        if len(burst_idx) > 0:
            df.loc[burst_idx, "spread_raw"] = np.nan

    return df


def _near_eighth_upfront(upf_frac: float, tol: float = 0.0005) -> bool:
    """Return True if upfront fraction lies within ±tol of a 1/8-point (0.125%) quote."""
    if not np.isfinite(upf_frac):
        return False
    step = 0.00125
    return abs(upf_frac - round(upf_frac / step) * step) <= tol


def _resolve_ufro_spreads(
    df: pd.DataFrame,
    par_bps: np.ndarray,
    src: np.ndarray,
    m_already_priced: np.ndarray,
    risk_free_rate: float,
    recovery: float,
    ice_priors: dict[tuple[str, bool], tuple[float, float, float]] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Resolve UFRO prints in two passes: uncapped first, then tiered capped-notional verification.

    Returns (exact_5m_fingerprint, capped_notional_basis) arrays aligned to df.
    """
    n_rows = len(df)
    exact_5m_fp = np.zeros(n_rows, dtype=bool)
    cap_basis = np.full(n_rows, "", dtype=object)

    notional = df["notional"].fillna(0.0).values
    notional_usd = (
        df["notional_usd"].fillna(0.0).values
        if "notional_usd" in df.columns
        else notional
    )
    notional_ccy = df["notional_ccy"].values
    other_pmt_ccy = df["other_pmt_ccy"].values
    other_pmt_arr = pd.to_numeric(df["other_pmt"], errors="coerce").to_numpy(dtype=float)
    is_capped = df["is_capped"].values

    # Build FX map for single-currency cross-FX UFRO conversions (reject multi-currency strings like "IDR;USD")
    fx_map: dict[str, float] = dict(DEFAULT_FX_TO_USD)
    if fx_rates_to_usd:
        for k, v in fx_rates_to_usd.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv) and fv > 0:
                fx_map[str(k).upper()] = fv
    attr_fx = df.attrs.get("fx_rates_to_usd")
    if isinstance(attr_fx, dict):
        for k, v in attr_fx.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv) and fv > 0:
                fx_map[str(k).upper()] = fv
    fx_map["USD"] = 1.0

    pmt_conv = other_pmt_arr.copy()
    ccy_ok = np.zeros(n_rows, dtype=bool)
    for i, (nc_raw, oc_raw) in enumerate(zip(notional_ccy, other_pmt_ccy)):
        nc = str(nc_raw or "").strip().upper()
        oc = str(oc_raw or "").strip().upper()
        if ";" in oc or ";" in nc:
            ccy_ok[i] = False
        elif nc == "" or oc == "" or nc == oc:
            ccy_ok[i] = True
        else:
            fx_nc = fx_map.get(nc)
            fx_oc = fx_map.get(oc)
            if fx_nc is not None and fx_oc is not None and fx_nc > 0 and fx_oc > 0 and np.isfinite(other_pmt_arr[i]):
                pmt_conv[i] = other_pmt_arr[i] * (fx_oc / fx_nc)
                ccy_ok[i] = True
            else:
                ccy_ok[i] = False

    m_ufro = (
        (~m_already_priced)
        & np.isfinite(pmt_conv)
        & (pmt_conv != 0.0)
        & (notional > 0.0)
        & (notional_usd >= 50_000.0)
        & df["other_pmt_type"].isin(["", "UFRO", "UPFR"]).values
        & ccy_ok
    )
    if not m_ufro.any():
        return exact_5m_fp, cap_basis

    coupon_arr = df["coupon_bps"].values
    tenor_arr = df["tenor_yrs"].values
    eff_series = df["eff_dt"] if "eff_dt" in df.columns else None
    acc_pct = compute_isda_accrued_pct(df["trade_date"], coupon_arr, effective_dates=eff_series)
    action_arr = df["action"].fillna("").astype(str).str.strip().str.upper().values
    tenor_buckets_arr = df["tenor_bucket"].values
    is_sub_arr = df["is_sub"].fillna(False).astype(bool).values
    is_core_arr = df["is_core"].values
    wide_arr = df["wide_default"].values
    ts_sec = (
        (df["exec_ts"] - pd.Timestamp("1970-01-01", tz="UTC"))
        .dt.total_seconds()
        .fillna(0.0)
        .values
    )
    valid_ts = df["exec_ts"].notna().values

    # Precompute normalized entity keys for ICE EOD prior lookups
    ice_map = ice_priors or {}
    ice_cache: dict[tuple[str, bool], tuple[float, float, float] | None] = {}

    def _lookup_ice_prior(issuer: str, is_sub: bool, t_i: float) -> tuple[float, float] | None:
        if not ice_map:
            return None
        ck = (issuer, is_sub)
        entry = ice_cache.get(ck)
        if entry is None and ck not in ice_cache:
            ek = _norm_entity_key(issuer)
            entry = ice_map.get((ek, is_sub))
            ice_cache[ck] = entry
        if entry is None:
            return None
        ice_s, ice_t, ice_ts = entry
        if abs(t_i - ice_ts) > 45.0 * 86_400.0:
            return None
        return ice_s, ice_t

    def _build_anchor_maps(
        mask: np.ndarray,
    ) -> tuple[
        dict[tuple[str, str], tuple[np.ndarray, np.ndarray, np.ndarray]],
        dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    ]:
        by_iss_ten: dict[tuple[str, str], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        by_iss_long: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        if mask.any():
            t_df = pd.DataFrame(
                {
                    "issuer": df["issuer"].values[mask],
                    "tenor_bucket": tenor_buckets_arr[mask],
                    "ts": ts_sec[mask],
                    "s": par_bps[mask],
                    "t": tenor_arr[mask],
                }
            ).sort_values("ts")
            for (iss, tb), grp in t_df.groupby(["issuer", "tenor_bucket"], sort=False):
                by_iss_ten[(str(iss), str(tb))] = (
                    grp["ts"].to_numpy(dtype=float),
                    grp["s"].to_numpy(dtype=float),
                    grp["t"].to_numpy(dtype=float),
                )
            t_long_df = t_df[t_df["t"] >= 1.5]
            for iss, grp in t_long_df.groupby("issuer", sort=False):
                by_iss_long[str(iss)] = (
                    grp["ts"].to_numpy(dtype=float),
                    grp["s"].to_numpy(dtype=float),
                    grp["t"].to_numpy(dtype=float),
                )
        return by_iss_ten, by_iss_long

    window_30d = 30.0 * 86_400.0
    window_45d = 45.0 * 86_400.0
    window_60d = 60.0 * 86_400.0
    window_90d = 90.0 * 86_400.0
    window_210d = 210.0 * 86_400.0

    def _window_anchor(
        entry: tuple[np.ndarray, np.ndarray, np.ndarray] | None, t_i: float
    ) -> tuple[float, float] | None:
        if entry is None:
            return None
        t_arr, s_arr, ten_arr = entry
        lo = int(np.searchsorted(t_arr, t_i - window_45d, side="left"))
        hi = int(np.searchsorted(t_arr, t_i + window_45d, side="right"))
        if hi > lo:
            return float(np.median(s_arr[lo:hi])), float(np.median(ten_arr[lo:hi]))
        lo60 = int(np.searchsorted(t_arr, t_i - window_60d, side="left"))
        hi60 = int(np.searchsorted(t_arr, t_i + window_60d, side="right"))
        if hi60 > lo60:
            return float(np.median(s_arr[lo60:hi60])), float(np.median(ten_arr[lo60:hi60]))
        lo90 = int(np.searchsorted(t_arr, t_i - window_90d, side="left"))
        hi90 = int(np.searchsorted(t_arr, t_i + window_90d, side="right"))
        if (hi90 - lo90) >= 2:
            sub_t = t_arr[lo90:hi90]
            sub_s = s_arr[lo90:hi90]
            sub_ten = ten_arr[lo90:hi90]
            nearest = np.argsort(np.abs(sub_t - t_i))[:5]
            return float(np.median(sub_s[nearest])), float(np.median(sub_ten[nearest]))
        return None

    def _window_anchor_corroborated(
        entry: tuple[np.ndarray, np.ndarray, np.ndarray] | None, t_i: float
    ) -> tuple[float, float] | None:
        if entry is None:
            return None
        t_arr, s_arr, ten_arr = entry
        for win in (window_45d, window_60d, window_90d):
            lo = int(np.searchsorted(t_arr, t_i - win, side="left"))
            hi = int(np.searchsorted(t_arr, t_i + win, side="right"))
            if (hi - lo) >= 2:
                sub_t = t_arr[lo:hi]
                sub_s = s_arr[lo:hi]
                sub_ten = ten_arr[lo:hi]
                if len(sub_t) > 5 and win == window_90d:
                    nearest = np.argsort(np.abs(sub_t - t_i))[:5]
                    return float(np.median(sub_s[nearest])), float(np.median(sub_ten[nearest]))
                return float(np.median(sub_s)), float(np.median(sub_ten))
        return None

    def _bracket_anchor(
        entry: tuple[np.ndarray, np.ndarray, np.ndarray] | None, t_i: float
    ) -> tuple[float, float] | None:
        if entry is None:
            return None
        t_arr, s_arr, ten_arr = entry
        pos = int(np.searchsorted(t_arr, t_i, side="right"))
        if pos <= 0 or pos >= len(t_arr):
            return None
        idx_lo = pos - 1
        idx_hi = pos
        t_lo = float(t_arr[idx_lo])
        t_hi = float(t_arr[idx_hi])
        if (t_i - t_lo) > window_210d or (t_hi - t_i) > window_210d:
            return None
        s_lo = float(s_arr[idx_lo])
        s_hi = float(s_arr[idx_hi])
        if s_lo <= 0 or s_hi <= 0:
            return None
        if max(s_lo, s_hi) / min(s_lo, s_hi) > 2.2:
            return None
        w = (t_i - t_lo) / max(t_hi - t_lo, 1.0)
        interp_s = float(np.exp(np.log(s_lo) + w * (np.log(s_hi) - np.log(s_lo))))
        interp_ten = float(ten_arr[idx_lo] + w * (ten_arr[idx_hi] - ten_arr[idx_lo]))
        return interp_s, interp_ten

    def _scale_for_tenor(anc_s: float, anc_t: float, target_t: float, same_bucket: bool) -> float:
        if anc_s < 350.0 and np.isfinite(target_t) and target_t > 0 and np.isfinite(anc_t) and anc_t > 0:
            if (same_bucket and target_t < anc_t * 0.85) or ((not same_bucket) and target_t < anc_t):
                return anc_s * max(0.25, (target_t / anc_t) ** 0.75)
        return anc_s

    # =========================================================================
    # PASS 1: Resolve UNCAPPED UFRO prints cleanly (never contaminated by caps)
    # =========================================================================
    uncap_ufro_idx = np.where(m_ufro & (~is_capped))[0]
    if len(uncap_ufro_idx) > 0:
        raw_upf = pmt_conv[uncap_ufro_idx] / notional[uncap_ufro_idx]

        neg_mask = raw_upf < 0
        if neg_mask.any():
            neg_i = uncap_ufro_idx[neg_mask]
            clean_u = raw_upf[neg_mask] + acc_pct[neg_i]
            solved = solve_par_spread_vec(
                clean_u, coupon_arr[neg_i], tenor_arr[neg_i], r=risk_free_rate, recovery=recovery
            )
            ok = np.isfinite(solved)
            par_bps[neg_i[ok]] = solved[ok]
            src[neg_i[ok]] = "ufro_signed"

        pos_mask = raw_upf > 0
        if pos_mask.any():
            pos_i = uncap_ufro_idx[pos_mask]
            u_pos = raw_upf[pos_mask]
            s_plus = solve_par_spread_vec(
                u_pos + acc_pct[pos_i], coupon_arr[pos_i], tenor_arr[pos_i], r=risk_free_rate, recovery=recovery
            )
            s_minus = solve_par_spread_vec(
                -u_pos + acc_pct[pos_i], coupon_arr[pos_i], tenor_arr[pos_i], r=risk_free_rate, recovery=recovery
            )

            fin_plus = np.isfinite(s_plus)
            fin_minus = np.isfinite(s_minus)
            pos_cpn = coupon_arr[pos_i]
            high_cpn_uncertain = np.isfinite(pos_cpn) & (pos_cpn >= 300.0) & (u_pos <= 0.28)

            only_plus = fin_plus & (~fin_minus) & (~high_cpn_uncertain)
            if only_plus.any():
                par_bps[pos_i[only_plus]] = s_plus[only_plus]
                src[pos_i[only_plus]] = "ufro_unambiguous"

            only_minus = (~fin_plus) & fin_minus
            if only_minus.any():
                par_bps[pos_i[only_minus]] = s_minus[only_minus]
                src[pos_i[only_minus]] = "ufro_unambiguous"

            both_ok = (fin_plus & fin_minus) | (fin_plus & (~fin_minus) & high_cpn_uncertain)
            if both_ok.any():
                anchor_sources = {"direct_bps", "direct_spread", "clean_price", "ufro_signed"}
                base_ok = (
                    (notional > 0.0)
                    & (notional_usd >= 50_000.0)
                    & valid_ts
                    & np.isfinite(tenor_arr)
                    & (tenor_arr > 0.25)
                    & np.isfinite(par_bps)
                    & (par_bps >= 0.5)
                    & (par_bps <= 5_000.0)
                )
                tier1a_mask = np.isin(src, list(anchor_sources)) & base_ok
                tier1b_mask = (src == "ufro_unambiguous") & (~is_capped) & (action_arr == "NEWT") & base_ok

                t1a_by_issuer_tenor, t1a_by_issuer_long = _build_anchor_maps(tier1a_mask)
                t1b_by_issuer_tenor, t1b_by_issuer_long = _build_anchor_maps(tier1b_mask)

                def _lookup_tier1a_anchor(issuer: str, t_i: float, tenor_bucket: str, tenor_yrs: float) -> float | None:
                    same = _window_anchor(t1a_by_issuer_tenor.get((issuer, tenor_bucket)), t_i)
                    if same is not None:
                        return _scale_for_tenor(same[0], same[1], tenor_yrs, same_bucket=True)
                    cross = _window_anchor(t1a_by_issuer_long.get(issuer), t_i)
                    if cross is not None:
                        return _scale_for_tenor(cross[0], cross[1], tenor_yrs, same_bucket=False)
                    same_br = _bracket_anchor(t1a_by_issuer_tenor.get((issuer, tenor_bucket)), t_i)
                    if same_br is not None:
                        return _scale_for_tenor(same_br[0], same_br[1], tenor_yrs, same_bucket=True)
                    cross_br = _bracket_anchor(t1a_by_issuer_long.get(issuer), t_i)
                    if cross_br is not None:
                        return _scale_for_tenor(cross_br[0], cross_br[1], tenor_yrs, same_bucket=False)
                    return None

                def _lookup_tier1_anchor(issuer: str, t_i: float, tenor_bucket: str, tenor_yrs: float) -> float | None:
                    exact = _lookup_tier1a_anchor(issuer, t_i, tenor_bucket, tenor_yrs)
                    if exact is not None:
                        return exact
                    same_b = _window_anchor_corroborated(t1b_by_issuer_tenor.get((issuer, tenor_bucket)), t_i)
                    if same_b is not None:
                        return _scale_for_tenor(same_b[0], same_b[1], tenor_yrs, same_bucket=True)
                    cross_b = _window_anchor_corroborated(t1b_by_issuer_long.get(issuer), t_i)
                    if cross_b is not None:
                        return _scale_for_tenor(cross_b[0], cross_b[1], tenor_yrs, same_bucket=False)
                    return None

                # Downgrade corrupted ufro_unambiguous outliers contradicting Tier-1A anchors
                newt_unamb_by_issuer: dict[str, tuple[np.ndarray, np.ndarray]] = {}
                if tier1b_mask.any():
                    u_df = pd.DataFrame(
                        {
                            "issuer": df["issuer"].values[tier1b_mask],
                            "ts": ts_sec[tier1b_mask],
                            "s": par_bps[tier1b_mask],
                        }
                    ).sort_values("ts")
                    for iss, grp in u_df.groupby("issuer", sort=False):
                        newt_unamb_by_issuer[str(iss)] = (
                            grp["ts"].to_numpy(dtype=float),
                            grp["s"].to_numpy(dtype=float),
                        )

                unamb_indices = np.where(
                    (src == "ufro_unambiguous") & (~is_capped) & valid_ts & np.isfinite(par_bps) & (par_bps > 0)
                )[0]
                for u_idx in unamb_indices:
                    p = float(par_bps[u_idx])
                    issuer = str(df["issuer"].iloc[u_idx])
                    t_i = float(ts_sec[u_idx])
                    tb = str(tenor_buckets_arr[u_idx])
                    t_y = float(tenor_arr[u_idx])
                    act = action_arr[u_idx]
                    if act != "NEWT":
                        ref_anc = _lookup_tier1_anchor(issuer, t_i, tb, t_y)
                        if ref_anc is not None and ref_anc > 0 and max(p, ref_anc) / min(p, ref_anc) >= 2.5:
                            src[u_idx] = "ufro_ambiguous"
                    else:
                        ref_1a = _lookup_tier1a_anchor(issuer, t_i, tb, t_y)
                        if ref_1a is not None and ref_1a > 0 and max(p, ref_1a) / min(p, ref_1a) >= 3.0:
                            corrob = 0
                            entry_u = newt_unamb_by_issuer.get(issuer)
                            if entry_u is not None:
                                ut_arr, us_arr = entry_u
                                lo = int(np.searchsorted(ut_arr, t_i - window_30d, side="left"))
                                hi = int(np.searchsorted(ut_arr, t_i + window_30d, side="right"))
                                for s_other in us_arr[lo:hi]:
                                    if s_other > 0 and max(p, float(s_other)) / min(p, float(s_other)) <= 1.6:
                                        corrob += 1
                                        if corrob >= 2:
                                            break
                            if corrob < 2:
                                src[u_idx] = "ufro_ambiguous"

                # Tier 2 cross-coupon data per issuer (uncapped prints only)
                dual_i = pos_i[both_ok]
                dual_plus = s_plus[both_ok]
                dual_minus = s_minus[both_ok]
                dual_df = pd.DataFrame(
                    {
                        "idx": dual_i,
                        "issuer": df["issuer"].values[dual_i],
                        "trade_date": df["trade_date"].values[dual_i],
                        "ts": ts_sec[dual_i],
                        "cpn": np.round(coupon_arr[dual_i]).astype(float),
                        "ten": tenor_arr[dual_i],
                        "s_plus": dual_plus,
                        "s_minus": dual_minus,
                    }
                )
                t2_pool = dual_df[
                    dual_df["cpn"].notna()
                    & dual_df["trade_date"].notna()
                    & np.isfinite(dual_df["ten"])
                    & (dual_df["ten"] >= 1.5)
                    & np.isfinite(dual_df["s_minus"])
                    & np.isfinite(dual_df["s_plus"])
                ]
                t2_by_issuer: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
                if not t2_pool.empty:
                    t2_daily = (
                        t2_pool.groupby(["issuer", "trade_date", "cpn"], as_index=False)
                        .agg(
                            ts=("ts", "median"),
                            s_minus=("s_minus", "median"),
                            s_plus=("s_plus", "median"),
                            ten=("ten", "median"),
                        )
                    )
                    for iss, grp in t2_daily.groupby("issuer", sort=False):
                        t2_by_issuer[str(iss)] = (
                            grp["ts"].to_numpy(dtype=float),
                            grp["cpn"].to_numpy(dtype=float),
                            grp["s_minus"].to_numpy(dtype=float),
                            grp["s_plus"].to_numpy(dtype=float),
                            grp["ten"].to_numpy(dtype=float),
                        )

                def _solve_cross_coupon(
                    t_arr: np.ndarray,
                    cpn_arr: np.ndarray,
                    sm_arr: np.ndarray,
                    sp_arr: np.ndarray,
                    ten_arr: np.ndarray,
                ) -> tuple[float, float] | None:
                    uniq_cpn = np.unique(cpn_arr)
                    if len(uniq_cpn) < 2:
                        return None
                    c_low, c_high = uniq_cpn[0], uniq_cpn[-1]
                    if c_high - c_low < 50:
                        return None

                    low_m = cpn_arr == c_low
                    high_m = cpn_arr == c_high
                    t_l, sm_l, sp_l, ten_l = t_arr[low_m], sm_arr[low_m], sp_arr[low_m], ten_arr[low_m]
                    t_h, sm_h, sp_h, ten_h = t_arr[high_m], sm_arr[high_m], sp_arr[high_m], ten_arr[high_m]

                    pair_geoms: list[float] = []
                    pair_tens: list[float] = []
                    pair_lim = float(np.log(1.45))
                    for i in range(len(t_l)):
                        for j in range(len(t_h)):
                            if abs(t_l[i] - t_h[j]) > window_30d or abs(ten_l[i] - ten_h[j]) > 2.5:
                                continue
                            best_diff = float("inf")
                            best_g = None
                            for a in (sm_l[i], sp_l[i]):
                                for b in (sm_h[j], sp_h[j]):
                                    if a > 0 and b > 0:
                                        diff = abs(float(np.log(a / b)))
                                        if diff < best_diff:
                                            best_diff = diff
                                            best_g = float(np.sqrt(a * b))
                            if best_g is not None and best_diff <= pair_lim:
                                pair_geoms.append(best_g)
                                pair_tens.append(0.5 * (float(ten_l[i]) + float(ten_h[j])))
                    if pair_geoms:
                        return float(np.median(pair_geoms)), float(np.median(pair_tens))

                    m_low = float(np.median(sm_l))
                    p_low = float(np.median(sp_l))
                    m_high = float(np.median(sm_h))
                    p_high = float(np.median(sp_h))
                    best_diff = float("inf")
                    best_geom = None
                    for a in (m_low, p_low):
                        for b in (m_high, p_high):
                            if a > 0 and b > 0:
                                diff = abs(float(np.log(a / b)))
                                if diff < best_diff:
                                    best_diff = diff
                                    best_geom = float(np.sqrt(a * b))
                    if best_geom is not None and best_diff <= float(np.log(1.6)):
                        return best_geom, float(np.median(np.concatenate([ten_l, ten_h])))
                    return None

                def _lookup_tier2_anchor(issuer: str, t_i: float, tenor_yrs: float) -> float | None:
                    entry = t2_by_issuer.get(issuer)
                    if entry is None:
                        return None
                    t_arr, c_arr, sm_arr, sp_arr, ten_arr = entry
                    local = np.abs(t_arr - t_i) <= window_60d
                    if local.any():
                        res = _solve_cross_coupon(
                            t_arr[local], c_arr[local], sm_arr[local], sp_arr[local], ten_arr[local]
                        )
                        if res is not None:
                            return _scale_for_tenor(res[0], res[1], tenor_yrs, same_bucket=False)
                    res_all = _solve_cross_coupon(t_arr, c_arr, sm_arr, sp_arr, ten_arr)
                    if res_all is not None:
                        return _scale_for_tenor(res_all[0], res_all[1], tenor_yrs, same_bucket=False)
                    return None

                for row_idx, sp, sm in zip(dual_i, dual_plus, dual_minus):
                    issuer = str(df["issuer"].iloc[row_idx])
                    t_i = float(ts_sec[row_idx])
                    t_y = float(tenor_arr[row_idx])
                    tb = str(tenor_buckets_arr[row_idx])
                    anc = _lookup_tier1_anchor(issuer, t_i, tb, t_y)
                    if anc is None:
                        anc = _lookup_tier2_anchor(issuer, t_i, t_y)
                    if anc is None:
                        ice_p = _lookup_ice_prior(issuer, bool(is_sub_arr[row_idx]), t_i)
                        if ice_p is not None:
                            anc = _scale_for_tenor(ice_p[0], ice_p[1], t_y, same_bucket=(tb == "5Y"))

                    if anc is not None and np.isfinite(sp) and sp > 0 and np.isfinite(sm) and sm > 0:
                        par_bps[row_idx] = sm if abs(np.log(sm / anc)) <= abs(np.log(sp / anc)) else sp
                        src[row_idx] = "ufro_anchored"
                    elif anc is not None and np.isfinite(sp) and sp > 0 and not np.isfinite(sm):
                        if anc >= 300.0:
                            par_bps[row_idx] = sp
                            src[row_idx] = "ufro_anchored"
                        else:
                            par_bps[row_idx] = sp
                            src[row_idx] = "ufro_ambiguous"
                    elif bool(is_core_arr[row_idx]):
                        if bool(wide_arr[row_idx]) or not np.isfinite(sm):
                            par_bps[row_idx] = sp
                        else:
                            par_bps[row_idx] = sm
                        src[row_idx] = "ufro_prior"
                    else:
                        cpn = coupon_arr[row_idx]
                        if np.isfinite(cpn) and cpn >= 300.0 and np.isfinite(sm):
                            par_bps[row_idx] = sm
                        else:
                            par_bps[row_idx] = sp
                        src[row_idx] = "ufro_ambiguous"

    # =========================================================================
    # PASS 2: Tiered Capped-Notional UFRO Resolution (never blanket-dropped)
    # =========================================================================
    cap_ufro_idx = np.where(m_ufro & is_capped)[0]
    if len(cap_ufro_idx) == 0:
        return exact_5m_fp, cap_basis

    exact_sources = {"direct_bps", "direct_spread", "clean_price", "ufro_signed"}
    uncap_trusted_sources = {"ufro_unambiguous", "ufro_anchored", "ufro_prior"}
    cap_anchor_mask = (
        (
            np.isin(src, list(exact_sources))
            | ((~is_capped) & np.isin(src, list(uncap_trusted_sources)))
        )
        & (notional > 0.0)
        & (notional_usd >= 50_000.0)
        & valid_ts
        & np.isfinite(tenor_arr)
        & (tenor_arr > 0.25)
        & np.isfinite(par_bps)
        & (par_bps >= 0.5)
        & (par_bps <= 5_000.0)
    )
    cap_by_iss_ten, cap_by_iss_long = _build_anchor_maps(cap_anchor_mask)

    def _lookup_capped_anchor(
        issuer: str, is_sub: bool, t_i: float, tb: str, t_y: float
    ) -> tuple[float, bool] | None:
        same = _window_anchor(cap_by_iss_ten.get((issuer, tb)), t_i)
        if same is not None:
            return _scale_for_tenor(same[0], same[1], t_y, same_bucket=True), True
        same_br = _bracket_anchor(cap_by_iss_ten.get((issuer, tb)), t_i)
        if same_br is not None:
            return _scale_for_tenor(same_br[0], same_br[1], t_y, same_bucket=True), True
        ice_p = _lookup_ice_prior(issuer, is_sub, t_i)
        if ice_p is not None and tb == "5Y":
            return ice_p[0], True
        cross = _window_anchor(cap_by_iss_long.get(issuer), t_i)
        if cross is not None:
            return _scale_for_tenor(cross[0], cross[1], t_y, same_bucket=False), False
        cross_br = _bracket_anchor(cap_by_iss_long.get(issuer), t_i)
        if cross_br is not None:
            return _scale_for_tenor(cross_br[0], cross_br[1], t_y, same_bucket=False), False
        if ice_p is not None:
            return _scale_for_tenor(ice_p[0], ice_p[1], t_y, same_bucket=False), False
        return None

    def _solve_scalar(upf_frac: float, cpn_val: float, ten_val: float) -> float:
        res = solve_par_spread_vec(
            np.array([upf_frac], dtype=float),
            np.array([cpn_val], dtype=float),
            np.array([ten_val], dtype=float),
            r=risk_free_rate,
            recovery=recovery,
        )
        return float(res[0])

    for idx in cap_ufro_idx:
        pmt = float(pmt_conv[idx])
        cap_n = float(notional[idx])
        cpn = float(coupon_arr[idx])
        ten = float(tenor_arr[idx])
        acc = float(acc_pct[idx])
        ccy = str(notional_ccy[idx])
        issuer = str(df["issuer"].iloc[idx])
        tb = str(tenor_buckets_arr[idx])
        t_i = float(ts_sec[idx])
        is_sub = bool(is_sub_arr[idx])

        if not np.isfinite(cpn) or not np.isfinite(ten) or ten <= 0.25:
            continue

        # Exact-lot 1/8-point upfront quote fingerprint on standard institutional clip ($5M / €5M / ¥1B)
        clip_info = STANDARD_INST_CLIP_BY_CCY.get(ccy)
        fp_notional = clip_info[0] if clip_info is not None else cap_n
        u_fp = abs(pmt) / fp_notional
        exact_5m_fp[idx] = _near_eighth_upfront(u_fp + acc) or _near_eighth_upfront(u_fp - acc)

        # Short-tenor near-coupon guardrail (< 1.5Y and < 1% upfront ratio)
        if ten < 1.5 and abs(pmt) / cap_n < 0.01:
            raw_u = pmt / cap_n
            if raw_u < 0:
                s_cand = _solve_scalar(raw_u + acc, cpn, ten)
            else:
                sp = _solve_scalar(raw_u + acc, cpn, ten)
                sm = _solve_scalar(-raw_u + acc, cpn, ten)
                s_cand = sp if np.isfinite(sp) else sm
            if np.isfinite(s_cand) and s_cand > 0:
                par_bps[idx] = s_cand
                src[idx] = "low_confidence_capped"
                cap_basis[idx] = "reported_cap"
            continue

        # Candidate notionals: always reported cap; for FX-converted non-USD caps below standard clip, also test clip
        notional_cands: list[tuple[float, str]] = [(cap_n, "reported_cap")]
        if clip_info is not None and ccy != "USD" and cap_n < clip_info[0]:
            notional_cands.append((clip_info[0], clip_info[1]))

        candidates: list[tuple[float, str]] = []
        default_reported: float = float("nan")
        for cand_n, basis in notional_cands:
            raw_u = pmt / cand_n
            if raw_u < 0:
                s_val = _solve_scalar(raw_u + acc, cpn, ten)
                if np.isfinite(s_val) and s_val > 0:
                    candidates.append((s_val, basis))
                    if basis == "reported_cap":
                        default_reported = s_val
            else:
                sp = _solve_scalar(raw_u + acc, cpn, ten)
                sm = _solve_scalar(-raw_u + acc, cpn, ten)
                if np.isfinite(sp) and sp > 0:
                    candidates.append((sp, basis))
                if np.isfinite(sm) and sm > 0:
                    candidates.append((sm, basis))
                if basis == "reported_cap":
                    prefer_minus = (cpn >= 300.0 and not (bool(is_core_arr[idx]) and bool(wide_arr[idx])))
                    if prefer_minus and np.isfinite(sm) and sm > 0:
                        default_reported = sm
                    elif np.isfinite(sp) and sp > 0:
                        default_reported = sp
                    elif np.isfinite(sm) and sm > 0:
                        default_reported = sm

        if not candidates:
            continue

        anc_res = _lookup_capped_anchor(issuer, is_sub, t_i, tb, ten) if valid_ts[idx] else None
        if anc_res is not None:
            anc, same_tenor = anc_res
            tol = max(0.15 * anc, 25.0) if same_tenor else max(0.20 * anc, 35.0)
            best_s, best_basis = min(candidates, key=lambda pair: abs(pair[0] - anc))
            par_bps[idx] = best_s
            cap_basis[idx] = best_basis
            if abs(best_s - anc) <= tol:
                src[idx] = "ufro_capped_verified"
            else:
                src[idx] = "ufro_capped_block_outlier"
        else:
            if np.isfinite(default_reported) and default_reported > 0:
                par_bps[idx] = default_reported
                cap_basis[idx] = "reported_cap"
                src[idx] = "ufro_capped_unanchored"
            else:
                best_s, best_basis = candidates[0]
                par_bps[idx] = best_s
                cap_basis[idx] = best_basis
                src[idx] = "ufro_capped_unanchored"

    return exact_5m_fp, cap_basis


def _load_raw_cds_frames(paths: list[Path]) -> pd.DataFrame:
    """Read DTCC CSVs, apply Single-Name CDS instrument filtering, and return normalized raw rows."""
    frames: list[pd.DataFrame] = []

    for path in paths:
        try:
            raw = pd.read_csv(path, dtype=str, low_memory=False)
        except Exception as exc:
            print(f"[warn] Skipping unreadable CSV {path.name}: {exc}")
            continue
        if raw.empty:
            continue

        cols_map = {c.strip().lower(): c for c in raw.columns}

        # Filter to Single-Name CDS instruments (allow empty UPI FISN for synthetic test fixtures)
        upi_fisn = _get_col(raw, cols_map, "UPI FISN").fillna("").astype(str).str.strip()
        is_sn_cds = (upi_fisn == "") | upi_fisn.str.contains(CDS_SN_FISN_RE, na=False)

        custom_basket = (
            _get_col(raw, cols_map, "Custom basket indicator").fillna("").astype(str).str.strip().str.lower()
            == "true"
        )
        post_priced = (
            _get_col(raw, cols_map, "Post-priced swap indicator").fillna("").astype(str).str.strip().str.lower()
            == "true"
        )
        id_src_bad = (
            _get_col(raw, cols_map, "Underlier ID source-Leg 1")
            .fillna("")
            .astype(str)
            .str.contains(r"INDEX|BASKET", case=False, na=False)
        )
        pkg_dummy = (
            _get_col(raw, cols_map, "Package transaction price")
            .fillna("")
            .astype(str)
            .str.strip()
            .isin(DUMMY_PACKAGE_PRICES)
        )

        mask = (is_sn_cds & (~custom_basket) & (~post_priced) & (~id_src_bad) & (~pkg_dummy)).values
        if not mask.any():
            continue

        report_dt = _extract_report_date(path)
        n_rows = int(mask.sum())

        sub = pd.DataFrame(
            {
                "asset_name": _get_col(raw, cols_map, "Underlying Asset Name")[mask].astype("object").values,
                "upi_underlier": _get_col(raw, cols_map, "UPI Underlier Name")[mask].astype("object").values,
                "underlier_id": _get_col(raw, cols_map, "Underlier ID-Leg 1")[mask].astype("object").values,
                "ref_entity": _get_col(raw, cols_map, "UPI Reference Entity")[mask].astype("object").values,
                "product_name": _get_col(raw, cols_map, "Product name")[mask].astype("object").values,
                "is_sub": upi_fisn[mask].str.contains(SUB_FISN_RE, na=False).values,
                "dissem_id": _get_col(raw, cols_map, "Dissemination Identifier")[mask].astype("object").values,
                "orig_id": _get_col(raw, cols_map, "Original Dissemination Identifier")[mask].astype("object").values,
                "action": (
                    _get_col(raw, cols_map, "Action type")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "event_type": (
                    _get_col(raw, cols_map, "Event type")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "event_ts": pd.to_datetime(
                    _get_col(raw, cols_map, "Event timestamp")[mask], errors="coerce", utc=True
                ).values,
                "exec_ts": pd.to_datetime(
                    _get_col(raw, cols_map, "Execution Timestamp")[mask], errors="coerce", utc=True
                ).values,
                "exp_dt": pd.to_datetime(
                    _get_col(raw, cols_map, "Expiration Date")[mask], errors="coerce", utc=True
                ).values,
                "eff_dt": pd.to_datetime(
                    _get_col(raw, cols_map, "Effective Date")[mask], errors="coerce", utc=True
                ).values,
                "notional_raw": _get_col(raw, cols_map, "Notional amount-Leg 1")[mask].values,
                "notional_ccy": (
                    _get_col(raw, cols_map, "Notional currency-Leg 1")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "coupon_bps": normalize_coupon_bps(_get_col(raw, cols_map, "Fixed rate-Leg 1")[mask]).values,
                "price": _to_numeric_clean(_get_col(raw, cols_map, "Price")[mask]).values,
                "price_unit": (
                    _get_col(raw, cols_map, "Price unit of measure", "Price notation")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .values
                ),
                "spread_raw": _to_numeric_clean(_get_col(raw, cols_map, "Spread-Leg 1")[mask]).values,
                "spread_unit": (
                    _get_col(
                        raw,
                        cols_map,
                        "Spread notation-Leg 1",
                        "Spread unit of measure-Leg 1",
                        "Spread unit of measure",
                    )[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .values
                ),
                "other_pmt": _to_numeric_clean(_get_col(raw, cols_map, "Other payment amount")[mask]).values,
                "other_pmt_type": (
                    _get_col(raw, cols_map, "Other payment type")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "other_pmt_ccy": (
                    _get_col(raw, cols_map, "Other payment currency")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "upi": _get_col(raw, cols_map, "Unique Product Identifier")[mask].values,
                "report_date": np.full(n_rows, report_dt, dtype="object"),
            }
        )
        for orig_col in raw.columns:
            col_clean = orig_col.strip()
            if col_clean.lower() in CORE_NATIVE_CSV_COLS_LOWER:
                continue
            extra_key = f"{RAW_EXTRA_PREFIX}{col_clean}"
            if extra_key in sub.columns:
                continue
            vals = raw[orig_col][mask].astype("object").map(
                lambda v: (v.strip() or None) if isinstance(v, str) else None
            )
            sub[extra_key] = vals.values
        frames.append(sub)

    if not frames:
        return pd.DataFrame(columns=ARCHIVE_RAW_COLS)
    return pd.concat(frames, ignore_index=True)


def process_cds_dataframe(
    df: pd.DataFrame,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    ice_priors: dict[tuple[str, bool], tuple[float, float, float]] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Deduplicate, enforce lifecycle hygiene, resolve issuers, filter bursts, and compute par spreads."""
    if df.empty:
        return pd.DataFrame()

    if ice_priors is None:
        ice_priors = load_ice_eod_priors(risk_free_rate=risk_free_rate, recovery=recovery)

    df = df.copy()
    for col in ARCHIVE_RAW_COLS:
        if col not in df.columns:
            df[col] = False if col == "is_sub" else np.nan

    df["is_sub"] = df["is_sub"].fillna(False).astype(bool)
    for str_col in (
        "action",
        "event_type",
        "notional_ccy",
        "price_unit",
        "spread_unit",
        "other_pmt_type",
        "other_pmt_ccy",
    ):
        df[str_col] = df[str_col].fillna("").astype(str).str.strip()
    for upper_col in ("action", "event_type", "notional_ccy", "other_pmt_type", "other_pmt_ccy"):
        df[upper_col] = df[upper_col].str.upper()

    for num_col in ("coupon_bps", "price", "spread_raw", "other_pmt"):
        df[num_col] = pd.to_numeric(df[num_col], errors="coerce")

    df["exec_ts"] = pd.to_datetime(df["exec_ts"], utc=True, errors="coerce")
    df["event_ts"] = pd.to_datetime(df["event_ts"], utc=True, errors="coerce")
    df["exp_dt"] = pd.to_datetime(df["exp_dt"], utc=True, errors="coerce")
    df["eff_dt"] = pd.to_datetime(df["eff_dt"], utc=True, errors="coerce")
    raw_eff_col = f"{RAW_EXTRA_PREFIX}Effective Date"
    if raw_eff_col in df.columns:
        fallback_eff = pd.to_datetime(df[raw_eff_col], utc=True, errors="coerce")
        df["eff_dt"] = df["eff_dt"].fillna(fallback_eff)
    df["report_date"] = df["report_date"].map(_normalize_report_date)

    for id_col in ("dissem_id", "orig_id"):
        df[id_col] = df[id_col].map(lambda v: v.strip() if isinstance(v, str) else v)
        df[id_col] = df[id_col].replace({"": np.nan, "nan": np.nan, "NaN": np.nan, "None": np.nan})

    # Sort chronologically by event_ts (fallback exec_ts); prefer populated report_date & extra native cols on ties
    extra_cols = [c for c in df.columns if c.startswith(RAW_EXTRA_PREFIX)]
    df["_sort_ts"] = df["event_ts"].fillna(df["exec_ts"])
    df["_has_rdate"] = df["report_date"].notna().astype("int8")
    df["_has_extra"] = df[extra_cols].notna().any(axis=1).astype("int8") if extra_cols else np.int8(0)
    df = df.sort_values(
        ["_sort_ts", "_has_rdate", "_has_extra"],
        ascending=[True, True, True],
        na_position="first",
        kind="mergesort",
    )

    has_id = df["dissem_id"].notna()
    df_with_id = df[has_id].drop_duplicates(subset=["dissem_id"], keep="last")
    df_no_id = df[~has_id]
    df = pd.concat([df_with_id, df_no_id], ignore_index=True).drop(columns=["_sort_ts", "_has_rdate", "_has_extra"])

    # Lifecycle hygiene:
    # - Hard-drop only EROR/CANC/CANCEL and rows superseded by EROR/CANC/CANCEL/CORR.
    # - Retain MODI, TERM, EXER, REVI as flagged `bilateral_action` rows (never superseding prior NEWT prints).
    # - Retain COMP/ETRM/NOVA and non-IMM blank-coupon rows as flagged `chum_bucket` rows.
    # - Price ONLY clean single-name NEWT/CORR executions (keep CORR even when Event Type is null/blank).
    supersede_actions = {"EROR", "CANC", "CANCEL", "CORR"}
    hard_drop_actions = {"EROR", "CANC", "CANCEL"}
    superseded_ids = set(df.loc[df["action"].isin(supersede_actions), "orig_id"].dropna())

    is_superseded = df["dissem_id"].isin(superseded_ids)
    is_hard_drop_action = df["action"].isin(hard_drop_actions)
    keep_mask = (~is_superseded) & (~is_hard_drop_action)

    excluded_mask = ~keep_mask
    excluded_lifecycle_count = int(excluded_mask.sum())
    excluded_by_action = (
        df.loc[excluded_mask, "action"].replace({"": "<BLANK>"}).value_counts().to_dict()
        if excluded_mask.any()
        else {}
    )
    excluded_by_action["SUPERSEDED"] = int(is_superseded.sum())

    df = df[keep_mask].copy()
    if df.empty:
        df.attrs["excluded_lifecycle_count"] = excluded_lifecycle_count
        df.attrs["excluded_lifecycle_by_action"] = {str(k): int(v) for k, v in excluded_by_action.items()}
        return df

    df = _resolve_issuers_two_pass(df)
    if df.empty:
        return df
    df = df.reset_index(drop=True)

    bilateral_actions = {"MODI", "TERM", "EXER", "REVI"}
    bilateral_events = {"TERM", "EXER"}
    chum_events = {"COMP", "ETRM", "NOVA"}
    is_bilateral = (df["action"].isin(bilateral_actions) | df["event_type"].isin(bilateral_events)).to_numpy(dtype=bool)
    is_imm_exp = df["exp_dt"].dt.day.eq(20) & df["exp_dt"].dt.month.isin([3, 6, 9, 12])
    is_chum_pre = (
        (~is_bilateral)
        & (df["event_type"].isin(chum_events) | (~(is_imm_exp | df["coupon_bps"].notna()))).to_numpy(dtype=bool)
    )
    eligible_mask = (~is_bilateral) & (~is_chum_pre)

    df["is_capped"] = df["notional_raw"].astype(str).str.contains(r"\+", na=False)
    df["notional"] = pd.to_numeric(
        df["notional_raw"].astype(str).str.replace(r"[,+]", "", regex=True), errors="coerce"
    )
    tenor_yrs = (df["exp_dt"] - df["exec_ts"]).dt.days / 365.25
    df["tenor_yrs"] = tenor_yrs.where((tenor_yrs > 0) & (tenor_yrs <= 30), np.nan)
    df["tenor_bucket"] = bucket_tenor(df["tenor_yrs"])
    df["trade_date"] = df["exec_ts"].dt.date
    notional_usd, _fx_to_usd, eff_fx = compute_notional_usd(df, spot_fx_to_usd=fx_rates_to_usd)
    df["notional_usd"] = notional_usd
    df.attrs["fx_rates_to_usd"] = eff_fx

    # Run portfolio burst neutralization ONLY on eligible prints so bilateral/chum rows cannot trigger false bursts
    if eligible_mask.any():
        elig_filtered = _filter_portfolio_bursts(df.loc[eligible_mask].copy())
        df.loc[eligible_mask, "other_pmt"] = elig_filtered["other_pmt"].values
        df.loc[eligible_mask, "spread_raw"] = elig_filtered["spread_raw"].values

    # Vectorized spread resolution
    n = len(df)
    par_bps = np.full(n, np.nan, dtype=float)
    src = np.full(n, "missing", dtype=object)

    # Allow audit-only direct quotes on bilateral rows, while strictly isolating them from anchors/UFRO pricing
    direct_scope = eligible_mask | is_bilateral
    price_vals = df["price"].values
    price_unit = df["price_unit"]
    m_bps = (
        direct_scope
        & price_unit.str.contains(BPS_UNIT_RE, na=False).values
        & np.isfinite(price_vals)
        & (price_vals > 0)
    )
    par_bps[m_bps] = price_vals[m_bps]
    src[m_bps] = "direct_bps"

    spread_vals = df["spread_raw"].values
    spread_unit = df["spread_unit"]
    is_monetary_spread = spread_unit.str.contains(MONETARY_UNIT_RE, na=False).values
    m_spr = direct_scope & (~m_bps) & (~is_monetary_spread) & np.isfinite(spread_vals) & (spread_vals > 0)
    if m_spr.any():
        spr_idx = np.where(m_spr)[0]
        sr = spread_vals[spr_idx]
        su = spread_unit.iloc[spr_idx]
        is_bps_unit = su.str.contains(BPS_UNIT_RE, na=False).values
        is_dec_unit = su.str.contains(DEC_UNIT_RE, na=False).values
        is_pct_unit = su.str.contains(PCT_UNIT_RE, na=False).values
        cpn_s = df["coupon_bps"].values[spr_idx]
        ten_s = df["tenor_yrs"].values[spr_idx]
        has_ufro_pmt = df["other_pmt"].notna().values[spr_idx] & (df["other_pmt"].fillna(0.0).values[spr_idx] != 0.0)
        understated_100x = (
            is_dec_unit
            & (~has_ufro_pmt)
            & np.isfinite(cpn_s)
            & (
                (sr <= 0.0005)
                | (np.isfinite(ten_s) & (ten_s >= 2.0) & (sr <= 0.0009))
                | ((cpn_s >= 300.0) & np.isfinite(ten_s) & (ten_s >= 2.0) & (sr <= 0.0010))
            )
        )
        resolved_spr = np.where(
            is_bps_unit,
            sr,
            np.where(
                is_dec_unit,
                np.where(understated_100x, sr * 1_000_000.0, np.where(sr < 1.0, sr * 10_000.0, sr)),
                np.where(is_pct_unit, sr * 100.0, np.where(sr < 1.0, sr * 10_000.0, sr)),
            ),
        )
        # Guard against points-upfront/100 misreported in Spread-Leg 1 when coupon is blank
        upf_ratio = df["other_pmt"].fillna(0.0).values[spr_idx] / np.maximum(
            df["notional"].fillna(0.0).values[spr_idx], 1.0
        )
        high_upf_guard = (
            np.isnan(cpn_s)
            & (
                ((upf_ratio > 0.015) & (resolved_spr <= (upf_ratio * 100.0 + 3.0)))
                | ((upf_ratio > 0.12) & (resolved_spr <= 100.0))
            )
        )
        pts = resolved_spr / 100.0
        spr_dates = df["trade_date"].iloc[spr_idx]
        spr_effs = df["eff_dt"].iloc[spr_idx] if "eff_dt" in df.columns else None
        acc100 = compute_isda_accrued_pct(spr_dates, np.full(len(spr_idx), 100.0), effective_dates=spr_effs)
        acc500 = compute_isda_accrued_pct(spr_dates, np.full(len(spr_idx), 500.0), effective_dates=spr_effs)
        err100 = np.minimum(np.abs(upf_ratio - np.abs(pts - acc100)), np.abs(upf_ratio - (pts + acc100)))
        err500 = np.minimum(np.abs(upf_ratio - np.abs(pts - acc500)), np.abs(upf_ratio - (pts + acc500)))
        exact_pts_upf = (
            np.isnan(cpn_s)
            & (upf_ratio > 0.001)
            & (resolved_spr <= 50.0)
            & (np.minimum(err100, err500) <= 0.0015)
        )
        looks_like_pts_upfront = high_upf_guard | exact_pts_upf
        valid_spr = spr_idx[~looks_like_pts_upfront]
        par_bps[valid_spr] = resolved_spr[~looks_like_pts_upfront]
        src[valid_spr] = "direct_spread"

    is_monetary_unit = price_unit.str.contains(MONETARY_UNIT_RE, na=False).values
    is_pct_or_blank = (price_unit == "").values | price_unit.str.contains(PCT_UNIT_RE, na=False).values
    m_px = (
        eligible_mask
        & (~m_bps)
        & (~m_spr)
        & (~is_monetary_unit)
        & is_pct_or_blank
        & df["price"].between(25, 125).values
    )
    if m_px.any():
        upf_px = (100.0 - df.loc[m_px, "price"].values) / 100.0
        solved_px = solve_par_spread_vec(
            upf_px,
            df.loc[m_px, "coupon_bps"].values,
            df.loc[m_px, "tenor_yrs"].values,
            r=risk_free_rate,
            recovery=recovery,
        )
        px_idx = np.where(m_px)[0]
        ok_px = np.isfinite(solved_px)
        par_bps[px_idx[ok_px]] = solved_px[ok_px]
        src[px_idx[ok_px]] = "clean_price"

    # Stamp bilateral rows BEFORE _resolve_ufro_spreads so they can never enter any anchor pool
    if is_bilateral.any():
        src[is_bilateral] = "bilateral_action"

    m_already_priced = np.isfinite(par_bps) | (~eligible_mask)
    exact_5m_fp, cap_basis = _resolve_ufro_spreads(
        df=df,
        par_bps=par_bps,
        src=src,
        m_already_priced=m_already_priced,
        risk_free_rate=risk_free_rate,
        recovery=recovery,
        ice_priors=ice_priors,
        fx_rates_to_usd=fx_rates_to_usd,
    )

    # Catch-all Chum Bucket flag for any uncalculable/corrupted non-bilateral print
    is_chum_final = is_chum_pre | (
        eligible_mask & ((src == "missing") | (~np.isfinite(par_bps)) | (par_bps <= 0))
    )
    if is_chum_final.any():
        par_bps[is_chum_final] = np.nan
        src[is_chum_final] = "chum_bucket"

    df["par_spread_bps"] = par_bps
    df["pricing_source"] = src
    df["exact_5m_fingerprint"] = exact_5m_fp
    df["capped_notional_basis"] = cap_basis
    df.attrs["excluded_lifecycle_count"] = excluded_lifecycle_count
    df.attrs["excluded_lifecycle_by_action"] = {str(k): int(v) for k, v in excluded_by_action.items()}
    df.attrs["bilateral_action_count"] = int(is_bilateral.sum())
    df.attrs["chum_bucket_count"] = int(is_chum_final.sum())
    return df


def parse_all_cds_csvs(
    paths: list[Path],
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    existing_archive: pd.DataFrame | None = None,
    ice_priors: dict[tuple[str, bool], tuple[float, float, float]] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Parse DTCC SEC Cumulative CDS CSV files, optionally merging with an existing Parquet archive."""
    new_raw = _load_raw_cds_frames(paths) if paths else pd.DataFrame(columns=ARCHIVE_RAW_COLS)

    parts: list[pd.DataFrame] = []
    if existing_archive is not None and not existing_archive.empty:
        arch = existing_archive.copy()
        for col in ARCHIVE_RAW_COLS:
            if col not in arch.columns:
                arch[col] = False if col == "is_sub" else np.nan
        arch_extra = [c for c in arch.columns if c.startswith(RAW_EXTRA_PREFIX)]
        arch_cols = list(ARCHIVE_RAW_COLS) + arch_extra
        if "issuer" in arch.columns:
            arch["_prev_issuer"] = arch["issuer"]
            arch_cols.append("_prev_issuer")
        parts.append(arch[arch_cols])
    if not new_raw.empty:
        new_extra = [c for c in new_raw.columns if c.startswith(RAW_EXTRA_PREFIX)]
        parts.append(new_raw[list(ARCHIVE_RAW_COLS) + new_extra])

    if not parts:
        return pd.DataFrame()

    combined = pd.concat(parts, ignore_index=True)
    return process_cds_dataframe(
        combined,
        risk_free_rate=risk_free_rate,
        recovery=recovery,
        ice_priors=ice_priors,
        fx_rates_to_usd=fx_rates_to_usd,
    )


def _valid_export_mask(df: pd.DataFrame) -> pd.Series:
    """Return mask of rows valid for dashboard JSON, raw export, and rolling archive storage.

    Allows null/NaN par_spread_bps for flagged non-chartable rows (bilateral_action, chum_bucket).
    """
    base = (
        df["issuer"].notna()
        & df["trade_date"].notna()
        & df["exec_ts"].notna()
        & df["pricing_source"].isin(SOURCE_ORDER)
    )
    spr = pd.to_numeric(df["par_spread_bps"], errors="coerce")
    has_spread = np.isfinite(spr) & (spr > 0)
    is_flagged_null_ok = df["pricing_source"].isin(FLAGGED_NULL_SPREAD_SOURCES)
    return base & (has_spread | is_flagged_null_ok)


def export_dashboard_json(
    df: pd.DataFrame,
    out_json: Path,
    days_back: int,
    files_processed: int,
    slice_meta: dict | None = None,
    fx_meta: dict | None = None,
) -> dict:
    """Export parsed CDS prints as compact columnar JSON for the static web dashboard."""
    valid = df[_valid_export_mask(df)].copy()

    if valid.empty:
        if out_json.exists():
            raise RuntimeError(
                f"Parsed 0 valid prints; refusing to overwrite existing {out_json}."
            )
        raise RuntimeError("Parsed 0 valid prints; cannot generate empty dashboard JSON.")

    valid = valid.sort_values(["exec_ts", "issuer"]).reset_index(drop=True)

    fx_m = fx_meta or {}
    if "notional_usd" in valid.columns:
        not_usd_series = pd.to_numeric(valid["notional_usd"], errors="coerce")
        eff_fx_rates = df.attrs.get("fx_rates_to_usd")
        if not isinstance(eff_fx_rates, dict) or not eff_fx_rates:
            _, _, eff_fx_rates = compute_notional_usd(valid, spot_fx_to_usd=fx_m.get("fx_rates_to_usd"))
    else:
        not_usd_series, _, eff_fx_rates = compute_notional_usd(
            valid, spot_fx_to_usd=fx_m.get("fx_rates_to_usd")
        )

    issuers = sorted(valid["issuer"].unique().tolist())
    issuer_idx_map = {name: idx for idx, name in enumerate(issuers)}

    date_strs = valid["trade_date"].map(lambda d: d.isoformat())
    dates = sorted(date_strs.unique().tolist())
    date_idx_map = {d: idx for idx, d in enumerate(dates)}

    tenor_idx_map = {t: idx for idx, t in enumerate(TENOR_ORDER)}
    src_idx_map = {s: idx for idx, s in enumerate(SOURCE_ORDER)}

    ts_epoch = (valid["exec_ts"].astype("int64") // 1_000_000_000).tolist()
    notional_m = [
        round(float(v) / 1_000_000.0, 3) if pd.notna(v) and np.isfinite(float(v)) and float(v) > 0 else None
        for v in not_usd_series.tolist()
    ]
    coupons = [
        round(float(v), 1) if pd.notna(v) and np.isfinite(v) else None
        for v in valid["coupon_bps"].tolist()
    ]

    src_counts = {s: int((valid["pricing_source"] == s).sum()) for s in SOURCE_ORDER}
    s_meta = slice_meta or {}

    rdate_norm = (
        valid["report_date"].map(_normalize_report_date)
        if "report_date" in valid.columns
        else pd.Series([np.nan] * len(valid), index=valid.index)
    )
    rdate_strs = [v if isinstance(v, str) and v else "" for v in rdate_norm.tolist()]
    report_dates = sorted({v for v in rdate_strs if v})
    rdate_idx_map = {d: idx for idx, d in enumerate(report_dates)}

    report_min_date: str | None = None
    report_max_date: str | None = None
    r_dates_norm = [v for v in rdate_strs if v]
    if r_dates_norm:
        report_max_date = max(r_dates_norm)
        slice_dt_norm = _normalize_report_date(s_meta.get("slice_date"))
        if isinstance(slice_dt_norm, str) and slice_dt_norm > report_max_date:
            report_max_date = slice_dt_norm
        if len(r_dates_norm) / len(valid) >= 0.90:
            report_min_date = min(r_dates_norm)

    payload = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "days_back": int(days_back),
            "min_date": dates[0],
            "max_date": dates[-1],
            "report_min_date": report_min_date,
            "report_max_date": report_max_date,
            "total_prints": int(len(valid)),
            "total_issuers": int(len(issuers)),
            "files_processed": int(files_processed),
            "slice_date": s_meta.get("slice_date"),
            "slice_count": int(s_meta.get("slice_count") or 0),
            "core_issuers": sorted(AI_WATCHLIST.keys()),
            "tenors": TENOR_ORDER,
            "sources": SOURCE_ORDER,
            "source_counts": src_counts,
            "fx_rates_to_usd": eff_fx_rates,
            "fx_source": fx_m.get("fx_source"),
            "fx_as_of": fx_m.get("fx_as_of"),
        },
        "issuers": issuers,
        "dates": dates,
        "report_dates": report_dates,
        "cols": {
            "i": [issuer_idx_map[x] for x in valid["issuer"].tolist()],
            "d": [date_idx_map[x] for x in date_strs.tolist()],
            "rd": [rdate_idx_map.get(x, -1) for x in rdate_strs],
            "ts": ts_epoch,
            "t": [tenor_idx_map.get(x, -1) for x in valid["tenor_bucket"].tolist()],
            "s": [
                round(float(x), 2) if pd.notna(x) and np.isfinite(float(x)) and float(x) > 0 else None
                for x in pd.to_numeric(valid["par_spread_bps"], errors="coerce").tolist()
            ],
            "n": notional_m,
            "c": coupons,
            "src": [src_idx_map[x] for x in valid["pricing_source"].tolist()],
            "cap": [1 if bool(x) else 0 for x in valid["is_capped"].tolist()],
        },
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    tmp_json = out_json.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_json, out_json)
    return payload


def export_raw_prints_json(df: pd.DataFrame, out_json: Path) -> dict:
    """Export all valid CDS prints with original DTCC CSV columns as compact dictionary-encoded JSON."""
    valid = df[_valid_export_mask(df)].copy()

    if valid.empty:
        if out_json.exists():
            raise RuntimeError(
                f"Parsed 0 valid prints; refusing to overwrite existing {out_json}."
            )
        raise RuntimeError("Parsed 0 valid prints; cannot generate empty raw prints JSON.")

    valid = valid.sort_values(["exec_ts", "issuer"], ascending=[False, True]).reset_index(drop=True)

    dicts: dict[str, list[str]] = {}
    cols_out: dict[str, list] = {}

    def _encode_dict(col_name: str, values: list[str]) -> None:
        uniq = sorted(set(values))
        idx_map = {v: i for i, v in enumerate(uniq)}
        dicts[col_name] = uniq
        cols_out[col_name] = [idx_map[v] for v in values]

    dict_cols = (
        "issuer",
        "report_date",
        "action",
        "event_type",
        "tenor_bucket",
        "pricing_source",
        "capped_notional_basis",
        "notional_raw",
        "notional_ccy",
        "other_pmt_type",
        "other_pmt_ccy",
        "spread_unit",
        "price_unit",
        "asset_name",
        "upi_underlier",
        "underlier_id",
        "ref_entity",
        "product_name",
        "upi",
    )
    for c in dict_cols:
        if c in valid.columns:
            vals = [str(v).strip() if pd.notna(v) else "" for v in valid[c].tolist()]
        else:
            vals = [""] * len(valid)
        _encode_dict(c, vals)

    if "exp_dt" in valid.columns:
        exp_ts = pd.to_datetime(valid["exp_dt"], utc=True, errors="coerce")
        exp_vals = [v.strftime("%Y-%m-%d") if pd.notna(v) else "" for v in exp_ts]
    else:
        exp_vals = [""] * len(valid)
    _encode_dict("exp_dt", exp_vals)

    cols_out["exec_ts"] = (valid["exec_ts"].astype("int64") // 1_000_000_000).tolist()
    if "event_ts" in valid.columns:
        ev_ts = pd.to_datetime(valid["event_ts"], utc=True, errors="coerce")
        cols_out["event_ts"] = [int(v.value // 1_000_000_000) if pd.notna(v) else None for v in ev_ts]
    else:
        cols_out["event_ts"] = [None] * len(valid)

    num_specs = (
        ("par_spread_bps", 2),
        ("tenor_yrs", 2),
        ("coupon_bps", 1),
        ("other_pmt", 2),
        ("spread_raw", 6),
        ("price", 4),
    )
    for nc, dec in num_specs:
        if nc in valid.columns:
            cols_out[nc] = [
                round(float(v), dec) if pd.notna(v) and np.isfinite(float(v)) else None
                for v in pd.to_numeric(valid[nc], errors="coerce").tolist()
            ]
        else:
            cols_out[nc] = [None] * len(valid)

    if "notional_usd" in valid.columns:
        not_usd_raw = pd.to_numeric(valid["notional_usd"], errors="coerce")
    else:
        not_usd_raw, _, _ = compute_notional_usd(valid)
    cols_out["notional_usd_m"] = [
        round(float(v) / 1_000_000.0, 3) if pd.notna(v) and np.isfinite(float(v)) and float(v) > 0 else None
        for v in not_usd_raw.tolist()
    ]

    cols_out["is_capped"] = [1 if bool(v) else 0 for v in valid["is_capped"].fillna(False).tolist()]
    if "exact_5m_fingerprint" in valid.columns:
        cols_out["exact_5m_fingerprint"] = [
            1 if bool(v) else 0 for v in valid["exact_5m_fingerprint"].fillna(False).tolist()
        ]
    else:
        cols_out["exact_5m_fingerprint"] = [0] * len(valid)
    if "is_sub" in valid.columns:
        cols_out["is_sub"] = [1 if bool(v) else 0 for v in valid["is_sub"].fillna(False).tolist()]
    else:
        cols_out["is_sub"] = [0] * len(valid)

    for sc in ("dissem_id", "orig_id"):
        if sc in valid.columns:
            cols_out[sc] = [str(v).strip() if pd.notna(v) else "" for v in valid[sc].tolist()]
        else:
            cols_out[sc] = [""] * len(valid)

    extra_native_cols: list[dict[str, str]] = []
    for col_key in valid.columns:
        if not col_key.startswith(RAW_EXTRA_PREFIX):
            continue
        vals = [str(v).strip() if pd.notna(v) else "" for v in valid[col_key].tolist()]
        if not any(vals):
            continue
        _encode_dict(col_key, vals)
        extra_native_cols.append({"key": col_key, "label": col_key[len(RAW_EXTRA_PREFIX):]})

    payload = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_prints": int(len(valid)),
            "total_issuers": int(valid["issuer"].nunique()),
        },
        "extra_native_cols": extra_native_cols,
        "dicts": dicts,
        "cols": cols_out,
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    tmp_json = out_json.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_json, out_json)
    return payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build DTCC CDS dashboard dataset.")
    parser.add_argument("--days-back", type=int, default=90, help="Calendar lookback days (default: 90)")
    parser.add_argument("--cache-dir", type=Path, default=Path("cache"), help="Cache directory for ZIPs/CSVs")
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path("site/data/cds_data.json"),
        help="Output path for static dashboard JSON",
    )
    parser.add_argument(
        "--out-raw-json",
        type=Path,
        default=None,
        help="Optional output path for raw prints JSON (default: sibling raw_prints.json next to --out-json)",
    )
    parser.add_argument(
        "--archive-parquet",
        type=Path,
        default=None,
        help="Optional persistent rolling Parquet archive to load, merge, and update atomically",
    )
    parser.add_argument("--out-parquet", type=Path, default=None, help="Optional Parquet output path")
    parser.add_argument("--include-slices", action="store_true", help="Overlay intraday DTCC slice reports on top of cumulative data")
    parser.add_argument(
        "--slices-only",
        action="store_true",
        help="Fast intraday refresh: reuse existing --archive-parquet without downloading new cumulative reports or mutating the archive",
    )
    parser.add_argument("--skip-download", action="store_true", help="Only parse already-cached CSV files")
    parser.add_argument("--risk-free-rate", type=float, default=0.042, help="Flat risk-free rate (default: 0.042)")
    parser.add_argument("--recovery", type=float, default=0.40, help="Assumed recovery rate (default: 0.40)")
    return parser.parse_args(argv)


def _write_parquet_atomic(df: pd.DataFrame, out_path: Path) -> None:
    """Write DataFrame atomically to Parquet with zstd compression (snappy fallback)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".parquet.tmp")
    try:
        df.to_parquet(tmp_path, index=False, compression="zstd")
    except Exception:
        df.to_parquet(tmp_path, index=False, compression="snappy")
    os.replace(tmp_path, out_path)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    fx_rates, fx_source, fx_as_of = fetch_spot_fx_rates_to_usd(
        cache_dir=args.cache_dir, allow_network=not args.skip_download
    )
    print(f"FX rates loaded: source={fx_source}, currencies={len(fx_rates)}, as_of={fx_as_of}")

    existing_archive: pd.DataFrame | None = None
    if args.archive_parquet is not None and args.archive_parquet.exists():
        existing_archive = pd.read_parquet(args.archive_parquet)
        print(f"Loaded rolling archive: {len(existing_archive):,} rows from {args.archive_parquet}")

    use_slices = args.include_slices or args.slices_only
    run_slices_only = args.slices_only and (existing_archive is not None and not existing_archive.empty)

    if run_slices_only:
        csv_files: list[Path] = []
        base_df = existing_archive
    else:
        if args.skip_download:
            csv_dir = args.cache_dir / "csvs"
            csv_files = _filter_csvs_by_window(list(csv_dir.glob("*.csv")), args.days_back, get_eastern_today())
        else:
            csv_files = download_dtcc_reports(args.cache_dir, days_back=args.days_back)

        if not csv_files and (existing_archive is None or existing_archive.empty) and not use_slices:
            print("Error: no CSV files available to parse and no existing archive.", file=sys.stderr)
            return 1
        if not csv_files and existing_archive is not None and not existing_archive.empty:
            print("Notice: no new cumulative CSVs in window; rebuilding from existing rolling archive.")

        base_df = parse_all_cds_csvs(
            csv_files,
            risk_free_rate=args.risk_free_rate,
            recovery=args.recovery,
            existing_archive=existing_archive,
            fx_rates_to_usd=fx_rates,
        )

        if args.archive_parquet is not None and not base_df.empty:
            arch_valid = base_df[_valid_export_mask(base_df)].copy()
            if arch_valid.empty:
                print("Error: 0 valid prints after merge; refusing to overwrite rolling archive.", file=sys.stderr)
                return 1
            _write_parquet_atomic(arch_valid, args.archive_parquet)
            arch_mb = args.archive_parquet.stat().st_size / (1024.0 * 1024.0)
            print(f"Updated rolling archive: {len(arch_valid):,} rows -> {args.archive_parquet} ({arch_mb:.2f} MB)")

    slice_meta = {"slice_date": None, "slice_count": 0}
    if use_slices:
        if args.skip_download:
            slice_csvs, slice_meta = _collect_cached_slices(args.cache_dir)
        else:
            slice_csvs, slice_meta = download_dtcc_slices(args.cache_dir)
        if slice_csvs:
            final_df = parse_all_cds_csvs(
                slice_csvs,
                risk_free_rate=args.risk_free_rate,
                recovery=args.recovery,
                existing_archive=base_df,
                fx_rates_to_usd=fx_rates,
            )
        else:
            final_df = base_df
    else:
        final_df = base_df

    if final_df.empty:
        print("Error: parsed DataFrame is empty.", file=sys.stderr)
        return 1

    if args.out_parquet is not None:
        _write_parquet_atomic(final_df, args.out_parquet)

    payload = export_dashboard_json(
        final_df,
        out_json=args.out_json,
        days_back=args.days_back,
        files_processed=len(csv_files),
        slice_meta=slice_meta,
        fx_meta={"fx_source": fx_source, "fx_as_of": fx_as_of, "fx_rates_to_usd": fx_rates},
    )
    meta = payload["meta"]
    size_kb = args.out_json.stat().st_size / 1024.0
    rep_info = (
        f", reports={meta['report_min_date']}..{meta['report_max_date']}"
        if meta.get("report_min_date") and meta.get("report_max_date")
        else ""
    )
    print(
        f"Exported {meta['total_prints']:,} prints across {meta['total_issuers']:,} issuers "
        f"({meta['min_date']}..{meta['max_date']}{rep_info}, slices={meta['slice_count']}) -> {args.out_json} ({size_kb:,.1f} KB)"
    )

    out_raw_json = args.out_raw_json or args.out_json.with_name("raw_prints.json")
    raw_payload = export_raw_prints_json(final_df, out_json=out_raw_json)
    raw_mb = out_raw_json.stat().st_size / (1024.0 * 1024.0)
    print(
        f"Exported {raw_payload['meta']['total_prints']:,} raw prints -> {out_raw_json} ({raw_mb:.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
