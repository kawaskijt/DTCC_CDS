"""Download, parse, and export DTCC SEC Cumulative CDS Reports for the static dashboard."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
import html
import io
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

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
from build_ice_reference_map import load_ice_reference_map  # noqa: E402
from issuer_taxonomy import (  # noqa: E402
    DEBT_STACK_OVERRIDES,
    build_issuer_taxonomy_payload,
    build_taxonomy_metadata,
    get_quoting_recovery,
    resolve_entity_key,
)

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
    r"^(?:NO NAME OBTAINABLE|BASKET|"
    r"(?:BD|NT|DEB(?:ENTURE)?|DTD|U\s*S\s+NT)(?:\s|$)|"
    r"BOND\b.*|NOTES?|LOAN|TRANCHE|INDEX|GOVT|"
    r"TREASURY(?:\s+(?:FINANCIAL\s+BILLS?|GILT)\b.*|$)|"
    r"GOVERNMENT\s+BONDS?\b.*|"
    r"CONVERTIBLE\s+(?:USD|EUR|GBP|CHF|JPY)\b.*|"
    r"INT-BEARING\s+GOVT\b.*|"
    r"CDS\s+(?:USD|EUR|GBP|JPY|CHF)\b.*|"
    r"(?:SR|SUB|JR|GTD|GLOBAL|SHORT TERM|MEDIUM TERM|FIXED|FLTG|VAR|CONV|SECD|UNSECD|MTN|CALL|PUT|BORROWER|REGS)\b.*|"
    r"(?:1ST|2ND|3RD)\s+(?:LIEN|MTG|MORTGAGE|PRIOR|PRIORITY)\b.*|"
    r"\d+(?:[.,]\d+|\s+\d+/\d+)?\s*(?:%|PCT(?:\b|\d)).*|"
    r".*\b(?:EMTN|OBL\.?\s*LINEAIRES)\b.*|"
    r"US\$\s+.*|"
    r"(?:USD|EUR|GBP|JPY|CHF|CAD|AUD)\s+(?:[\d.,]+|FL\.?R\b|SR\b|SUB\b|FRN\b).*|"
    r"[A-Z]{2}[A-Z0-9]{9}\d|[0-9A-Z]{9}|[A-Z0-9]{6})$",
    re.I,
)
PLACEHOLDER_ID_RE = re.compile(r"^XS(?:(?:SNR|SUB|NO|LAC)REFOBL|NOSRO|UNKNOWN)", re.I)
DUMMY_PACKAGE_PRICES = {"0.000005", "0.000001", "9.9999999999"}

_SKIP_ID_TOKENS = frozenset({"TRUE", "FALSE", "NAN", "NONE", "NULL"})
_CDS_CONTRACT_SUFFIX_RE = re.compile(r"\bCDS\s+(?:USD|EUR|GBP|JPY|CHF)\b", re.I)
_BOND_DESC_RE = re.compile(
    r"(?:"
    r"\s+\d+(?:[.,]\d+|\s+\d+/\d+)?\s+\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}\b|"
    r"\s+\d+(?:[.,]\d+|\s+\d+/\d+)?\s+\d{2}/\d{2}/\d{2,4}\b|"
    r"\s+\d+(?:[.,]\d+)?\s*(?:%|PCT(?:\b|\d))|"
    r"/\s*(?:\d|SR\b|SUB\b|MTN\b|VAREMTN\b|VAR\b)|"
    r"(?:Med\.-?Term\s+Nts|Medium\s+Term\s+Notes|Wandelanleihe|FLR-(?:Sub\.)?MTN|Sub\.FLR-MTN|"
    r"TIER\s+2\s+NOTES|OBBLIGAZIONI\s+STRUTTURATE|MUENCH\.RUECKV\.UANL|Fix/Float\s+Perpetual|"
    r"\bFRN\s+\d{1,2}\s+[A-Z]{3}\s+\d{4}\b)|"
    r"^TURKIYE\s+GOVERNMENT\s+INTERNATIONAL\s+BO"
    r")",
    re.I,
)
_SPECIFIC_BOND_TITLE_RE = re.compile(
    r"(?:DTD\s+\d|\d[.,]\d+\s*(?:%|PCT)|\d\s+\d/\d\s*%|\bEMTN\b|\b\d{6,8}\b)",
    re.I,
)
_GENERIC_BOND_TITLES = frozenset(
    {
        "SR NT",
        "SR NT 144A",
        "SR SECD NT",
        "SR SECD NT 144A",
        "SR SECD NT REG S",
        "NT",
        "NT 144A",
        "NT REG S",
        "BD",
        "BD 144A",
        "BOND",
        "GLOBAL BD",
        "US$ GLOBAL BD",
    }
)
_STRIPPED_ALIAS_MAP: dict[str, str] = {
    "AF KLM": "AIR FRANCE - KLM",
    "EUTELSTAT": "EUTELSAT",
    "STATEGRID": "State Grid Corporation of China",
    "CHINE": "People's Republic of China",
}
_BOND_PREFIX_STRIP_RE = re.compile(
    r"(?:"
    r"/.*$|"
    r"\s+\d+(?:[.,]\d+|\s+\d+/\d+)?\s*(?:%|PCT(?:\b|\d)).*$|"
    r"\s+\d+(?:[.,]\d+|\s+\d+/\d+)?\s+(?:\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}|\d{2}/\d{2}/\d{2,4}).*$|"
    r"\s+\d+(?:[.,]\d+)?\s+Fix/Float\s+Perpetual.*$|"
    r"\s+FRN\s+\d{1,2}\s+[A-Z]{3}\s+\d{4}.*$|"
    r"\s+(?:Med\.-?Term\s+Nts|Medium\s+Term\s+Notes|FLR-(?:Sub\.)?MTN|Sub\.FLR-MTN|TIER\s+2\s+NOTES).*$|"
    r"(?:Med\.-?Term\s+Nts|Medium\s+Term\s+Notes|Wandelanleihe|FLR-(?:Sub\.)?MTN|Sub\.FLR-MTN).*$"
    r")",
    re.I,
)
_SOV_MONTHS_NL = r"(?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december)"
_SOV_MONTHS_EN = r"(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)"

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
    "lifecycle_unpriced",
    "chum_bucket",
]
FLAGGED_NULL_SPREAD_SOURCES = {"bilateral_action", "lifecycle_unpriced", "chum_bucket"}
FLAG_SUBFLAG_ORDER: tuple[tuple[str, str], ...] = (
    # Unpriced Prints (lifecycle_unpriced) — benign / non-price-forming scenarios (multi-match allowed)
    ("unpriced:nova", "Unpriced Novation"),
    ("unpriced:clrg", "Unpriced Clearing Leg (CLRG)"),
    ("unpriced:tiny_notional", "Tiny / Dummy Notional"),
    ("unpriced:zero_fee", "Explicit Zero Fee & No Quote"),
    ("unpriced:expired", "Already Expired"),
    ("unpriced:blank_std_cpn", "Blank-Fee Std Coupon"),
    ("unpriced:blank_quote", "Blank-Quote / Non-IMM"),
    ("unpriced:portfolio_burst", "Portfolio Burst Allocation"),
    # Bilateral Action Type (bilateral_action)
    ("bilateral:modi", "Modification (MODI)"),
    ("bilateral:term", "Termination (TERM)"),
    ("bilateral:exer", "Exercise (EXER)"),
    ("bilateral:revi", "Revival (REVI)"),
    ("bilateral:uwin", "Unwind (UWIN)"),
    ("bilateral:nova_split", "Novation / Split-Lot Stub"),
    # Chum Bucket diagnostics (chum_bucket)
    ("chum:comp", "Compression (COMP/ETRM)"),
    ("chum:small_notional", "Sub-$50k Notional"),
    ("chum:non_ufro_fee", "Non-UFRO Fee Type"),
    ("chum:ultra_short", "Ultra-Short (<18d)"),
    ("chum:monetary_spread", "Monetary Spread Unit"),
    ("chum:blank_cpn_ufro", "Blank-Coupon UFRO"),
    ("chum:infeasible", "Infeasible / Unresolved Quote"),
)
FLAG_SUBFLAG_LABELS: dict[str, str] = dict(FLAG_SUBFLAG_ORDER)
DEFAULT_ICE_DIR = Path("data/ice_settlements")

NON_CDS_LOCAL_CCYS = {"ZMW", "NGN", "EGP", "ILS", "CLP", "CLF", "BRL", "UGX", "INR", "CNY"}
NON_CDS_TRS_RE = re.compile(
    r"\b(?:TRS|TRS-[12]L|TR-TL|COV-LITE|FLSO|FLFO|TERM\s+[AB12]|IDX[- ]LKD|REAL\s+RETURN|"
    r"TREASURY\s+BILLS?|OMO\s+BILL|REGISTEREDGOVTBONDS)\b",
    re.I,
)
LIEN_NOTE_RE = re.compile(r"\b(?:1ST\s+LIEN|2ND\s+LIEN)\b", re.I)
LOAN_ID_TOKEN_RE = re.compile(r"^(?:LX|BL)\d+", re.I)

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


def get_eastern_now() -> datetime:
    """Return current datetime in US Eastern time with a fixed EST fallback."""
    try:
        tz = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        tz = timezone(timedelta(hours=-5))
    return datetime.now(tz)


def get_eastern_today() -> date:
    """Return today's date in US Eastern time with a fixed EST fallback."""
    return get_eastern_now().date()


def build_slice_http_session() -> requests.Session:
    """Create a fast pooled requests Session tuned for intraday DTCC slice downloads."""
    retry = Retry(
        total=1,
        backoff_factor=0.3,
        status_forcelist=[429, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=retry)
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


def download_dtcc_reports(
    cache_dir: Path,
    days_back: int = 90,
    include_today: bool = False,
    today_retry_seconds: int = 0,
) -> list[Path]:
    """Download weekday DTCC cumulative CDS ZIPs into cache_dir and return CSV paths in window."""
    zip_dir = cache_dir / "zips"
    csv_dir = cache_dir / "csvs"
    zip_dir.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)

    today_et = get_eastern_today()
    session = build_http_session()
    downloaded = 0
    failed: dict[int | str, int] = {}

    start_offset = 0 if include_today else 1
    for offset in range(start_offset, days_back + 1):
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
            if not ok and offset == 0 and today_retry_seconds > 0:
                delay = min(30.0, max(1.0, float(today_retry_seconds) / 3.0))
                for attempt in range(3):
                    print(
                        f"[info] Today's cumulative report ({dt.isoformat()}) not ready ({status}); "
                        f"retrying in {delay:.0f}s (attempt {attempt + 1}/3)."
                    )
                    time.sleep(delay)
                    ok, status = _download_single_zip(session, url, zip_path)
                    if ok:
                        break
            else:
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


def _prev_weekday(d: date) -> date:
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


def _next_weekday(d: date) -> date:
    cur = d + timedelta(days=1)
    while cur.weekday() >= 5:
        cur += timedelta(days=1)
    return cur


def _empty_slices_df() -> pd.DataFrame:
    df = pd.DataFrame(columns=list(ARCHIVE_RAW_COLS) + ["slice_date", "slice_seq"])
    df["slice_seq"] = df["slice_seq"].astype("int64")
    return df


def _write_json_atomic(payload: dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_path, out_path)


def _archive_max_report_date(df: pd.DataFrame | None) -> str | None:
    if df is None or df.empty or "report_date" not in df.columns:
        return None
    norm = df["report_date"].map(_normalize_report_date)
    vals = [v for v in norm.tolist() if isinstance(v, str) and v]
    return max(vals) if vals else None


def _determine_active_slice_dates(
    now_et: datetime,
    archive_max_report_date: str | None,
    cache_dir: Path,
) -> list[date]:
    """Return weekday DTCC slice dates not yet covered by a cumulative EOD report."""
    today_et = now_et.date()
    candidates: list[date] = []
    if today_et.weekday() < 5:
        candidates.extend([_prev_weekday(today_et), today_et])
    else:
        candidates.append(_prev_weekday(today_et))

    # DTCC starts publishing next-business-day slices shortly after 7:15 PM ET (e.g. 7:23 PM EST)
    if now_et.hour >= 19 and today_et.weekday() in (0, 1, 2, 3, 6):
        candidates.append(_next_weekday(today_et))

    seen: set[date] = set()
    active: list[date] = []
    zip_dir = cache_dir / "zips"
    for dt in sorted(candidates):
        if dt in seen:
            continue
        seen.add(dt)
        dt_iso = dt.isoformat()
        if archive_max_report_date is not None and dt_iso <= archive_max_report_date:
            continue
        if (zip_dir / f"SEC_CUMULATIVE_CREDITS_{dt:%Y_%m_%d}.zip").exists():
            continue
        active.append(dt)
    return active


def _build_slice_validation_summary(days_state: dict[str, dict], timed_out_any: bool = False) -> tuple[str | None, int, dict]:
    """Compute aggregate slice_date, slice_count, and validation dict across active slice days."""
    active_items = [
        (dt_iso, info)
        for dt_iso, info in sorted(days_state.items())
        if int(info.get("max_seen_seq") or 0) > 0 or int(info.get("total_fetched") or 0) > 0
    ]
    if not active_items:
        return None, 0, {
            "status": "partial_timeout" if timed_out_any else "none",
            "complete": not timed_out_any,
            "timed_out": bool(timed_out_any),
            "slice_date": None,
            "max_seen_seq": 0,
            "latest_contiguous_seq": 0,
            "total_fetched": 0,
            "missing_count": 0,
            "missing_seqs": [],
            "active_days": {},
        }

    latest_date, latest_info = active_items[-1]
    all_missing_count = sum(len(info.get("missing_seqs") or []) for _, info in active_items)
    any_timed_out = timed_out_any or any(bool(info.get("timed_out")) for _, info in active_items)
    all_complete = all(bool(info.get("complete", False)) for _, info in active_items) and (not any_timed_out)

    if all_complete:
        status = "ok"
    elif any_timed_out:
        status = "partial_timeout"
    else:
        status = "gap_detected"

    latest_missing = [int(x) for x in (latest_info.get("missing_seqs") or [])]
    active_days_summary = {
        dt_iso: {
            "status": str(info.get("status") or "none"),
            "complete": bool(info.get("complete", False)),
            "timed_out": bool(info.get("timed_out", False)),
            "max_seen_seq": int(info.get("max_seen_seq") or 0),
            "latest_contiguous_seq": int(info.get("latest_contiguous_seq") or 0),
            "total_fetched": int(info.get("total_fetched") or 0),
            "missing_count": len(info.get("missing_seqs") or []),
            "missing_seqs": [int(x) for x in (info.get("missing_seqs") or [])[:50]],
        }
        for dt_iso, info in active_items
    }

    summary = {
        "status": status,
        "complete": bool(all_complete),
        "timed_out": bool(any_timed_out),
        "slice_date": latest_date,
        "max_seen_seq": int(latest_info.get("max_seen_seq") or 0),
        "latest_contiguous_seq": int(latest_info.get("latest_contiguous_seq") or 0),
        "total_fetched": int(latest_info.get("total_fetched") or 0),
        "missing_count": int(all_missing_count),
        "missing_seqs": latest_missing[:50] if latest_missing else [
            int(x) for _, info in active_items for x in (info.get("missing_seqs") or [])
        ][:50],
        "active_days": active_days_summary,
    }
    return latest_date, int(latest_info.get("total_fetched") or 0), summary


def erase_superseded_slices(
    slices_parquet: Path | None,
    slice_state_json: Path | None,
    cache_dir: Path | None,
    max_completed_date: str | None,
) -> int:
    """Erase cached slice folders, Parquet rows, and state entries <= max_completed_date."""
    erased_days = 0
    if cache_dir is not None:
        slices_root = cache_dir / "slices"
        zip_dir = cache_dir / "zips"
        if slices_root.exists():
            for sub in list(slices_root.iterdir()):
                if not sub.is_dir():
                    continue
                m = DATE_RE.search(sub.name)
                if not m:
                    continue
                folder_dt = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                folder_iso = folder_dt.isoformat()
                cum_zip = zip_dir / f"SEC_CUMULATIVE_CREDITS_{folder_dt:%Y_%m_%d}.zip"
                if cum_zip.exists() or (max_completed_date is not None and folder_iso <= max_completed_date):
                    shutil.rmtree(sub, ignore_errors=True)
                    erased_days += 1

    if max_completed_date is not None and slices_parquet is not None and slices_parquet.exists():
        try:
            sdf = pd.read_parquet(slices_parquet)
        except Exception:
            sdf = _empty_slices_df()
        if not sdf.empty and "slice_date" in sdf.columns:
            keep = sdf["slice_date"].astype(str) > max_completed_date
            if not keep.all():
                kept_df = sdf.loc[keep].reset_index(drop=True)
                if kept_df.empty:
                    kept_df = _empty_slices_df()
                _write_parquet_atomic(kept_df, slices_parquet)
        elif sdf.empty:
            _write_parquet_atomic(_empty_slices_df(), slices_parquet)

    if max_completed_date is not None and slice_state_json is not None and slice_state_json.exists():
        try:
            state = json.loads(slice_state_json.read_text(encoding="utf-8"))
        except Exception:
            state = {}
        days = dict(state.get("days") or {})
        removed = [d for d in list(days.keys()) if d <= max_completed_date]
        for d in removed:
            days.pop(d, None)
            erased_days += 1
        state["days"] = days
        latest_date, latest_cnt, validation = _build_slice_validation_summary(days)
        state["active_date"] = latest_date
        state["slice_count"] = latest_cnt
        state["validation"] = validation
        if removed:
            state["data_changed"] = True
        _write_json_atomic(state, slice_state_json)

    return erased_days


def load_cached_slice_dataset(
    slices_parquet: Path | None,
    slice_state_json: Path | None,
) -> tuple[pd.DataFrame, dict]:
    """Load persisted today_slices.parquet and slice_state.json metadata without network access."""
    slice_df = _empty_slices_df()
    if slices_parquet is not None and slices_parquet.exists():
        try:
            slice_df = pd.read_parquet(slices_parquet)
        except Exception:
            slice_df = _empty_slices_df()

    state: dict = {}
    if slice_state_json is not None and slice_state_json.exists():
        try:
            state = json.loads(slice_state_json.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    days = dict(state.get("days") or {})
    latest_date, latest_cnt, validation = _build_slice_validation_summary(days)
    meta = {
        "slice_date": latest_date,
        "slice_count": latest_cnt,
        "new_slices_pulled": 0,
        "data_changed": False,
        "validation": validation,
    }
    return slice_df, meta


def sync_intraday_slices(
    cache_dir: Path,
    slices_parquet: Path | None = None,
    slice_state_json: Path | None = None,
    archive_max_report_date: str | None = None,
    now_et: datetime | None = None,
    max_workers: int = 12,
    time_budget_sec: float = 120.0,
    trigger: str = "auto",
    session: requests.Session | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Incrementally sync DTCC intraday slices newest-first, tracking contiguous seqs and gaps."""
    now_et = now_et or get_eastern_now()
    erase_superseded_slices(slices_parquet, slice_state_json, cache_dir, archive_max_report_date)

    slice_df = _empty_slices_df()
    if slices_parquet is not None and slices_parquet.exists():
        try:
            slice_df = pd.read_parquet(slices_parquet)
        except Exception:
            slice_df = _empty_slices_df()

    state: dict = {}
    if slice_state_json is not None and slice_state_json.exists():
        try:
            state = json.loads(slice_state_json.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    days_state: dict[str, dict] = dict(state.get("days") or {})
    prev_missing_snapshot = {
        d: list(info.get("missing_seqs") or []) for d, info in sorted(days_state.items())
    }

    started_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t_start = time.monotonic()

    active_dates = _determine_active_slice_dates(now_et, archive_max_report_date, cache_dir)
    # Remove any inactive days already superseded in memory
    active_isos = {d.isoformat() for d in active_dates}
    if archive_max_report_date is not None:
        days_state = {d: info for d, info in days_state.items() if d > archive_max_report_date}

    tls = threading.local()

    def _get_session() -> requests.Session:
        if session is not None:
            return session
        sess = getattr(tls, "session", None)
        if sess is None:
            sess = build_slice_http_session()
            tls.session = sess
        return sess

    def _fetch_and_parse_one(dt: date, seq: int) -> tuple[str, pd.DataFrame | None]:
        url = SLICE_API_FMT.format(y=dt.year, m=dt.month, d=dt.day, seq=seq)
        try:
            resp = _get_session().get(url, timeout=(4, 12))
        except requests.RequestException:
            return "error", None
        if resp.status_code == 404:
            return "not_found", None
        if resp.status_code != 200:
            return "error", None
        content = getattr(resp, "content", b"")
        if not content or not content.startswith(b"PK"):
            return "error", None
        try:
            with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
                csv_members = [m for m in zf.namelist() if m.lower().endswith(".csv") and not m.endswith("/")]
                if not csv_members:
                    return "error", None
                member_frames: list[pd.DataFrame] = []
                for member in csv_members:
                    parsed = _parse_single_cds_csv(
                        io.BytesIO(zf.read(member)),
                        report_dt=dt.isoformat(),
                        source_label=f"{dt:%Y_%m_%d}_{seq}:{member}",
                    )
                    if not parsed.empty:
                        parsed["slice_date"] = dt.isoformat()
                        parsed["slice_seq"] = int(seq)
                        member_frames.append(parsed)
                if member_frames:
                    return "ok", pd.concat(member_frames, ignore_index=True)
                return "ok", _empty_slices_df()
        except zipfile.BadZipFile:
            return "error", None

    new_frames: list[pd.DataFrame] = []
    newly_fetched_pairs: set[tuple[str, int]] = set()
    new_slices_pulled = 0
    timed_out_any = False

    def _budget_left() -> bool:
        return (time.monotonic() - t_start) < time_budget_sec

    for dt in active_dates:
        dt_iso = dt.isoformat()
        day_entry = dict(days_state.get(dt_iso) or {})
        fetched_seqs: set[int] = {int(x) for x in (day_entry.get("fetched_seqs") or []) if int(x) > 0}
        # Also seed from existing rows in slice_df for this date if state was missing
        if not fetched_seqs and not slice_df.empty and {"slice_date", "slice_seq"}.issubset(slice_df.columns):
            sub_seqs = slice_df.loc[slice_df["slice_date"].astype(str) == dt_iso, "slice_seq"].dropna()
            fetched_seqs.update(int(x) for x in sub_seqs.tolist() if int(x) > 0)

        known_max = max(fetched_seqs, default=0)
        probe_cache: dict[int, tuple[str, pd.DataFrame | None]] = {}
        day_timed_out = False

        def _fetch_cached(seq: int, target_dt: date = dt) -> str:
            if seq in probe_cache:
                return probe_cache[seq][0]
            res = _fetch_and_parse_one(target_dt, seq)
            probe_cache[seq] = res
            return res[0]

        def _probe_exists(seq: int) -> bool:
            if _fetch_cached(seq) == "ok":
                return True
            if not _budget_left():
                return False
            return _fetch_cached(seq + 1) == "ok"

        probe_start = known_max + 1
        max_seq = known_max
        if not _budget_left():
            day_timed_out = True
            timed_out_any = True
        elif _probe_exists(probe_start):
            lo = probe_start
            hi = 4096
            step = 8
            while lo + step <= 4096:
                if not _budget_left():
                    day_timed_out = True
                    timed_out_any = True
                    hi = lo
                    break
                cand = lo + step
                if _probe_exists(cand):
                    lo = cand
                    step *= 2
                else:
                    hi = cand - 1
                    break
            while lo < hi:
                if not _budget_left():
                    day_timed_out = True
                    timed_out_any = True
                    break
                mid = (lo + hi + 1) // 2
                if _probe_exists(mid):
                    lo = mid
                else:
                    hi = mid - 1
            ok_in_cache = [s for s, (st, _df) in probe_cache.items() if st == "ok"]
            max_seq = max([known_max, lo, *ok_in_cache])

        # Newest-first backward pull (N down to 1, skipping already-fetched seqs and probe hits)
        to_pull = [
            s
            for s in range(max_seq, 0, -1)
            if s not in fetched_seqs and probe_cache.get(s, ("", None))[0] != "ok"
        ]
        failed_seqs: list[int] = [
            s for s, (st, _df) in probe_cache.items() if s <= max_seq and st in ("error", "not_found")
        ]

        chunk_size = max(1, max_workers * 3)
        for i in range(0, len(to_pull), chunk_size):
            if not _budget_left():
                day_timed_out = True
                timed_out_any = True
                break
            chunk = to_pull[i : i + chunk_size]
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futs = {pool.submit(_fetch_and_parse_one, dt, s): s for s in chunk}
                for fut in as_completed(futs):
                    seq_i = futs[fut]
                    st_i, df_i = fut.result()
                    probe_cache[seq_i] = (st_i, df_i)
                    if st_i in ("error", "not_found"):
                        failed_seqs.append(seq_i)

        # Single retry pass for transient errors or interior gaps if time budget allows
        retry_targets = sorted(
            {
                s
                for s in failed_seqs
                if s <= max_seq and s not in fetched_seqs and probe_cache.get(s, ("", None))[0] != "ok"
            },
            reverse=True,
        )
        if retry_targets and _budget_left():
            with ThreadPoolExecutor(max_workers=min(max_workers, len(retry_targets))) as pool:
                futs = {pool.submit(_fetch_and_parse_one, dt, s): s for s in retry_targets}
                for fut in as_completed(futs):
                    seq_i = futs[fut]
                    st_i, df_i = fut.result()
                    if st_i == "ok":
                        probe_cache[seq_i] = (st_i, df_i)

        # Absorb all newly fetched OK slices
        for seq_i, (st_i, df_i) in probe_cache.items():
            if st_i != "ok" or seq_i > max_seq:
                continue
            if seq_i not in fetched_seqs:
                fetched_seqs.add(seq_i)
                new_slices_pulled += 1
            newly_fetched_pairs.add((dt_iso, int(seq_i)))
            if df_i is not None and not df_i.empty:
                new_frames.append(df_i)

        effective_max = max(max_seq, max(fetched_seqs, default=0))
        missing_seqs = sorted(set(range(1, effective_max + 1)) - fetched_seqs) if effective_max > 0 else []
        latest_contiguous_seq = (missing_seqs[0] - 1) if missing_seqs else effective_max
        complete = (len(missing_seqs) == 0) and (not day_timed_out)
        if complete and effective_max > 0:
            day_status = "ok"
        elif complete and effective_max == 0:
            day_status = "none"
        elif day_timed_out:
            day_status = "partial_timeout"
        else:
            day_status = "gap_detected"

        days_state[dt_iso] = {
            "fetched_seqs": sorted(fetched_seqs),
            "max_seen_seq": int(effective_max),
            "latest_contiguous_seq": int(latest_contiguous_seq),
            "total_fetched": int(len(fetched_seqs)),
            "missing_seqs": missing_seqs,
            "missing_count": int(len(missing_seqs)),
            "complete": bool(complete),
            "timed_out": bool(day_timed_out),
            "status": day_status,
        }

    # Merge new slice rows idempotently (preserving multi-row slices per seq)
    if newly_fetched_pairs:
        if not slice_df.empty and {"slice_date", "slice_seq"}.issubset(slice_df.columns):
            pair_keys = list(
                zip(
                    slice_df["slice_date"].astype(str).tolist(),
                    pd.to_numeric(slice_df["slice_seq"], errors="coerce").fillna(-1).astype(int).tolist(),
                )
            )
            keep_mask = [pk not in newly_fetched_pairs for pk in pair_keys]
            slice_df = slice_df.loc[keep_mask].reset_index(drop=True)
        if new_frames:
            slice_df = pd.concat([slice_df, *new_frames], ignore_index=True)

    # Prune state for any date not active and already empty
    for dt_iso in list(days_state.keys()):
        if dt_iso not in active_isos and int(days_state[dt_iso].get("total_fetched") or 0) == 0:
            days_state.pop(dt_iso, None)

    latest_date, latest_cnt, validation = _build_slice_validation_summary(days_state, timed_out_any=timed_out_any)
    cur_missing_snapshot = {
        d: list(info.get("missing_seqs") or []) for d, info in sorted(days_state.items())
    }
    data_changed = bool(new_slices_pulled > 0 or prev_missing_snapshot != cur_missing_snapshot)
    completed_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    state_out = {
        "version": 2,
        "started_at": started_iso,
        "completed_at": completed_iso,
        "last_trigger": trigger,
        "last_manual_completed_at": completed_iso if trigger == "manual" else state.get("last_manual_completed_at"),
        "active_date": latest_date,
        "slice_count": latest_cnt,
        "new_slices_pulled": int(new_slices_pulled),
        "data_changed": data_changed,
        "validation": validation,
        "days": days_state,
    }

    if slices_parquet is not None:
        _write_parquet_atomic(slice_df if not slice_df.empty else _empty_slices_df(), slices_parquet)
    if slice_state_json is not None:
        _write_json_atomic(state_out, slice_state_json)

    slice_meta = {
        "slice_date": latest_date,
        "slice_count": latest_cnt,
        "new_slices_pulled": int(new_slices_pulled),
        "data_changed": data_changed,
        "validation": validation,
    }
    print(
        f"DTCC slice sync ({trigger}): new={new_slices_pulled}, active_date={latest_date}, "
        f"total={latest_cnt}, status={validation['status']}, missing={validation['missing_count']}, "
        f"data_changed={data_changed}, elapsed={time.monotonic() - t_start:.1f}s"
    )
    return slice_df, slice_meta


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
    recovery: float | np.ndarray = 0.40,
) -> np.ndarray:
    """Safeguarded damped Newton-Raphson solver: (Clean Upfront %, Coupon bps, Tenor) -> Par Spread (bps).

    Solves g(s) = (s - c) * RPV01(s) - u = 0 with RPV01 = (1 - exp(-k*T)) / k,
    k = r + s / (1 - recovery). Accepts scalar or 1D array recovery aligned with upfront_pct.
    Returns NaN when inputs are invalid, infeasible, or outside interior bounds (1e-5, 14.99).
    """
    upf = np.asarray(upfront_pct, dtype=float)
    cpn = np.asarray(coupon_bps, dtype=float) / 10_000.0
    t = np.asarray(tenor_yrs, dtype=float)
    rec_in = np.asarray(recovery, dtype=float)
    rec_arr = np.broadcast_to(rec_in, upf.shape).astype(float, copy=False)

    valid = (
        np.isfinite(upf)
        & np.isfinite(cpn)
        & np.isfinite(t)
        & np.isfinite(rec_arr)
        & (t >= 0.05)
        & (np.abs(upf) < 0.98)
        & (rec_arr >= 0.0)
        & (rec_arr < 0.95)
        & (upf < (1.0 - rec_arr - 1e-4))
    )
    out = np.full(len(upf), np.nan, dtype=float)
    if not valid.any():
        return out

    u = upf[valid]
    c = cpn[valid]
    tv = t[valid]
    denom = 1.0 - rec_arr[valid]

    lo, hi = 1e-5, 15.0
    s = np.clip(c + u / np.maximum(tv * 0.85, 0.25), 1e-4, 8.0)

    for _ in range(40):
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

    ok = np.isfinite(s) & (residual <= 1e-4) & (s > lo) & (s < 14.99)
    res = np.full(len(u), np.nan, dtype=float)
    res[ok] = s[ok] * 10_000.0
    out[valid] = res
    return out


def _implied_dual_coupon_recovery(u100: float, u500: float, T: float, r: float = 0.042) -> float | None:
    """Invert contemporaneous 100 bps and 500 bps clean upfront quotes to recover quoting R."""
    if not (np.isfinite(u100) and np.isfinite(u500) and np.isfinite(T)):
        return None
    if T < 1.0 or u500 <= 0.30 or u100 <= u500:
        return None
    rpv = (u100 - u500) / 0.04
    if not (0.12 <= rpv < T):
        return None
    # Solve (1 - exp(-k*T))/k = rpv for k > r via safeguarded Newton + bisection
    lo_k, hi_k = max(r + 1e-5, 1e-4), 20.0
    if (1.0 - np.exp(-hi_k * T)) / hi_k > rpv:
        return None
    k = min(max(1.0 / rpv, lo_k), hi_k)
    for _ in range(30):
        ekt = np.exp(-k * T)
        f = (1.0 - ekt) / k - rpv
        if f > 0:
            lo_k = max(lo_k, k)
        else:
            hi_k = min(hi_k, k)
        df = (k * T * ekt - (1.0 - ekt)) / (k * k)
        if abs(df) > 1e-10:
            cand = k - f / df
            k = cand if lo_k < cand < hi_k else 0.5 * (lo_k + hi_k)
        else:
            k = 0.5 * (lo_k + hi_k)
    lam = k - r
    if lam <= 0:
        return None
    s_exact = 0.01 + u100 / rpv
    r_imp = 1.0 - s_exact / lam
    if np.isfinite(r_imp) and 0.0 <= r_imp <= 0.40:
        return float(r_imp)
    return None


def _compute_distressed_entity_recovery(
    u_max: float,
    base_r: float,
    is_sub: bool,
    dual_r: float | None = None,
) -> float:
    """Compute a single consistent quoting recovery for a distressed (entity, seniority)."""
    if not np.isfinite(u_max) or u_max < (1.0 - base_r - 0.05):
        return float(base_r)
    if u_max >= 0.98:
        return float(base_r)
    max_feasible = max(0.0, round(1.0 - u_max - 0.02, 2))
    if dual_r is not None and np.isfinite(dual_r) and 0.0 <= dual_r <= max_feasible:
        return round(max(0.0, min(base_r, float(dual_r))), 2)
    cap_r = 0.10 if is_sub else 0.20
    step_r = max(0.0, round(1.0 - u_max - 0.05, 2))
    return float(min(cap_r, step_r, max_feasible))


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


_NORM_TOKEN_EXPAND: dict[str, str] = {
    "BD": "BOND",
    "ENT": "ENTERTAINMENT",
    "ENTPERS": "ENTERPRISES",
    "TR": "TRUST",
    "BK": "BANK",
    "BCO": "BANCO",
    "HLDG": "HOLDINGS",
    "BKG": "BANKING",
}
_NORM_STOPWORDS = frozenset({"OF", "AND", "THE", "HOLDINGS", "HOLDING", "GROUP", "COMPANY", "CO"})
_NORM_ENTITY_KEY_CACHE: dict[str, str] = {}


def _norm_entity_key(name: str) -> str:
    """Normalize issuer/entity name for cross-source matching (DTCC <-> ICE EOD)."""
    raw = str(name or "")
    cached = _NORM_ENTITY_KEY_CACHE.get(raw)
    if cached is not None:
        return cached
    base = re.sub(r"\s*\(Sub\)\s*$", "", raw, flags=re.I).strip()
    wl = _match_watchlist(base)
    if wl is not None:
        res = wl[0].upper()
        _NORM_ENTITY_KEY_CACHE[raw] = res
        return res
    s = re.sub(r"\bP\.?\s*L\.?\s*C\.?\b", "PLC", base, flags=re.I)
    s = re.sub(r"\s*/[A-Z]+\s*$", "", s, flags=re.I)
    s = re.sub(r"^\s*(?:AB|AKTIEBOLAGET)\s+", "", s, flags=re.I)
    s = re.sub(r"^\s*ST\.?\s+(QATAR|ISRAEL|KUWAIT|BAHRAIN|LIBYA)\b", r"STATE \1", s, flags=re.I)
    key = resolve_entity_key(s)
    if not key or key == "UNKNOWN":
        key = re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()
    key = re.sub(r"^(?:AB|AKTIEBOLAGET)\s+", "", key)
    key = re.sub(r"^ST\.?\s+(QATAR|ISRAEL|KUWAIT|BAHRAIN|LIBYA)\b", r"STATE \1", key)
    tokens: list[str] = []
    for tok in key.split():
        exp = _NORM_TOKEN_EXPAND.get(tok, tok)
        if exp in _NORM_STOPWORDS:
            continue
        tokens.append(exp)
    res = " ".join(tokens).strip() if tokens else (re.sub(r"\s+", " ", key).strip() or key)
    _NORM_ENTITY_KEY_CACHE[raw] = res
    return res


def _load_raw_ice_eod_frame(
    ice_dir: Path = DEFAULT_ICE_DIR,
    ice_archive_parquet: Path | None = None,
) -> pd.DataFrame:
    """Load and deduplicate ICE Clear Credit EOD settlement snapshots from Parquet and/or CSV."""
    frames: list[pd.DataFrame] = []
    seen_files: set[Path] = set()

    if ice_archive_parquet is not None and ice_archive_parquet.exists():
        resolved = ice_archive_parquet.resolve()
        seen_files.add(resolved)
        try:
            frames.append(pd.read_parquet(ice_archive_parquet))
        except Exception:
            pass

    if ice_dir.exists():
        for p in sorted(ice_dir.glob("*.parquet")):
            resolved = p.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            try:
                frames.append(pd.read_parquet(p))
            except Exception:
                continue
        for p in sorted(ice_dir.glob("icc_single_names_*.csv")):
            resolved = p.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            try:
                frames.append(pd.read_csv(p))
            except Exception:
                continue

    if not frames:
        return pd.DataFrame()

    ice = pd.concat(frames, ignore_index=True)
    needed = {"clearing_date", "name", "eod_price", "coupon_bps", "maturity_date", "seniority"}
    if not needed.issubset(ice.columns):
        return pd.DataFrame()

    ice["clearing_date"] = ice["clearing_date"].fillna("").astype(str).str.strip()
    ice = ice[ice["clearing_date"] != ""].copy()
    if ice.empty:
        return pd.DataFrame()

    if "instrument_name" in ice.columns:
        ice["instrument_name"] = ice["instrument_name"].fillna("").astype(str).str.strip()
        dedup_cols = ["clearing_date", "instrument_name"]
    else:
        dedup_cols = ["clearing_date", "name", "seniority", "coupon_bps", "maturity_date"]

    ice = (
        ice.drop_duplicates(subset=dedup_cols, keep="last")
        .reset_index(drop=True)
    )
    return ice


def load_ice_eod_priors(
    ice_dir: Path = DEFAULT_ICE_DIR,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    ice_archive_parquet: Path | None = None,
) -> dict[tuple[str, bool], tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Load ICE Clear Credit single-name EOD settlement snapshots as time-series anchor priors.

    Returns {(norm_entity_key, is_sub): (clearing_ts_arr, par_spread_bps_arr, tenor_yrs_arr)}
    with 1D float64 arrays sorted ascending by clearing_ts_arr.
    """
    ice = _load_raw_ice_eod_frame(ice_dir=ice_dir, ice_archive_parquet=ice_archive_parquet)
    if ice.empty:
        return {}

    clr_dt = pd.to_datetime(ice["clearing_date"], utc=True, errors="coerce")
    mat_dt = pd.to_datetime(ice["maturity_date"], utc=True, errors="coerce")
    ten_yrs = (mat_dt - clr_dt).dt.days / 365.25
    eod_px = pd.to_numeric(ice["eod_price"], errors="coerce")
    cpn_bps = pd.to_numeric(ice["coupon_bps"], errors="coerce")
    upf_pct = (100.0 - eod_px) / 100.0
    ice["_key"] = ice["name"].map(lambda v: _norm_entity_key(str(v)) if pd.notna(v) else "")
    ice["_is_sub"] = ice["seniority"].fillna("").astype(str).str.upper().str.startswith("SUB")
    ice["_ten_yrs"] = ten_yrs
    ice["_upf_pct"] = upf_pct
    ice["_cpn_bps"] = cpn_bps
    ice["_clr_day"] = clr_dt.dt.strftime("%Y-%m-%d").fillna("")
    ice["_clr_ts"] = (clr_dt - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
    ice["_std_cpn"] = cpn_bps.isin([100.0, 500.0])

    # Assign issuer+seniority+clearing_date-consistent quoting recovery (ISDA: 0.40 corp/DM sov, 0.25 EM sov, 0.20 sub)
    rec_cache: dict[tuple[str, bool], float] = {}
    ice_names = ice["name"].fillna("").astype(str).tolist()
    ice_subs = ice["_is_sub"].to_numpy(dtype=bool).tolist()
    rec_arr = np.empty(len(ice), dtype=float)
    for idx_i, (nm_i, sb_i) in enumerate(zip(ice_names, ice_subs)):
        rk = (nm_i, sb_i)
        rv = rec_cache.get(rk)
        if rv is None:
            rv = get_quoting_recovery(nm_i, is_sub=sb_i, default_recovery=float(recovery))
            rec_cache[rk] = rv
        rec_arr[idx_i] = rv
    for (_ekey, is_sub_flag, _clr_day), grp in ice.groupby(["_key", "_is_sub", "_clr_day"], sort=False):
        if not _ekey or not _clr_day:
            continue
        sample_nm = str(grp["name"].iloc[0] or "")
        base_r = get_quoting_recovery(sample_nm, is_sub=bool(is_sub_flag), default_recovery=float(recovery))
        u_vals = grp["_upf_pct"].to_numpy(dtype=float)
        u_fin = u_vals[np.isfinite(u_vals) & (u_vals > 0.0) & (u_vals < 0.98)]
        if len(u_fin) == 0:
            continue
        u_max = float(np.max(u_fin))
        if u_max < (1.0 - base_r - 0.05):
            continue
        dual_r: float | None = None
        g100 = grp[(grp["_cpn_bps"] == 100.0) & np.isfinite(grp["_upf_pct"]) & np.isfinite(grp["_ten_yrs"])]
        g500 = grp[(grp["_cpn_bps"] == 500.0) & np.isfinite(grp["_upf_pct"]) & np.isfinite(grp["_ten_yrs"])]
        if not g100.empty and not g500.empty:
            m100 = float(np.median(g100["_upf_pct"].to_numpy(dtype=float)))
            m500 = float(np.median(g500["_upf_pct"].to_numpy(dtype=float)))
            m_t = float(np.median(np.concatenate([g100["_ten_yrs"].to_numpy(dtype=float), g500["_ten_yrs"].to_numpy(dtype=float)])))
            dual_r = _implied_dual_coupon_recovery(m100, m500, m_t, r=risk_free_rate)
        eff_r = _compute_distressed_entity_recovery(u_max, base_r, bool(is_sub_flag), dual_r=dual_r)
        rec_arr[grp.index.to_numpy()] = eff_r

    par_bps = solve_par_spread_vec(
        upf_pct.to_numpy(dtype=float),
        cpn_bps.to_numpy(dtype=float),
        ten_yrs.to_numpy(dtype=float),
        r=risk_free_rate,
        recovery=rec_arr,
    )

    ice["_par_bps"] = par_bps

    valid = ice[
        (ice["_key"] != "")
        & np.isfinite(ice["_par_bps"])
        & (ice["_par_bps"] > 0.5)
        & (ice["_par_bps"] <= 50_000.0)
        & ice["_clr_ts"].notna()
    ].copy()
    if valid.empty:
        return {}

    daily_rows: list[tuple[str, bool, float, float, float]] = []
    for (ekey, is_sub, clr_ts), grp in valid.groupby(["_key", "_is_sub", "_clr_ts"], sort=False):
        std_grp = grp[grp["_std_cpn"]]
        use = std_grp if not std_grp.empty else grp
        daily_rows.append((
            str(ekey),
            bool(is_sub),
            float(clr_ts),
            float(np.median(use["_par_bps"].to_numpy(dtype=float))),
            float(np.median(use["_ten_yrs"].to_numpy(dtype=float))),
        ))

    by_key: dict[tuple[str, bool], list[tuple[float, float, float]]] = defaultdict(list)
    for ekey, is_sub, clr_ts, med_s, med_t in daily_rows:
        by_key[(ekey, is_sub)].append((clr_ts, med_s, med_t))

    priors: dict[tuple[str, bool], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for ck, entries in by_key.items():
        entries.sort(key=lambda x: x[0])
        priors[ck] = (
            np.array([x[0] for x in entries], dtype=float),
            np.array([x[1] for x in entries], dtype=float),
            np.array([x[2] for x in entries], dtype=float),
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


def _parse_id_tokens(raw_id: object) -> list[str]:
    """Parse normalized, non-placeholder identifier tokens from Underlier ID-Leg 1."""
    if not isinstance(raw_id, str):
        return []
    tokens: list[str] = []
    for part in re.split(r"[;,]", raw_id):
        p = part.strip(" []'\"\t").upper()
        if not p or p in _SKIP_ID_TOKENS or PLACEHOLDER_ID_RE.match(p):
            continue
        tokens.append(p)
    return tokens


def _canon_entity_norm(name: str) -> str:
    """Case/punctuation-insensitive comparison key for issuer deduplication checks."""
    return re.sub(r"[^A-Z0-9&]+", " ", str(name or "").upper().replace(".", "")).strip()


def _clean_entity_string(val: object) -> str | None:
    """Clean raw DTCC entity text and reject generic bond titles, ISINs, and index labels."""
    if not isinstance(val, str):
        return None
    s = html.unescape(val).replace(";", ", ")
    s = re.sub(r"\s+CDS\s+(?:USD|EUR|GBP|JPY|CHF)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -|,;.")
    if len(s) < 2 or s.upper() in {"NAN", "NONE", "N/A", "NA", "OTHER", "NULL"}:
        return None
    if not re.search(r"[A-Za-z0-9]", s):
        return None
    if PLACEHOLDER_ID_RE.match(s):
        return None
    if BOND_GARBAGE_RE.match(s) or INDEX_EXCLUDE_RE.search(s):
        return None
    return s


def _is_low_quality_entity_label(raw_val: object, uid_val: object) -> bool:
    """Return True if raw_val is garbage, a ticker matching underlier_id, a CDS contract label, or a bond description."""
    if not isinstance(raw_val, str):
        return True
    cleaned = _clean_entity_string(raw_val)
    if cleaned is None:
        return True
    if _CDS_CONTRACT_SUFFIX_RE.search(raw_val):
        return True
    raw_up = raw_val.strip().upper()
    cleaned_up = cleaned.upper()
    uid_tokens = set(_parse_id_tokens(uid_val))
    if raw_up in uid_tokens or cleaned_up in uid_tokens:
        return True
    if _BOND_DESC_RE.search(raw_val) or _BOND_DESC_RE.search(cleaned):
        return True
    return False


def _is_specific_bond_title(raw_val: object) -> bool:
    """Return True only for bond-specific upi_underlier strings safe for unanimous cross-CSV matching."""
    if not isinstance(raw_val, str):
        return False
    s = re.sub(r"\s+", " ", html.unescape(raw_val)).strip()
    if len(s) < 6 or s.upper() in _GENERIC_BOND_TITLES:
        return False
    if INDEX_EXCLUDE_RE.search(s):
        return False
    return bool(_SPECIFIC_BOND_TITLE_RE.search(s))


def _resolve_sovereign_bond_label(text_blob: str, uid_str: str) -> str | None:
    """Resolve well-known sovereign bond descriptions that lack ICE Clear Credit ISIN entries."""
    txt = html.unescape(text_blob or "")
    tokens = _parse_id_tokens(uid_str)
    has_prefix = lambda pfx: any(t.startswith(pfx) for t in tokens)

    if re.search(r"\bOAT\b|\d{6,8}OAT\b", txt, re.I) and (has_prefix("FR") or re.search(r"\b\d{6,8}\s*OAT\b|PCT.*OAT", txt, re.I)):
        return "French Republic"
    if re.search(r"\bGILT\b", txt, re.I):
        return "United Kingdom of Great Britain and Northern Ireland"
    if re.search(rf"\bDSL\b.*(?:{_SOV_MONTHS_NL}|\d{{4}})", txt, re.I) or (has_prefix("NL") and re.search(r"\bDSL\b", txt, re.I)):
        return "Kingdom of the Netherlands"
    if re.search(rf"\bFGN\b.*(?:{_SOV_MONTHS_EN}|\d{{4}})", txt, re.I):
        return "Federal Republic of Nigeria"
    if re.search(r"\bBUNDESANLEIHE\b", txt, re.I):
        if has_prefix("AT"):
            return "Republic of Austria"
        if has_prefix("DE"):
            return "Federal Republic of Germany"
    if re.search(r"GOG-BD-", txt, re.I) or has_prefix("GHGGOG"):
        return "Republic of Ghana"
    if re.search(r"\bIFB\d/", txt, re.I) or (has_prefix("KE") and re.search(r"\bIFB\b", txt, re.I)):
        return "Republic of Kenya"
    if re.search(r"\b(?:MEUKAM|MEOKAM)\b", txt, re.I):
        return "Republic of Kazakhstan"
    if re.search(r"INT-BEARING\s+GOVT\s+BD", txt, re.I) and has_prefix("JP"):
        return "Japan"
    if re.search(r"UNITED\s+STATES\s+TREASURY", txt, re.I) or has_prefix("US9128"):
        return "United States of America"
    if re.search(r"\bGOI\b.*FV\s+RS\s+100", txt, re.I):
        return "Republic of India"
    if re.search(r"EGYPTIAN\s+TREASURY\s+BONDS", txt, re.I):
        return "Arab Republic of Egypt"
    if re.search(r"TREASURY\s+FINANCIAL\s+BILLS", txt, re.I) and has_prefix("BR"):
        return "Federative Republic of Brazil"
    if re.search(r"BONO\s+TESORO\s+NAC", txt, re.I) and has_prefix("AR"):
        return "Argentine Republic"
    if re.search(r"OBLIGACJE\s+SKARBOWE", txt, re.I) or (has_prefix("PL") and re.search(r"^MF/", txt.strip(), re.I)):
        return "Republic of Poland"
    return None


def _strip_bond_description_to_issuer(raw_val: object) -> str | None:
    """Strip trailing coupon/maturity/bond suffixes from a corporate bond title and apply aliases."""
    if not isinstance(raw_val, str):
        return None
    s = html.unescape(raw_val).replace(";", ", ")
    s = re.sub(r"\s+", " ", s).strip(" -|,;.")
    if not s:
        return None
    up_exact = s.upper()
    if up_exact in _STRIPPED_ALIAS_MAP:
        return _STRIPPED_ALIAS_MAP[up_exact]
    if _BOND_DESC_RE.search(s):
        stripped = _BOND_PREFIX_STRIP_RE.sub("", s).strip(" -|,;./")
        if stripped.upper() in _STRIPPED_ALIAS_MAP:
            return _STRIPPED_ALIAS_MAP[stripped.upper()]
        if stripped and stripped != s:
            return _clean_entity_string(stripped)
    return None


def _lookup_ice_ref(
    tokens: list[str],
    ice_ref: dict[str, dict[str, str]],
    kind: str,
) -> str | None:
    """Lookup entity name from ICE reference map for a specific priority kind ('red6', 'isin', 'cusip6')."""
    table = ice_ref.get(kind) or {}
    if not table:
        return None
    if kind == "red6":
        for tok in tokens:
            if re.match(r"^[A-Z0-9]{6}$", tok) and tok in table:
                return _clean_entity_string(table[tok])
            if re.match(r"^[A-Z0-9]{9}$", tok) and tok[:6] in table:
                return _clean_entity_string(table[tok[:6]])
    elif kind == "isin":
        for tok in tokens:
            if re.match(r"^[A-Z]{2}[A-Z0-9]{9}\d$", tok) and tok in table:
                return _clean_entity_string(table[tok])
    elif kind == "cusip6":
        for tok in tokens:
            if re.match(r"^(?:US|CA)[A-Z0-9]{9}\d$", tok) and tok[2:8] in table:
                return _clean_entity_string(table[tok[2:8]])
    return None


def _extract_id_keys(raw_id: object) -> list[str]:
    """Extract normalized lookup keys (full ID ahead of 6-char RED6/CUSIP6 prefix) from Underlier ID."""
    keys: list[str] = []
    for p in _parse_id_tokens(raw_id):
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
    """Resolve canonical entity names via ICE reference map, cross-CSV consensus, and sovereign/bond fallbacks."""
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

    ice_ref = load_ice_reference_map()
    ticker_table = ice_ref.get("ticker") or {}

    asset_raw = df["asset_name"].tolist()
    upi_raw = df["upi_underlier"].tolist()
    ref_raw = df["ref_entity"].tolist()
    uid_list = df["underlier_id"].tolist()
    upi_code_list = df["upi"].tolist() if "upi" in df.columns else [None] * n
    blob_list = blob.tolist()

    has_prev = "_prev_issuer" in df.columns
    prev_list = df["_prev_issuer"].tolist() if has_prev else [None] * n

    uid_tokens_list = [_parse_id_tokens(v) for v in uid_list]
    asset_clean = [_clean_entity_string(v) for v in asset_raw]
    upi_clean = [_clean_entity_string(v) for v in upi_raw]
    ref_clean = [_clean_entity_string(v) for v in ref_raw]

    def _assign_with_watchlist(idx: int, name: str) -> None:
        wl = _match_watchlist(name)
        if wl is not None:
            issuers[idx], wide_defaults[idx] = wl
            is_cores[idx] = True
        else:
            issuers[idx] = name

    # Pass 1: Authoritative per-row resolution
    # Priority: AI_WATCHLIST -> ICE RED6 -> high-quality direct -> ICE ISIN -> ICE CUSIP6
    for idx in range(n):
        wl = _match_watchlist(blob_list[idx])
        if wl is not None:
            issuers[idx], wide_defaults[idx] = wl
            is_cores[idx] = True
            continue

        direct_hq: str | None = None
        for raw_v, cln_v in (
            (asset_raw[idx], asset_clean[idx]),
            (upi_raw[idx], upi_clean[idx]),
            (ref_raw[idx], ref_clean[idx]),
        ):
            if cln_v is not None and not _is_low_quality_entity_label(raw_v, uid_list[idx]):
                direct_hq = cln_v
                break

        tokens = uid_tokens_list[idx]
        ice_r6 = _lookup_ice_ref(tokens, ice_ref, "red6")
        if ice_r6 is not None:
            wl_ice = _match_watchlist(ice_r6)
            if wl_ice is not None:
                issuers[idx], wide_defaults[idx] = wl_ice
                is_cores[idx] = True
            elif direct_hq is not None and _canon_entity_norm(direct_hq) == _canon_entity_norm(ice_r6):
                # Preserve existing casing when ICE agrees on the exact entity name
                issuers[idx] = direct_hq
            else:
                issuers[idx] = ice_r6
            continue

        if direct_hq is not None:
            issuers[idx] = direct_hq
            continue

        ice_isin = _lookup_ice_ref(tokens, ice_ref, "isin")
        if ice_isin is not None:
            _assign_with_watchlist(idx, ice_isin)
            continue

        ice_c6 = _lookup_ice_ref(tokens, ice_ref, "cusip6")
        if ice_c6 is not None:
            _assign_with_watchlist(idx, ice_c6)
            continue

    # Pass 2: Cross-CSV majority-vote rescue from Pass-1 resolved rows
    id_votes: dict[str, Counter[str]] = defaultdict(Counter)
    upi_votes: dict[str, Counter[str]] = defaultdict(Counter)
    title_votes: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))

    for idx, resolved_name in enumerate(issuers):
        if resolved_name is None:
            continue
        for key in _extract_id_keys(uid_list[idx]):
            id_votes[key][resolved_name] += 1
        u_code = upi_code_list[idx]
        if isinstance(u_code, str):
            uc = u_code.strip().upper()
            if uc and uc not in _SKIP_ID_TOKENS:
                upi_votes[uc][resolved_name] += 1
        u_title = upi_raw[idx]
        if _is_specific_bond_title(u_title):
            tk = re.sub(r"\s+", " ", html.unescape(str(u_title))).strip().upper()
            title_votes[tk][_canon_entity_norm(resolved_name)][resolved_name] += 1

    id_lookup = {k: cnt.most_common(1)[0][0] for k, cnt in id_votes.items()}
    upi_lookup = {k: cnt.most_common(1)[0][0] for k, cnt in upi_votes.items()}
    # Specific bond title rescue ONLY when 100% unanimous across all Pass-1 resolved rows
    bond_title_lookup = {
        tk: next(iter(norm_map.values())).most_common(1)[0][0]
        for tk, norm_map in title_votes.items()
        if len(norm_map) == 1
    }

    for idx in range(n):
        if issuers[idx] is not None:
            continue
        rescued = next((id_lookup[k] for k in _extract_id_keys(uid_list[idx]) if k in id_lookup), None)
        if rescued is None:
            u_code = upi_code_list[idx]
            if isinstance(u_code, str):
                uc = u_code.strip().upper()
                if uc in upi_lookup:
                    rescued = upi_lookup[uc]
        if rescued is None:
            u_title = upi_raw[idx]
            if _is_specific_bond_title(u_title):
                tk = re.sub(r"\s+", " ", html.unescape(str(u_title))).strip().upper()
                if tk in bond_title_lookup:
                    rescued = bond_title_lookup[tk]
        if rescued is not None:
            _assign_with_watchlist(idx, rescued)

    # Pass 3: Sovereign bond patterns -> ICE ticker -> bond-prefix stripping -> low-quality direct -> _prev_issuer
    for idx in range(n):
        if issuers[idx] is not None:
            continue

        txt_blob = f"{asset_raw[idx] or ''} | {upi_raw[idx] or ''} | {ref_raw[idx] or ''}"
        uid_str = uid_list[idx] if isinstance(uid_list[idx], str) else ""
        sov = _resolve_sovereign_bond_label(txt_blob, uid_str)
        if sov is not None:
            issuers[idx] = sov
            continue

        # ICE ticker lookup on asset_name or single underlier_id token
        tkr_hit: str | None = None
        if isinstance(asset_raw[idx], str) and asset_raw[idx].strip().upper() in ticker_table:
            tkr_hit = _clean_entity_string(ticker_table[asset_raw[idx].strip().upper()])
        elif len(uid_tokens_list[idx]) == 1 and uid_tokens_list[idx][0] in ticker_table:
            tkr_hit = _clean_entity_string(ticker_table[uid_tokens_list[idx][0]])
        if tkr_hit is not None:
            _assign_with_watchlist(idx, tkr_hit)
            continue

        # Bond-prefix stripping
        stripped_hit: str | None = None
        for raw_v in (asset_raw[idx], upi_raw[idx], ref_raw[idx]):
            cand = _strip_bond_description_to_issuer(raw_v)
            if cand is not None:
                stripped_hit = cand
                break
        if stripped_hit is not None:
            _assign_with_watchlist(idx, stripped_hit)
            continue

        # Low-quality non-garbage direct fallback (so non-ICE corporates aren't dropped)
        fallback_direct = asset_clean[idx] or upi_clean[idx] or ref_clean[idx]
        if fallback_direct is not None:
            _assign_with_watchlist(idx, fallback_direct)
            continue

        # Last-resort _prev_issuer fallback (reject stale garbage strings)
        prev_val = prev_list[idx]
        if isinstance(prev_val, str) and prev_val.strip():
            base_prev = prev_val[:-6] if prev_val.endswith(" (Sub)") else prev_val
            clean_prev = _clean_entity_string(base_prev)
            if clean_prev is not None:
                _assign_with_watchlist(idx, clean_prev)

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


def _detect_portfolio_burst_mask(df: pd.DataFrame) -> np.ndarray:
    """Non-destructively identify multi-issuer CDX skew / basket package allocations.

    Returns a boolean array aligned with ``df`` without mutating ``other_pmt`` or ``spread_raw``.
    """
    n = len(df)
    out = np.zeros(n, dtype=bool)
    if n == 0:
        return out

    # 1. Equal-penny UFRO bursts: >= 3 distinct issuers sharing (trade_date, notional, other_pmt)
    ufro_mask = (
        df["other_pmt"].notna()
        & (df["other_pmt"] > 0)
        & df["notional"].notna()
        & (df["notional"] > 0)
        & df["trade_date"].notna()
    ).to_numpy(dtype=bool)
    if ufro_mask.any():
        pos = np.flatnonzero(ufro_mask)
        ufro_df = pd.DataFrame(
            {
                "issuer": df["issuer"].values[pos],
                "trade_date": df["trade_date"].values[pos],
                "_not": np.round(df["notional"].to_numpy(dtype=float)[pos], 0),
                "_pmt": np.round(df["other_pmt"].to_numpy(dtype=float)[pos], 2),
            }
        )
        issuer_cnt = ufro_df.groupby(["trade_date", "_not", "_pmt"])["issuer"].transform("nunique").to_numpy()
        out[pos[issuer_cnt >= 3]] = True

    # 2. Simultaneous direct-spread bursts: >= 4 distinct issuers sharing (5min bucket, notional, spread)
    spr_mask = (
        df["spread_raw"].notna()
        & (df["spread_raw"] > 0)
        & df["notional"].notna()
        & (df["notional"] > 0)
        & df["exec_ts"].notna()
    ).to_numpy(dtype=bool)
    if spr_mask.any():
        pos = np.flatnonzero(spr_mask)
        spr_df = pd.DataFrame(
            {
                "issuer": df["issuer"].values[pos],
                "_bucket": df["exec_ts"].iloc[pos].dt.floor("5min").values,
                "_not": np.round(df["notional"].to_numpy(dtype=float)[pos], 0),
                "_spr": np.round(df["spread_raw"].to_numpy(dtype=float)[pos], 5),
            }
        )
        issuer_cnt = spr_df.groupby(["_bucket", "_not", "_spr"])["issuer"].transform("nunique").to_numpy()
        out[pos[issuer_cnt >= 4]] = True

    return out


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


def _load_ice_eod_recovery_hints(
    ice_dir: Path = DEFAULT_ICE_DIR,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    ice_archive_parquet: Path | None = None,
) -> dict[tuple[str, bool], float]:
    """Return distressed (norm_entity_key, is_sub) -> calibrated quoting R from ICE EOD settlements."""
    ice = _load_raw_ice_eod_frame(ice_dir=ice_dir, ice_archive_parquet=ice_archive_parquet)
    if ice.empty:
        return {}
    clr_dt = pd.to_datetime(ice["clearing_date"], utc=True, errors="coerce")
    mat_dt = pd.to_datetime(ice["maturity_date"], utc=True, errors="coerce")
    ice["_clr_day"] = clr_dt.dt.strftime("%Y-%m-%d").fillna("")
    ice["_ten_yrs"] = (mat_dt - clr_dt).dt.days / 365.25
    ice["_upf_pct"] = (100.0 - pd.to_numeric(ice["eod_price"], errors="coerce")) / 100.0
    ice["_cpn_bps"] = pd.to_numeric(ice["coupon_bps"], errors="coerce")
    ice["_key"] = ice["name"].map(lambda v: _norm_entity_key(str(v)) if pd.notna(v) else "")
    ice["_is_sub"] = ice["seniority"].fillna("").astype(str).str.upper().str.startswith("SUB")
    out: dict[tuple[str, bool], float] = {}
    for (ekey, is_sub_flag), grp in ice.groupby(["_key", "_is_sub"], sort=False):
        if not ekey:
            continue
        sample_nm = str(grp["name"].iloc[0] or "")
        base_r = get_quoting_recovery(sample_nm, is_sub=bool(is_sub_flag), default_recovery=float(recovery))
        u_vals = grp["_upf_pct"].to_numpy(dtype=float)
        u_fin = u_vals[np.isfinite(u_vals) & (u_vals > 0.0) & (u_vals < 0.98)]
        if len(u_fin) == 0:
            continue
        u_max = float(np.max(u_fin))
        if u_max < (1.0 - base_r - 0.05):
            continue
        # Isolate dual-coupon (100 vs 500 bps) inversions within each clearing date
        dual_r_vals: list[float] = []
        for _day, day_grp in grp.groupby("_clr_day", sort=False):
            if not _day:
                continue
            g100 = day_grp[(day_grp["_cpn_bps"] == 100.0) & np.isfinite(day_grp["_upf_pct"]) & np.isfinite(day_grp["_ten_yrs"])]
            g500 = day_grp[(day_grp["_cpn_bps"] == 500.0) & np.isfinite(day_grp["_upf_pct"]) & np.isfinite(day_grp["_ten_yrs"])]
            if not g100.empty and not g500.empty:
                m100 = float(np.median(g100["_upf_pct"].to_numpy(dtype=float)))
                m500 = float(np.median(g500["_upf_pct"].to_numpy(dtype=float)))
                m_t = float(np.median(np.concatenate([g100["_ten_yrs"].to_numpy(dtype=float), g500["_ten_yrs"].to_numpy(dtype=float)])))
                dr = _implied_dual_coupon_recovery(m100, m500, m_t, r=risk_free_rate)
                if dr is not None:
                    dual_r_vals.append(dr)
        dual_r: float | None = float(np.median(dual_r_vals)) if dual_r_vals else None
        out[(str(ekey), bool(is_sub_flag))] = _compute_distressed_entity_recovery(
            u_max, base_r, bool(is_sub_flag), dual_r=dual_r
        )
    return out


def _load_ice_eod_coupon_conventions(
    ice_dir: Path = DEFAULT_ICE_DIR,
    ice_archive_parquet: Path | None = None,
) -> dict[tuple[str, bool], float]:
    """Return unanimous standard coupon (100 or 500 bps) per (norm_entity_key, is_sub) from ICE EOD."""
    ice = _load_raw_ice_eod_frame(ice_dir=ice_dir, ice_archive_parquet=ice_archive_parquet)
    if ice.empty:
        return {}
    cpn = pd.to_numeric(ice["coupon_bps"], errors="coerce")
    ice = ice[cpn.isin([100.0, 500.0])].copy()
    if ice.empty:
        return {}
    ice["_cpn"] = cpn.loc[ice.index]
    ice["_key"] = ice["name"].map(lambda v: _norm_entity_key(str(v)) if pd.notna(v) else "")
    ice["_is_sub"] = ice["seniority"].fillna("").astype(str).str.upper().str.startswith("SUB")
    out: dict[tuple[str, bool], float] = {}
    for (ekey, is_sub_flag), grp in ice.groupby(["_key", "_is_sub"], sort=False):
        if not ekey:
            continue
        uniq = grp["_cpn"].unique()
        if len(uniq) == 1:
            out[(str(ekey), bool(is_sub_flag))] = float(uniq[0])
    return out


def _extract_single_ufro_payment(
    amt_series: pd.Series,
    type_series: pd.Series,
    ccy_series: pd.Series,
) -> tuple[pd.Series, pd.Series, pd.Series, np.ndarray]:
    """Extract the unique UFRO/UPFR leg from semicolon-delimited multi-payment DTCC rows.

    Only splits when `;` appears in Other payment type, token counts match across type/amount/currency
    (when currency is non-empty), and EXACTLY ONE token is UFRO or UPFR.
    Leaves ambiguous multi-UFRO strings (UFRO;UFRO) and mismatched rows (e.g. IDR;USD) unsplit.
    """
    n = len(amt_series)
    out_amt = amt_series.astype("object").copy().tolist()
    out_type = type_series.fillna("").astype(str).str.strip().str.upper().tolist()
    out_ccy = ccy_series.fillna("").astype(str).str.strip().str.upper().tolist()
    orig_multi = np.full(n, None, dtype=object)

    for i in range(n):
        t_raw = out_type[i]
        if ";" not in t_raw:
            continue
        a_raw = "" if out_amt[i] is None or (isinstance(out_amt[i], float) and np.isnan(out_amt[i])) else str(out_amt[i]).strip()
        c_raw = out_ccy[i]
        t_parts = [p.strip().upper() for p in t_raw.split(";")]
        a_parts = [p.strip() for p in a_raw.split(";")]
        if len(t_parts) != len(a_parts):
            continue
        c_parts: list[str] | None = None
        if c_raw:
            c_parts = [p.strip().upper() for p in c_raw.split(";")]
            if len(c_parts) != len(t_parts):
                continue
        ufro_idxs = [j for j, tok in enumerate(t_parts) if tok in ("UFRO", "UPFR")]
        if len(ufro_idxs) != 1:
            continue
        j = ufro_idxs[0]
        if not a_parts[j]:
            continue
        orig_multi[i] = f"{t_raw} | {a_raw} | {c_raw}" if c_raw else f"{t_raw} | {a_raw}"
        out_type[i] = t_parts[j]
        out_amt[i] = a_parts[j]
        if c_parts is not None:
            out_ccy[i] = c_parts[j]

    return (
        pd.Series(out_amt, index=amt_series.index, dtype="object"),
        pd.Series(out_type, index=type_series.index, dtype="object"),
        pd.Series(out_ccy, index=ccy_series.index, dtype="object"),
        orig_multi,
    )


def _non_cds_trs_mask(df: pd.DataFrame) -> np.ndarray:
    """Return boolean mask of legacy/fresh non-CDS TRS and financing-reset rows safe to purge even from archives."""
    n = len(df)
    if n == 0:
        return np.zeros(0, dtype=bool)

    uid = df["underlier_id"].fillna("").astype(str)
    m_loan_id = uid.map(
        lambda s: any(bool(LOAN_ID_TOKEN_RE.match(tok.strip())) for tok in s.split(";") if tok.strip())
    ).to_numpy(dtype=bool)

    m_ccy = df["notional_ccy"].fillna("").astype(str).str.strip().str.upper().isin(NON_CDS_LOCAL_CCYS).to_numpy(dtype=bool)

    asset_s = df["asset_name"].fillna("").astype(str)
    upi_u_s = df["upi_underlier"].fillna("").astype(str)
    prod_s = df["product_name"].fillna("").astype(str)
    combined_txt = asset_s + " | " + upi_u_s + " | " + prod_s
    m_trs_txt = combined_txt.str.contains(NON_CDS_TRS_RE, na=False).to_numpy(dtype=bool)

    is_imm = (df["exp_dt"].dt.day.eq(20) & df["exp_dt"].dt.month.isin([3, 6, 9, 12])).fillna(False).to_numpy(dtype=bool)
    is_std_cds_newt = (
        is_imm
        & df["coupon_bps"].isin([100.0, 500.0]).to_numpy(dtype=bool)
        & df["action"].isin(["NEWT", "CORR"]).to_numpy(dtype=bool)
    )
    m_lien = combined_txt.str.contains(LIEN_NOTE_RE, na=False).to_numpy(dtype=bool) & (~is_std_cds_newt)

    m_modi_reset = (
        (df["action"] == "MODI").to_numpy(dtype=bool)
        & df["coupon_bps"].isna().to_numpy(dtype=bool)
        & df["other_pmt"].isna().to_numpy(dtype=bool)
        & df["spread_raw"].notna().to_numpy(dtype=bool)
    )

    return m_loan_id | m_ccy | m_trs_txt | m_lien | m_modi_reset


def _resolve_ufro_spreads(
    df: pd.DataFrame,
    par_bps: np.ndarray,
    src: np.ndarray,
    m_already_priced: np.ndarray,
    risk_free_rate: float,
    recovery: float,
    ice_priors: dict[tuple[str, bool], tuple[float, float, float]] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
    row_recovery: np.ndarray | None = None,
    clean_puf_pct: np.ndarray | None = None,
    eff_recovery: np.ndarray | None = None,
    in_nova_event_block: np.ndarray | None = None,
    is_corr_of_nova: np.ndarray | None = None,
    is_backdated_stub: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Resolve UFRO prints in two passes: uncapped first, then tiered capped-notional verification.

    Returns (exact_5m_fingerprint, capped_notional_basis, is_nova_split_post) arrays aligned to df.
    """
    n_rows = len(df)
    exact_5m_fp = np.zeros(n_rows, dtype=bool)
    cap_basis = np.full(n_rows, "", dtype=object)
    is_nova_split_post = np.zeros(n_rows, dtype=bool)
    nova_blk_arr = (
        np.asarray(in_nova_event_block, dtype=bool)
        if in_nova_event_block is not None
        else np.zeros(n_rows, dtype=bool)
    )
    corr_nova_arr = (
        np.asarray(is_corr_of_nova, dtype=bool)
        if is_corr_of_nova is not None
        else np.zeros(n_rows, dtype=bool)
    )
    backdated_arr = (
        np.asarray(is_backdated_stub, dtype=bool)
        if is_backdated_stub is not None
        else np.zeros(n_rows, dtype=bool)
    )

    if clean_puf_pct is None:
        clean_puf_pct = np.full(n_rows, np.nan, dtype=float)
    if eff_recovery is None:
        eff_recovery = np.full(n_rows, np.nan, dtype=float)

    is_sub_arr = df["is_sub"].fillna(False).astype(bool).values
    if row_recovery is None:
        row_recovery = np.where(is_sub_arr, min(0.20, float(recovery)), float(recovery))
    else:
        row_recovery = np.asarray(row_recovery, dtype=float)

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

    # Reject uncapped split-lot errors where |other_pmt_conv| / notional >= 0.98
    split_lot_bad = (~is_capped) & (notional > 0.0) & np.isfinite(pmt_conv) & ((np.abs(pmt_conv) / np.maximum(notional, 1.0)) >= 0.98)

    m_ufro = (
        (~m_already_priced)
        & np.isfinite(pmt_conv)
        & (pmt_conv != 0.0)
        & (notional > 0.0)
        & (notional_usd >= 50_000.0)
        & (~split_lot_bad)
        & df["other_pmt_type"].isin(["", "UFRO", "UPFR"]).values
        & ccy_ok
    )
    if not m_ufro.any():
        return exact_5m_fp, cap_basis, is_nova_split_post

    coupon_arr = (
        df["effective_coupon_bps"].values
        if "effective_coupon_bps" in df.columns
        else df["coupon_bps"].values
    )
    tenor_arr = df["tenor_yrs"].values
    eff_series = df["eff_dt"] if "eff_dt" in df.columns else None
    acc_pct = compute_isda_accrued_pct(df["trade_date"], coupon_arr, effective_dates=eff_series)
    action_arr = df["action"].fillna("").astype(str).str.strip().str.upper().values
    event_arr = df["event_type"].fillna("").astype(str).str.strip().str.upper().values
    tenor_buckets_arr = df["tenor_bucket"].values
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
        if isinstance(entry[0], np.ndarray):
            ts_arr, s_arr, ten_arr = entry
            if len(ts_arr) == 0:
                return None
            pos = int(np.searchsorted(ts_arr, t_i))
            best_idx = -1
            best_diff = float("inf")
            for cand in (pos - 1, pos):
                if 0 <= cand < len(ts_arr):
                    diff = abs(t_i - float(ts_arr[cand]))
                    if diff < best_diff:
                        best_diff = diff
                        best_idx = cand
            if best_idx < 0 or best_diff > 45.0 * 86_400.0:
                return None
            return float(s_arr[best_idx]), float(ten_arr[best_idx])
        ice_s, ice_t, ice_ts = entry
        if abs(t_i - float(ice_ts)) > 45.0 * 86_400.0:
            return None
        return float(ice_s), float(ice_t)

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

    window_3d = 3.0 * 86_400.0
    window_10d = 10.0 * 86_400.0
    window_21d = 21.0 * 86_400.0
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
        for win in (window_3d, window_10d, window_21d, window_45d, window_60d):
            lo = int(np.searchsorted(t_arr, t_i - win, side="left"))
            hi = int(np.searchsorted(t_arr, t_i + win, side="right"))
            if hi > lo:
                return float(np.median(s_arr[lo:hi])), float(np.median(ten_arr[lo:hi]))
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
        entry: tuple[np.ndarray, np.ndarray, np.ndarray] | None, t_i: float, min_k: int = 2
    ) -> tuple[float, float] | None:
        if entry is None:
            return None
        t_arr, s_arr, ten_arr = entry
        for win in (window_10d, window_21d, window_45d, window_60d, window_90d):
            lo = int(np.searchsorted(t_arr, t_i - win, side="left"))
            hi = int(np.searchsorted(t_arr, t_i + win, side="right"))
            if (hi - lo) >= min_k:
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
        if anc_s < 700.0 and np.isfinite(target_t) and target_t > 0 and np.isfinite(anc_t) and anc_t > 0:
            if (same_bucket and target_t < anc_t * 0.85) or ((not same_bucket) and target_t < anc_t):
                alpha = 0.75 if anc_s <= 350.0 else 0.75 * (700.0 - anc_s) / 350.0
                return anc_s * max(0.25, (target_t / anc_t) ** alpha)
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
                clean_u,
                coupon_arr[neg_i],
                tenor_arr[neg_i],
                r=risk_free_rate,
                recovery=row_recovery[neg_i],
            )
            ok = np.isfinite(solved)
            hit_i = neg_i[ok]
            par_bps[hit_i] = solved[ok]
            src[hit_i] = "ufro_signed"
            clean_puf_pct[hit_i] = clean_u[ok] * 100.0
            eff_recovery[hit_i] = row_recovery[hit_i]

        pos_mask = raw_upf > 0
        if pos_mask.any():
            pos_i = uncap_ufro_idx[pos_mask]
            u_pos = raw_upf[pos_mask]
            cu_plus = u_pos + acc_pct[pos_i]
            cu_minus = -u_pos + acc_pct[pos_i]
            s_plus = solve_par_spread_vec(
                cu_plus,
                coupon_arr[pos_i],
                tenor_arr[pos_i],
                r=risk_free_rate,
                recovery=row_recovery[pos_i],
            )
            s_minus = solve_par_spread_vec(
                cu_minus,
                coupon_arr[pos_i],
                tenor_arr[pos_i],
                r=risk_free_rate,
                recovery=row_recovery[pos_i],
            )

            fin_plus = np.isfinite(s_plus)
            fin_minus = np.isfinite(s_minus)
            # Physical risk-free upper bound on coupon value: upfront above this cannot be negative-spread
            pos_cpn = coupon_arr[pos_i]
            rpv_rf = np.where(
                tenor_arr[pos_i] > 0,
                (1.0 - np.exp(-risk_free_rate * tenor_arr[pos_i])) / risk_free_rate,
                0.0,
            )
            u_max_tight = (pos_cpn / 10_000.0) * rpv_rf + acc_pct[pos_i] + 0.005
            high_cpn_uncertain = np.isfinite(pos_cpn) & (pos_cpn >= 300.0) & (u_pos <= u_max_tight)
            is_nova_like_pos = (event_arr[pos_i] == "NOVA") | corr_nova_arr[pos_i]

            only_plus = fin_plus & (~fin_minus) & (~high_cpn_uncertain) & (~is_nova_like_pos)
            if only_plus.any():
                hit_i = pos_i[only_plus]
                par_bps[hit_i] = s_plus[only_plus]
                src[hit_i] = "ufro_unambiguous"
                clean_puf_pct[hit_i] = cu_plus[only_plus] * 100.0
                eff_recovery[hit_i] = row_recovery[hit_i]

            only_minus = (~fin_plus) & fin_minus & (~is_nova_like_pos)
            if only_minus.any():
                hit_i = pos_i[only_minus]
                par_bps[hit_i] = s_minus[only_minus]
                src[hit_i] = "ufro_unambiguous"
                clean_puf_pct[hit_i] = cu_minus[only_minus] * 100.0
                eff_recovery[hit_i] = row_recovery[hit_i]

            both_ok = (fin_plus | fin_minus) & (~only_plus) & (~only_minus)
            if both_ok.any():
                anchor_sources = {"direct_bps", "direct_spread", "clean_price", "ufro_signed"}
                base_ok = (
                    (notional > 0.0)
                    & (notional_usd >= 50_000.0)
                    & (event_arr != "NOVA")
                    & (~corr_nova_arr)
                    & valid_ts
                    & np.isfinite(tenor_arr)
                    & (tenor_arr >= 0.05)
                    & np.isfinite(par_bps)
                    & (par_bps >= 0.5)
                    & (par_bps <= 50_000.0)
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

                # Downgrade corrupted ufro_unambiguous outliers contradicting Tier-1 anchors
                newt_unamb_by_issuer: dict[str, tuple[np.ndarray, np.ndarray]] = {}
                trad_unamb_mask = (
                    (src == "ufro_unambiguous")
                    & (~is_capped)
                    & (action_arr == "NEWT")
                    & (event_arr == "TRAD")
                    & (~backdated_arr)
                    & base_ok
                )
                if trad_unamb_mask.any():
                    u_df = pd.DataFrame(
                        {
                            "issuer": df["issuer"].values[trad_unamb_mask],
                            "ts": ts_sec[trad_unamb_mask],
                            "s": par_bps[trad_unamb_mask],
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
                window_15d = 15.0 * 86_400.0
                for u_idx in unamb_indices:
                    p = float(par_bps[u_idx])
                    issuer = str(df["issuer"].iloc[u_idx])
                    t_i = float(ts_sec[u_idx])
                    tb = str(tenor_buckets_arr[u_idx])
                    t_y = float(tenor_arr[u_idx])
                    act = action_arr[u_idx]
                    ref_t1 = _lookup_tier1_anchor(issuer, t_i, tb, t_y)
                    corrob = 0
                    entry_u = newt_unamb_by_issuer.get(issuer)
                    if entry_u is not None:
                        ut_arr, us_arr = entry_u
                        lo = int(np.searchsorted(ut_arr, t_i - window_15d, side="left"))
                        hi = int(np.searchsorted(ut_arr, t_i + window_15d, side="right"))
                        for s_other in us_arr[lo:hi]:
                            if s_other > 0 and max(p, float(s_other)) / min(p, float(s_other)) <= 1.5:
                                corrob += 1
                                if corrob >= 2:
                                    break
                    is_bad_unamb = False
                    if act != "NEWT" and ref_t1 is not None and ref_t1 > 0 and max(p, ref_t1) / min(p, ref_t1) >= 2.5:
                        is_bad_unamb = True
                    elif ref_t1 is not None and ref_t1 > 0 and max(p, ref_t1) / min(p, ref_t1) >= 2.2 and abs(p - ref_t1) > 150.0 and corrob < 2:
                        is_bad_unamb = True
                    if is_bad_unamb:
                        if backdated_arr[u_idx] or nova_blk_arr[u_idx] or corr_nova_arr[u_idx]:
                            src[u_idx] = "bilateral_action"
                            par_bps[u_idx] = np.nan
                            clean_puf_pct[u_idx] = np.nan
                            is_nova_split_post[u_idx] = True
                        else:
                            src[u_idx] = "ufro_ambiguous"

                # Rebuild Tier-1B anchor maps after pruning downgraded rows
                tier1b_mask = (src == "ufro_unambiguous") & (~is_capped) & (action_arr == "NEWT") & base_ok
                t1b_by_issuer_tenor, t1b_by_issuer_long = _build_anchor_maps(tier1b_mask)

                # Tier 2 cross-coupon data per issuer (uncapped non-NOVA prints only)
                dual_i = pos_i[both_ok]
                dual_plus = s_plus[both_ok]
                dual_minus = s_minus[both_ok]
                dual_cup = cu_plus[both_ok]
                dual_cum = cu_minus[both_ok]
                dual_df = pd.DataFrame(
                    {
                        "idx": dual_i,
                        "issuer": df["issuer"].values[dual_i],
                        "event_type": event_arr[dual_i],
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
                    & (dual_df["event_type"] != "NOVA")
                    & (~corr_nova_arr[dual_i])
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

                # Unified 4-hop anchor resolution + guarded local propagation + NOVA/backdated outlier guards
                prop_by_iss_ten: dict[tuple[str, str], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
                prop_by_iss_long: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
                for hop in range(4):
                    chg = 0
                    for row_idx, sp, sm, cup, cum in zip(dual_i, dual_plus, dual_minus, dual_cup, dual_cum):
                        if hop > 0 and src[row_idx] != "ufro_ambiguous":
                            continue
                        issuer = str(df["issuer"].iloc[row_idx])
                        t_i = float(ts_sec[row_idx])
                        t_y = float(tenor_arr[row_idx])
                        tb = str(tenor_buckets_arr[row_idx])
                        nlike = (event_arr[row_idx] == "NOVA") or bool(corr_nova_arr[row_idx])
                        anc = _lookup_tier1_anchor(issuer, t_i, tb, t_y)
                        if anc is None:
                            anc = _lookup_tier2_anchor(issuer, t_i, t_y)
                        if anc is None:
                            ice_p = _lookup_ice_prior(issuer, bool(is_sub_arr[row_idx]), t_i)
                            if ice_p is not None:
                                anc = _scale_for_tenor(ice_p[0], ice_p[1], t_y, same_bucket=(tb == "5Y"))
                        if (
                            anc is None
                            and hop > 0
                            and np.isfinite(sp)
                            and sp > 0
                            and np.isfinite(sm)
                            and sm > 0
                            and max(sp, sm) / min(sp, sm) >= 1.5
                        ):
                            rp_s = _window_anchor_corroborated(prop_by_iss_ten.get((issuer, tb)), t_i, min_k=3)
                            if rp_s is not None:
                                anc = _scale_for_tenor(rp_s[0], rp_s[1], t_y, same_bucket=True)
                            else:
                                rp_l = _window_anchor_corroborated(prop_by_iss_long.get(issuer), t_i, min_k=3)
                                if rp_l is not None:
                                    anc = _scale_for_tenor(rp_l[0], rp_l[1], t_y, same_bucket=False)

                        if anc is not None and np.isfinite(sp) and sp > 0 and np.isfinite(sm) and sm > 0:
                            if abs(np.log(sm / anc)) <= abs(np.log(sp / anc)):
                                chosen, chosen_cu = float(sm), float(cum)
                            else:
                                chosen, chosen_cu = float(sp), float(cup)
                            if nlike and (nova_blk_arr[row_idx] or abs(chosen - anc) > max(0.35 * anc, 50.0)):
                                par_bps[row_idx] = np.nan
                                clean_puf_pct[row_idx] = np.nan
                                src[row_idx] = "bilateral_action"
                                is_nova_split_post[row_idx] = True
                            elif (
                                max(chosen, anc) / min(chosen, anc) >= 2.2
                                and abs(chosen - anc) > 150.0
                                and (nlike or action_arr[row_idx] != "NEWT" or backdated_arr[row_idx])
                            ):
                                if nlike or nova_blk_arr[row_idx]:
                                    par_bps[row_idx] = np.nan
                                    clean_puf_pct[row_idx] = np.nan
                                    src[row_idx] = "bilateral_action"
                                    is_nova_split_post[row_idx] = True
                                else:
                                    par_bps[row_idx] = chosen
                                    clean_puf_pct[row_idx] = chosen_cu * 100.0
                                    eff_recovery[row_idx] = float(row_recovery[row_idx])
                                    src[row_idx] = "ufro_ambiguous"
                            else:
                                par_bps[row_idx] = chosen
                                clean_puf_pct[row_idx] = chosen_cu * 100.0
                                eff_recovery[row_idx] = float(row_recovery[row_idx])
                                src[row_idx] = "ufro_anchored"
                                chg += 1
                        elif anc is not None and np.isfinite(sp) and sp > 0 and not np.isfinite(sm):
                            if nlike:
                                if (not nova_blk_arr[row_idx]) and abs(float(sp) - anc) <= max(0.25 * anc, 40.0):
                                    par_bps[row_idx] = float(sp)
                                    clean_puf_pct[row_idx] = float(cup) * 100.0
                                    eff_recovery[row_idx] = float(row_recovery[row_idx])
                                    src[row_idx] = "ufro_anchored"
                                else:
                                    par_bps[row_idx] = np.nan
                                    clean_puf_pct[row_idx] = np.nan
                                    src[row_idx] = "bilateral_action"
                                    is_nova_split_post[row_idx] = True
                            elif anc >= 250.0 and (max(float(sp), anc) / min(float(sp), anc) <= 2.2 or abs(float(sp) - anc) <= 150.0):
                                par_bps[row_idx] = float(sp)
                                clean_puf_pct[row_idx] = float(cup) * 100.0
                                eff_recovery[row_idx] = float(row_recovery[row_idx])
                                src[row_idx] = "ufro_anchored"
                                chg += 1
                            elif backdated_arr[row_idx] or nova_blk_arr[row_idx]:
                                par_bps[row_idx] = np.nan
                                clean_puf_pct[row_idx] = np.nan
                                src[row_idx] = "bilateral_action"
                                is_nova_split_post[row_idx] = True
                            else:
                                par_bps[row_idx] = float(sp)
                                clean_puf_pct[row_idx] = float(cup) * 100.0
                                eff_recovery[row_idx] = float(row_recovery[row_idx])
                                src[row_idx] = "ufro_ambiguous"
                        elif anc is not None and np.isfinite(sm) and sm > 0 and not np.isfinite(sp):
                            if nlike and (nova_blk_arr[row_idx] or abs(float(sm) - anc) > max(0.35 * anc, 50.0)):
                                par_bps[row_idx] = np.nan
                                clean_puf_pct[row_idx] = np.nan
                                src[row_idx] = "bilateral_action"
                                is_nova_split_post[row_idx] = True
                            else:
                                par_bps[row_idx] = float(sm)
                                clean_puf_pct[row_idx] = float(cum) * 100.0
                                eff_recovery[row_idx] = float(row_recovery[row_idx])
                                src[row_idx] = "ufro_anchored"
                                chg += 1
                        elif hop == 0 and bool(is_core_arr[row_idx]) and not nlike:
                            if bool(wide_arr[row_idx]) or not np.isfinite(sm):
                                par_bps[row_idx] = float(sp)
                                clean_puf_pct[row_idx] = float(cup) * 100.0
                            else:
                                par_bps[row_idx] = float(sm)
                                clean_puf_pct[row_idx] = float(cum) * 100.0
                            eff_recovery[row_idx] = float(row_recovery[row_idx])
                            src[row_idx] = "ufro_prior"
                        elif hop == 0:
                            if nlike and (not np.isfinite(sm)) and (nova_blk_arr[row_idx] or (np.isfinite(sp) and float(sp) >= 1000.0)):
                                par_bps[row_idx] = np.nan
                                clean_puf_pct[row_idx] = np.nan
                                src[row_idx] = "bilateral_action"
                                is_nova_split_post[row_idx] = True
                            else:
                                cpn = coupon_arr[row_idx]
                                if np.isfinite(cpn) and cpn >= 300.0 and np.isfinite(sm):
                                    par_bps[row_idx] = float(sm)
                                    clean_puf_pct[row_idx] = float(cum) * 100.0
                                elif np.isfinite(sp):
                                    par_bps[row_idx] = float(sp)
                                    clean_puf_pct[row_idx] = float(cup) * 100.0
                                else:
                                    par_bps[row_idx] = float(sm)
                                    clean_puf_pct[row_idx] = float(cum) * 100.0
                                eff_recovery[row_idx] = float(row_recovery[row_idx])
                                src[row_idx] = "ufro_ambiguous"
                    if chg == 0:
                        break
                    prop_mask = (
                        (src == "ufro_anchored")
                        & (~is_capped)
                        & (action_arr == "NEWT")
                        & (event_arr == "TRAD")
                        & (notional > 0.0)
                        & (notional_usd >= 50_000.0)
                        & (event_arr != "NOVA")
                        & (~corr_nova_arr)
                        & valid_ts
                        & np.isfinite(tenor_arr)
                        & (tenor_arr >= 0.05)
                        & np.isfinite(par_bps)
                        & (par_bps >= 0.5)
                        & (par_bps <= 50_000.0)
                    )
                    prop_by_iss_ten, prop_by_iss_long = _build_anchor_maps(prop_mask)

    # =========================================================================
    # PASS 2: Tiered Capped-Notional UFRO Resolution (never blanket-dropped)
    # =========================================================================
    cap_ufro_idx = np.where(m_ufro & is_capped)[0]
    if len(cap_ufro_idx) == 0:
        return exact_5m_fp, cap_basis, is_nova_split_post

    exact_sources = {"direct_bps", "direct_spread", "clean_price", "ufro_signed"}
    uncap_trusted_sources = {"ufro_unambiguous", "ufro_anchored", "ufro_prior"}
    cap_anchor_mask = (
        (
            np.isin(src, list(exact_sources))
            | ((~is_capped) & np.isin(src, list(uncap_trusted_sources)))
        )
        & (notional > 0.0)
        & (notional_usd >= 50_000.0)
        & (event_arr != "NOVA")
        & (~corr_nova_arr)
        & valid_ts
        & np.isfinite(tenor_arr)
        & (tenor_arr >= 0.05)
        & np.isfinite(par_bps)
        & (par_bps >= 0.5)
        & (par_bps <= 50_000.0)
    )
    cap_by_iss_ten, cap_by_iss_long = _build_anchor_maps(cap_anchor_mask)

    # Uncapped same-day, same-tenor upfront rate map for short-tenor rate-locked verification
    ur_map: dict[tuple[str, object, str, float], list[float]] = defaultdict(list)
    for _ui in uncap_ufro_idx:
        if (
            event_arr[_ui] != "NOVA"
            and (not corr_nova_arr[_ui])
            and notional[_ui] > 0.0
            and np.isfinite(pmt_conv[_ui])
            and np.isfinite(coupon_arr[_ui])
        ):
            ur_map[
                (
                    str(df["issuer"].iloc[_ui]),
                    df["trade_date"].iloc[_ui],
                    str(tenor_buckets_arr[_ui]),
                    float(np.round(coupon_arr[_ui])),
                )
            ].append(abs(float(pmt_conv[_ui])) / float(notional[_ui]))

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

    # Vectorized batch solver for all capped UFRO rows (eliminates ~180k scalar solver calls)
    cap_pmt = pmt_conv[cap_ufro_idx]
    cap_not = notional[cap_ufro_idx]
    cap_cpn = coupon_arr[cap_ufro_idx]
    cap_ten = tenor_arr[cap_ufro_idx]
    cap_acc = acc_pct[cap_ufro_idx]
    cap_rec = row_recovery[cap_ufro_idx]
    cap_ccy = [str(notional_ccy[i]) for i in cap_ufro_idx]
    clip_n_arr = np.array(
        [STANDARD_INST_CLIP_BY_CCY.get(c, (cap_not[k], ""))[0] for k, c in enumerate(cap_ccy)],
        dtype=float,
    )
    clip_b_arr = [STANDARD_INST_CLIP_BY_CCY.get(c, (cap_not[k], ""))[1] for k, c in enumerate(cap_ccy)]
    ur_rep = cap_pmt / cap_not
    ur_clp = cap_pmt / clip_n_arr

    cu_pr = np.abs(ur_rep) + cap_acc
    cu_mr = -np.abs(ur_rep) + cap_acc
    cu_nr = ur_rep + cap_acc
    spr_all = solve_par_spread_vec(cu_pr, cap_cpn, cap_ten, r=risk_free_rate, recovery=cap_rec)
    smr_all = solve_par_spread_vec(cu_mr, cap_cpn, cap_ten, r=risk_free_rate, recovery=cap_rec)
    snr_all = solve_par_spread_vec(cu_nr, cap_cpn, cap_ten, r=risk_free_rate, recovery=cap_rec)

    need_clip = np.array(
        [(cap_ccy[k] != "USD") and (cap_not[k] < clip_n_arr[k]) and (clip_b_arr[k] != "") for k in range(len(cap_ufro_idx))],
        dtype=bool,
    )
    spc_all = np.full(len(cap_ufro_idx), np.nan, dtype=float)
    smc_all = np.full(len(cap_ufro_idx), np.nan, dtype=float)
    snc_all = np.full(len(cap_ufro_idx), np.nan, dtype=float)
    cu_pc = np.abs(ur_clp) + cap_acc
    cu_mc = -np.abs(ur_clp) + cap_acc
    cu_nc = ur_clp + cap_acc
    if need_clip.any():
        spc_all[need_clip] = solve_par_spread_vec(
            cu_pc[need_clip], cap_cpn[need_clip], cap_ten[need_clip], r=risk_free_rate, recovery=cap_rec[need_clip]
        )
        smc_all[need_clip] = solve_par_spread_vec(
            cu_mc[need_clip], cap_cpn[need_clip], cap_ten[need_clip], r=risk_free_rate, recovery=cap_rec[need_clip]
        )
        snc_all[need_clip] = solve_par_spread_vec(
            cu_nc[need_clip], cap_cpn[need_clip], cap_ten[need_clip], r=risk_free_rate, recovery=cap_rec[need_clip]
        )

    for k, idx in enumerate(cap_ufro_idx):
        cpn = float(cap_cpn[k])
        ten = float(cap_ten[k])
        acc = float(cap_acc[k])
        rec_i = float(cap_rec[k])
        issuer = str(df["issuer"].iloc[idx])
        tb = str(tenor_buckets_arr[idx])
        t_i = float(ts_sec[idx])
        is_sub = bool(is_sub_arr[idx])

        if not np.isfinite(cpn) or not np.isfinite(ten) or ten < 0.05:
            continue

        u_fp = abs(float(ur_clp[k]))
        exact_5m_fp[idx] = _near_eighth_upfront(u_fp + acc) or _near_eighth_upfront(u_fp - acc)

        candidates: list[tuple[float, str, float]] = []
        default_reported = float("nan")
        default_reported_cu = float("nan")
        if ur_rep[k] < 0:
            s_val = float(snr_all[k])
            if np.isfinite(s_val) and s_val > 0:
                candidates.append((s_val, "reported_cap", float(cu_nr[k])))
                default_reported = s_val
                default_reported_cu = float(cu_nr[k])
        else:
            sp_v = float(spr_all[k])
            sm_v = float(smr_all[k])
            if np.isfinite(sp_v) and sp_v > 0:
                candidates.append((sp_v, "reported_cap", float(cu_pr[k])))
            if np.isfinite(sm_v) and sm_v > 0:
                candidates.append((sm_v, "reported_cap", float(cu_mr[k])))
            prefer_minus = (cpn >= 300.0 and not (bool(is_core_arr[idx]) and bool(wide_arr[idx])))
            if prefer_minus and np.isfinite(sm_v) and sm_v > 0:
                default_reported, default_reported_cu = sm_v, float(cu_mr[k])
            elif np.isfinite(sp_v) and sp_v > 0:
                default_reported, default_reported_cu = sp_v, float(cu_pr[k])
            elif np.isfinite(sm_v) and sm_v > 0:
                default_reported, default_reported_cu = sm_v, float(cu_mr[k])

        if need_clip[k]:
            basis_c = clip_b_arr[k]
            if ur_clp[k] < 0:
                sv_c = float(snc_all[k])
                if np.isfinite(sv_c) and sv_c > 0:
                    candidates.append((sv_c, basis_c, float(cu_nc[k])))
            else:
                spc_v = float(spc_all[k])
                smc_v = float(smc_all[k])
                if np.isfinite(spc_v) and spc_v > 0:
                    candidates.append((spc_v, basis_c, float(cu_pc[k])))
                if np.isfinite(smc_v) and smc_v > 0:
                    candidates.append((smc_v, basis_c, float(cu_mc[k])))

        # Short-tenor near-coupon guardrail (< 1.5Y and < 1% upfront ratio)
        if ten < 1.5 and abs(float(ur_rep[k])) < 0.01:
            if ur_rep[k] < 0:
                s_cand, cu_sel = float(snr_all[k]), float(cu_nr[k])
            elif np.isfinite(spr_all[k]):
                s_cand, cu_sel = float(spr_all[k]), float(cu_pr[k])
            else:
                s_cand, cu_sel = float(smr_all[k]), float(cu_mr[k])
            if np.isfinite(s_cand) and s_cand > 0:
                par_bps[idx] = s_cand
                src[idx] = "low_confidence_capped"
                cap_basis[idx] = "reported_cap"
                clean_puf_pct[idx] = cu_sel * 100.0
                eff_recovery[idx] = rec_i
                anc_res_st = _lookup_capped_anchor(issuer, is_sub, t_i, tb, ten) if valid_ts[idx] else None
                if anc_res_st is not None and candidates:
                    anc_st, same_ten_st = anc_res_st
                    ur_list = ur_map.get((issuer, df["trade_date"].iloc[idx], tb, float(np.round(cpn))), ())
                    rate_locked = any(abs(u_fp - u_r) <= 0.0010 for u_r in ur_list)
                    if same_ten_st and (exact_5m_fp[idx] or rate_locked):
                        best_s, best_basis, best_cu = min(candidates, key=lambda triple: abs(triple[0] - anc_st))
                        if abs(best_s - anc_st) <= max(0.15 * anc_st, 20.0):
                            par_bps[idx] = best_s
                            cap_basis[idx] = best_basis
                            clean_puf_pct[idx] = best_cu * 100.0
                            src[idx] = "ufro_capped_verified"
            continue

        if not candidates:
            continue

        anc_res = _lookup_capped_anchor(issuer, is_sub, t_i, tb, ten) if valid_ts[idx] else None
        if anc_res is not None:
            anc, same_tenor = anc_res
            tol = max(0.15 * anc, 25.0) if same_tenor else max(0.20 * anc, 35.0)
            best_s, best_basis, best_cu = min(candidates, key=lambda triple: abs(triple[0] - anc))
            par_bps[idx] = best_s
            cap_basis[idx] = best_basis
            clean_puf_pct[idx] = best_cu * 100.0
            eff_recovery[idx] = rec_i
            nova_blk_reject = (
                (event_arr[idx] == "NOVA" or bool(corr_nova_arr[idx]))
                and bool(nova_blk_arr[idx])
                and abs(best_s - anc) > max(0.12 * anc, 20.0)
            )
            if abs(best_s - anc) <= tol and not nova_blk_reject:
                src[idx] = "ufro_capped_verified"
            else:
                src[idx] = "ufro_capped_block_outlier"
        else:
            if np.isfinite(default_reported) and default_reported > 0:
                par_bps[idx] = default_reported
                cap_basis[idx] = "reported_cap"
                clean_puf_pct[idx] = default_reported_cu * 100.0
                eff_recovery[idx] = rec_i
                src[idx] = "ufro_capped_unanchored"
            else:
                best_s, best_basis, best_cu = candidates[0]
                par_bps[idx] = best_s
                cap_basis[idx] = best_basis
                clean_puf_pct[idx] = best_cu * 100.0
                eff_recovery[idx] = rec_i
                src[idx] = "ufro_capped_unanchored"

    return exact_5m_fp, cap_basis, is_nova_split_post


def _solve_uwin_audit_spreads(
    df: pd.DataFrame,
    par_bps: np.ndarray,
    src: np.ndarray,
    has_uwin: np.ndarray,
    eff_cpn: np.ndarray,
    row_recovery: np.ndarray,
    clean_puf_pct: np.ndarray,
    eff_recovery: np.ndarray,
    risk_free_rate: float,
    ice_priors: dict[tuple[str, bool], tuple] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
) -> None:
    """Solve isolated audit-only par spreads for UWIN unwind rows at close-out (event_ts).

    Strictly never modifies ``src`` (keeps ``bilateral_action``) and never feeds any anchor pool.
    """
    uwin_idx = np.flatnonzero(has_uwin)
    if len(uwin_idx) == 0:
        return

    notional = df["notional"].fillna(0.0).to_numpy(dtype=float)
    other_pmt = pd.to_numeric(df["other_pmt"], errors="coerce").to_numpy(dtype=float)
    notional_ccy = df["notional_ccy"].fillna("").astype(str).str.strip().str.upper().to_numpy(dtype=object)
    other_pmt_ccy = df["other_pmt_ccy"].fillna("").astype(str).str.strip().str.upper().to_numpy(dtype=object)
    is_sub_arr = df["is_sub"].fillna(False).astype(bool).to_numpy(dtype=bool)
    is_capped = df["is_capped"].fillna(False).astype(bool).to_numpy(dtype=bool)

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

    # Build finalized Clean anchor pool keyed by issuer (and issuer, tenor_bucket)
    clean_sources = {
        "direct_bps",
        "direct_spread",
        "clean_price",
        "ufro_signed",
        "ufro_unambiguous",
        "ufro_anchored",
        "ufro_prior",
    }
    anc_mask = (
        np.isin(src, list(clean_sources))
        & (~has_uwin)
        & np.isfinite(par_bps)
        & (par_bps >= 0.5)
        & (par_bps <= 50_000.0)
        & df["exec_ts"].notna().to_numpy(dtype=bool)
    )
    ts_exec_sec = (
        (df["exec_ts"] - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().fillna(0.0).to_numpy(dtype=float)
    )
    ts_event_sec = (
        (df["event_ts"].fillna(df["exec_ts"]) - pd.Timestamp("1970-01-01", tz="UTC"))
        .dt.total_seconds()
        .fillna(0.0)
        .to_numpy(dtype=float)
    )
    ev_dt = df["event_ts"].fillna(df["exec_ts"])
    ev_dates = ev_dt.dt.date
    ev_tenor_yrs = ((df["exp_dt"] - ev_dt).dt.days / 365.25).to_numpy(dtype=float)
    ev_tenor_valid = np.where((ev_tenor_yrs >= 0.05) & (ev_tenor_yrs <= 30.0), ev_tenor_yrs, np.nan)
    ev_buckets = bucket_tenor(pd.Series(ev_tenor_valid, index=df.index)).to_numpy(dtype=object)
    eff_series = df["eff_dt"] if "eff_dt" in df.columns else None
    ev_acc_pct = compute_isda_accrued_pct(ev_dates, eff_cpn, effective_dates=eff_series)

    by_iss: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    by_iss_tb: dict[tuple[str, str], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    if anc_mask.any():
        t_df = pd.DataFrame(
            {
                "issuer": df["issuer"].values[anc_mask],
                "tb": df["tenor_bucket"].values[anc_mask],
                "ts": ts_exec_sec[anc_mask],
                "s": par_bps[anc_mask],
                "ten": df["tenor_yrs"].values[anc_mask],
            }
        ).sort_values("ts")
        for iss, grp in t_df.groupby("issuer", sort=False):
            by_iss[str(iss)] = (
                grp["ts"].to_numpy(dtype=float),
                grp["s"].to_numpy(dtype=float),
                grp["ten"].to_numpy(dtype=float),
            )
        for (iss, tb), grp in t_df.groupby(["issuer", "tb"], sort=False):
            by_iss_tb[(str(iss), str(tb))] = (
                grp["ts"].to_numpy(dtype=float),
                grp["s"].to_numpy(dtype=float),
                grp["ten"].to_numpy(dtype=float),
            )

    def _lookup_ev_anchor(issuer: str, is_sub: bool, tb: str, t_ev: float, t_y: float) -> tuple[float, bool] | None:
        def _win(entry, same_b: bool) -> tuple[float, bool] | None:
            if entry is None:
                return None
            t_arr, s_arr, ten_arr = entry
            for win_days in (3.0, 10.0, 21.0, 45.0, 60.0, 90.0):
                w = win_days * 86_400.0
                lo = int(np.searchsorted(t_arr, t_ev - w, side="left"))
                hi = int(np.searchsorted(t_arr, t_ev + w, side="right"))
                if (hi - lo) >= (2 if win_days == 90.0 else 1):
                    anc_s = float(np.median(s_arr[lo:hi]))
                    anc_t = float(np.median(ten_arr[lo:hi]))
                    if anc_s < 700.0 and np.isfinite(t_y) and t_y > 0 and np.isfinite(anc_t) and anc_t > 0:
                        if (same_b and t_y < anc_t * 0.85) or ((not same_b) and t_y < anc_t):
                            alpha = 0.75 if anc_s <= 350.0 else 0.75 * (700.0 - anc_s) / 350.0
                            anc_s = anc_s * max(0.25, (t_y / anc_t) ** alpha)
                    return anc_s, same_b
            return None

        def _brk(entry, same_b: bool) -> tuple[float, bool] | None:
            if entry is None:
                return None
            t_arr, s_arr, _ten_arr = entry
            pos = int(np.searchsorted(t_arr, t_ev, side="right"))
            if pos <= 0 or pos >= len(t_arr):
                return None
            tl, th = float(t_arr[pos - 1]), float(t_arr[pos])
            if (t_ev - tl) > 210.0 * 86_400.0 or (th - t_ev) > 210.0 * 86_400.0:
                return None
            sl, sh = float(s_arr[pos - 1]), float(s_arr[pos])
            if sl <= 0 or sh <= 0 or max(sl, sh) / min(sl, sh) > 2.2:
                return None
            w = (t_ev - tl) / max(th - tl, 1.0)
            return float(np.exp(np.log(sl) + w * (np.log(sh) - np.log(sl)))), same_b

        for entry, sb in ((by_iss_tb.get((issuer, tb)), True), (by_iss.get(issuer), False)):
            res = _win(entry, sb) or _brk(entry, sb)
            if res is not None:
                return res
        if ice_priors:
            ek = _norm_entity_key(issuer)
            ip = ice_priors.get((ek, is_sub))
            if ip is not None:
                if isinstance(ip[0], np.ndarray) and len(ip[0]) > 0:
                    pos = int(np.searchsorted(ip[0], t_ev))
                    best_d, best_s = float("inf"), None
                    for cand in (pos - 1, pos):
                        if 0 <= cand < len(ip[0]):
                            d = abs(t_ev - float(ip[0][cand]))
                            if d < best_d:
                                best_d = d
                                best_s = float(ip[1][cand])
                    if best_s is not None and best_d <= 45.0 * 86_400.0:
                        return best_s, (tb == "5Y")
                elif not isinstance(ip[0], np.ndarray) and abs(t_ev - float(ip[2])) <= 45.0 * 86_400.0:
                    return float(ip[0]), (tb == "5Y")
        return None

    # Filter eligible UWIN rows and solve in vectorized batches (no per-row scalar calls)
    cand_idx: list[int] = []
    cand_pmt_c: list[float] = []
    cand_clip_n: list[float] = []
    cand_need_clip: list[bool] = []
    notional_usd_arr = (
        df["notional_usd"].fillna(0.0).to_numpy(dtype=float) if "notional_usd" in df.columns else notional
    )
    for idx in uwin_idx:
        if np.isfinite(par_bps[idx]) and par_bps[idx] > 0:
            continue
        if not np.isfinite(other_pmt[idx]) or other_pmt[idx] == 0.0:
            continue
        if notional[idx] <= 0.0 or notional_usd_arr[idx] < 50_000.0:
            continue
        if not np.isfinite(eff_cpn[idx]) or not np.isfinite(ev_tenor_valid[idx]):
            continue
        nc = str(notional_ccy[idx] or "")
        oc = str(other_pmt_ccy[idx] or "")
        if ";" in nc or ";" in oc:
            continue
        pmt_c = float(other_pmt[idx])
        if nc and oc and nc != oc:
            fx_n = fx_map.get(nc)
            fx_o = fx_map.get(oc)
            if fx_n is None or fx_o is None or fx_n <= 0 or fx_o <= 0:
                continue
            pmt_c = pmt_c * (fx_o / fx_n)
        if (not is_capped[idx]) and abs(pmt_c / notional[idx]) >= 0.98:
            continue
        clip_info = STANDARD_INST_CLIP_BY_CCY.get(nc)
        clip_n = float(clip_info[0]) if clip_info is not None else float(notional[idx])
        need_c = bool(is_capped[idx] and nc != "USD" and clip_info is not None and notional[idx] < clip_n)
        cand_idx.append(int(idx))
        cand_pmt_c.append(pmt_c)
        cand_clip_n.append(clip_n)
        cand_need_clip.append(need_c)

    if not cand_idx:
        return

    ci = np.asarray(cand_idx, dtype=int)
    pc = np.asarray(cand_pmt_c, dtype=float)
    cn = np.asarray(cand_clip_n, dtype=float)
    nc_mask = np.asarray(cand_need_clip, dtype=bool)
    u_not = notional[ci]
    u_cpn = eff_cpn[ci]
    u_ten = ev_tenor_valid[ci]
    u_acc = ev_acc_pct[ci]
    u_rec = row_recovery[ci]

    ur = pc / u_not
    uc_p = np.abs(ur) + u_acc
    uc_m = -np.abs(ur) + u_acc
    uc_n = ur + u_acc
    sp_u = solve_par_spread_vec(uc_p, u_cpn, u_ten, r=risk_free_rate, recovery=u_rec)
    sm_u = solve_par_spread_vec(uc_m, u_cpn, u_ten, r=risk_free_rate, recovery=u_rec)
    sn_u = solve_par_spread_vec(uc_n, u_cpn, u_ten, r=risk_free_rate, recovery=u_rec)

    spc_u = np.full(len(ci), np.nan, dtype=float)
    smc_u = np.full(len(ci), np.nan, dtype=float)
    snc_u = np.full(len(ci), np.nan, dtype=float)
    urc = pc / cn
    ucc_p = np.abs(urc) + u_acc
    ucc_m = -np.abs(urc) + u_acc
    ucc_n = urc + u_acc
    if nc_mask.any():
        spc_u[nc_mask] = solve_par_spread_vec(ucc_p[nc_mask], u_cpn[nc_mask], u_ten[nc_mask], r=risk_free_rate, recovery=u_rec[nc_mask])
        smc_u[nc_mask] = solve_par_spread_vec(ucc_m[nc_mask], u_cpn[nc_mask], u_ten[nc_mask], r=risk_free_rate, recovery=u_rec[nc_mask])
        snc_u[nc_mask] = solve_par_spread_vec(ucc_n[nc_mask], u_cpn[nc_mask], u_ten[nc_mask], r=risk_free_rate, recovery=u_rec[nc_mask])

    for k, idx in enumerate(ci):
        cands: list[tuple[float, float]] = []
        if ur[k] < 0:
            if np.isfinite(sn_u[k]) and sn_u[k] > 0:
                cands.append((float(sn_u[k]), float(uc_n[k])))
        else:
            if np.isfinite(sp_u[k]) and sp_u[k] > 0:
                cands.append((float(sp_u[k]), float(uc_p[k])))
            if np.isfinite(sm_u[k]) and sm_u[k] > 0:
                cands.append((float(sm_u[k]), float(uc_m[k])))
        if nc_mask[k]:
            if urc[k] < 0:
                if np.isfinite(snc_u[k]) and snc_u[k] > 0:
                    cands.append((float(snc_u[k]), float(ucc_n[k])))
            else:
                if np.isfinite(spc_u[k]) and spc_u[k] > 0:
                    cands.append((float(spc_u[k]), float(ucc_p[k])))
                if np.isfinite(smc_u[k]) and smc_u[k] > 0:
                    cands.append((float(smc_u[k]), float(ucc_m[k])))
        if not cands:
            continue
        anc_res = _lookup_ev_anchor(
            str(df["issuer"].iloc[idx]),
            bool(is_sub_arr[idx]),
            str(ev_buckets[idx]),
            float(ts_event_sec[idx]),
            float(u_ten[k]),
        )
        if anc_res is None:
            continue
        anc, _same_t = anc_res
        tol = max(0.15 * anc, 25.0) if is_capped[idx] else max(0.20 * anc, 35.0)
        best_s, best_cu = min(cands, key=lambda pair: abs(pair[0] - anc))
        if abs(best_s - anc) <= tol:
            par_bps[idx] = best_s
            clean_puf_pct[idx] = best_cu * 100.0
            eff_recovery[idx] = float(u_rec[k])


def _parse_single_cds_csv(
    source: Path | io.BytesIO,
    report_dt: str | None = None,
    source_label: str = "",
) -> pd.DataFrame:
    """Read one DTCC CSV (from disk Path or in-memory BytesIO), filter to single-name CDS, and normalize columns."""
    label = source_label or (source.name if isinstance(source, Path) else "<stream>")
    try:
        raw = pd.read_csv(source, dtype=str, low_memory=False)
    except Exception as exc:
        print(f"[warn] Skipping unreadable CSV {label}: {exc}")
        return pd.DataFrame(columns=ARCHIVE_RAW_COLS)
    if raw.empty:
        return pd.DataFrame(columns=ARCHIVE_RAW_COLS)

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
        return pd.DataFrame(columns=ARCHIVE_RAW_COLS)

    n_rows = int(mask.sum())

    pmt_amt_s, pmt_type_s, pmt_ccy_s, pmt_orig_multi = _extract_single_ufro_payment(
        _get_col(raw, cols_map, "Other payment amount")[mask],
        _get_col(raw, cols_map, "Other payment type")[mask],
        _get_col(raw, cols_map, "Other payment currency")[mask],
    )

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
            "other_pmt": _to_numeric_clean(pmt_amt_s).values,
            "other_pmt_type": pmt_type_s.values,
            "other_pmt_ccy": pmt_ccy_s.values,
            "upi": _get_col(raw, cols_map, "Unique Product Identifier")[mask].values,
            "report_date": np.full(n_rows, report_dt, dtype="object"),
        }
    )
    if pd.notna(pmt_orig_multi).any():
        sub[f"{RAW_EXTRA_PREFIX}Other payment (Original Multi-Leg)"] = pmt_orig_multi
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
    return sub


def _load_raw_cds_frames(paths: list[Path]) -> pd.DataFrame:
    """Read DTCC CSVs, apply Single-Name CDS instrument filtering, and return normalized raw rows."""
    frames: list[pd.DataFrame] = []
    for path in paths:
        sub = _parse_single_cds_csv(path, report_dt=_extract_report_date(path), source_label=path.name)
        if not sub.empty:
            frames.append(sub)
    if not frames:
        return pd.DataFrame(columns=ARCHIVE_RAW_COLS)
    return pd.concat(frames, ignore_index=True)


def process_cds_dataframe(
    df: pd.DataFrame,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    ice_priors: dict[tuple[str, bool], tuple] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
    ice_archive_parquet: Path | None = None,
) -> pd.DataFrame:
    """Deduplicate, enforce lifecycle hygiene, resolve issuers, filter bursts, and compute par spreads."""
    if df.empty:
        return pd.DataFrame()

    if ice_priors is None:
        ice_priors = load_ice_eod_priors(
            risk_free_rate=risk_free_rate,
            recovery=recovery,
            ice_archive_parquet=ice_archive_parquet,
        )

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
        df.attrs["excluded_trs_count"] = 0
        return df

    # Archive-safe Non-CDS TRS exclusion (purges legacy TRS rows inside Parquet archives too)
    trs_mask = _non_cds_trs_mask(df)
    excluded_trs_count = int(trs_mask.sum())
    if trs_mask.any():
        df = df[~trs_mask].copy()
    if df.empty:
        df.attrs["excluded_lifecycle_count"] = excluded_lifecycle_count
        df.attrs["excluded_lifecycle_by_action"] = {str(k): int(v) for k, v in excluded_by_action.items()}
        df.attrs["excluded_trs_count"] = excluded_trs_count
        return df

    df = _resolve_issuers_two_pass(df)
    if df.empty:
        return df
    df = df.reset_index(drop=True)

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

    n = len(df)
    bilateral_actions = {"MODI", "TERM", "EXER", "REVI"}
    bilateral_events = {"TERM", "EXER"}
    chum_events = {"COMP", "ETRM"}
    action_arr_pre = df["action"].to_numpy(dtype=object)
    event_arr_pre = df["event_type"].to_numpy(dtype=object)
    is_imm_exp = (df["exp_dt"].dt.day.eq(20) & df["exp_dt"].dt.month.isin([3, 6, 9, 12])).fillna(False).to_numpy(dtype=bool)
    has_nonzero_pmt = (df["other_pmt"].notna() & (df["other_pmt"].fillna(0.0) != 0.0)).to_numpy(dtype=bool)

    # Policy 1: UWIN unwind prints (after single-UFRO extraction) -> bilateral_action (bilateral:uwin)
    has_uwin = df["other_pmt_type"].fillna("").astype(str).str.contains(r"\bUWIN\b", case=False, regex=True).to_numpy(dtype=bool)

    # Policy 2: Multi-print block graph (simultaneous <=5s event blocks, CORR-of-NOVA ±60s, Original Dissemination ID chains)
    ev_raw_sec = (
        (df["event_ts"] - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().to_numpy(dtype=float)
    )
    ex_sec_arr = (
        (df["exec_ts"] - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().to_numpy(dtype=float)
    )
    ev_sec_filled = (
        (df["event_ts"].fillna(df["exec_ts"]) - pd.Timestamp("1970-01-01", tz="UTC"))
        .dt.total_seconds()
        .to_numpy(dtype=float)
    )
    is_backdated_stub = (
        np.isfinite(ev_raw_sec) & np.isfinite(ex_sec_arr) & ((ev_raw_sec - ex_sec_arr) > 2.0 * 86_400.0)
    )
    clrg_orig_ids = set(df.loc[df["event_type"] == "CLRG", "orig_id"].dropna().astype(str).tolist())
    nova_orig_ids = set(
        df.loc[(df["event_type"] == "NOVA") & df["action"].isin(["MODI", "TERM"]), "orig_id"]
        .dropna()
        .astype(str)
        .tolist()
    )
    dissem_strs = df["dissem_id"].fillna("").astype(str)
    is_clrg_linked = (event_arr_pre == "CLRG") | dissem_strs.isin(clrg_orig_ids).to_numpy(dtype=bool)
    is_nova_linked = (event_arr_pre == "NOVA") | dissem_strs.isin(nova_orig_ids).to_numpy(dtype=bool)

    in_nova_event_block = np.zeros(n, dtype=bool)
    ev_valid_pos = np.flatnonzero(np.isfinite(ev_sec_filled))
    if len(ev_valid_pos) > 1:
        iss_arr = df["issuer"].astype(str).to_numpy(dtype=object)
        ev_df = pd.DataFrame(
            {
                "pos": ev_valid_pos,
                "issuer": iss_arr[ev_valid_pos],
                "ev_sec": ev_sec_filled[ev_valid_pos],
                "is_life": np.isin(event_arr_pre[ev_valid_pos], ["NOVA", "MODI", "TERM"])
                | np.isin(action_arr_pre[ev_valid_pos], ["MODI", "TERM"]),
            }
        ).sort_values(["issuer", "ev_sec"], kind="mergesort")
        pos_s = ev_df["pos"].to_numpy(dtype=int)
        iss_s = ev_df["issuer"].to_numpy(dtype=object)
        sec_s = ev_df["ev_sec"].to_numpy(dtype=float)
        life_s = ev_df["is_life"].to_numpy(dtype=bool)
        start = 0
        m_ev = len(pos_s)
        for j in range(1, m_ev + 1):
            if j == m_ev or iss_s[j] != iss_s[start] or (sec_s[j] - sec_s[j - 1]) > 5.0:
                if (j - start) >= 2 and life_s[start:j].any():
                    in_nova_event_block[pos_s[start:j]] = True
                start = j

    # CORR rows with blank event_type matching a NOVA (issuer, notional, other_pmt) within ±60s of exec_ts
    is_corr_of_nova = np.zeros(n, dtype=bool)
    nova_sig_ts: dict[tuple[str, float, float], list[float]] = defaultdict(list)
    not_arr_pre = df["notional"].fillna(-1.0).to_numpy(dtype=float)
    pmt_arr_pre = df["other_pmt"].fillna(-1.0).to_numpy(dtype=float)
    iss_arr_all = df["issuer"].astype(str).to_numpy(dtype=object)
    for i in range(n):
        if event_arr_pre[i] == "NOVA" and np.isfinite(ex_sec_arr[i]) and not_arr_pre[i] > 0 and pmt_arr_pre[i] > 0:
            nova_sig_ts[(str(iss_arr_all[i]), round(float(not_arr_pre[i]), 0), round(float(pmt_arr_pre[i]), 2))].append(
                float(ex_sec_arr[i])
            )
    if nova_sig_ts:
        for i in range(n):
            if (
                action_arr_pre[i] == "CORR"
                and event_arr_pre[i] == ""
                and np.isfinite(ex_sec_arr[i])
                and not_arr_pre[i] > 0
                and pmt_arr_pre[i] > 0
            ):
                key = (str(iss_arr_all[i]), round(float(not_arr_pre[i]), 0), round(float(pmt_arr_pre[i]), 2))
                ts_list = nova_sig_ts.get(key)
                if ts_list and any(abs(float(ex_sec_arr[i]) - t0) <= 60.0 for t0 in ts_list):
                    is_corr_of_nova[i] = True

    is_split_lot_98 = (
        (~df["is_capped"].to_numpy(dtype=bool))
        & (df["notional"].fillna(0.0).to_numpy(dtype=float) > 0.0)
        & df["other_pmt"].notna().to_numpy(dtype=bool)
        & (
            (np.abs(df["other_pmt"].fillna(0.0).to_numpy(dtype=float)) / np.maximum(df["notional"].fillna(0.0).to_numpy(dtype=float), 1.0))
            >= 0.98
        )
    )
    is_bilateral_base = (df["action"].isin(bilateral_actions) | df["event_type"].isin(bilateral_events)).to_numpy(dtype=bool)
    is_nova_split_pre = (
        (~is_bilateral_base)
        & (~has_uwin)
        & is_split_lot_98
        & (is_nova_linked | in_nova_event_block | is_corr_of_nova | is_backdated_stub)
    )
    is_bilateral = is_bilateral_base | has_uwin | is_nova_split_pre

    is_all_quotes_blank = (
        df["other_pmt"].isna().to_numpy(dtype=bool)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
    )
    is_unpriced_nova = (~is_bilateral) & (event_arr_pre == "NOVA") & (~has_nonzero_pmt)
    is_chum_event = (~is_bilateral) & df["event_type"].isin(chum_events).to_numpy(dtype=bool)
    is_legacy_archive_burst = (
        (~is_bilateral)
        & (~is_chum_event)
        & is_all_quotes_blank
        & df["other_pmt_type"].isin(["UFRO", "UPFR"]).to_numpy(dtype=bool)
    )
    burst_cand_mask = (~is_bilateral) & (~is_chum_event) & (~is_unpriced_nova) & (~is_legacy_archive_burst)
    is_portfolio_burst = is_legacy_archive_burst.copy()
    if burst_cand_mask.any():
        fresh_burst = _detect_portfolio_burst_mask(df.loc[burst_cand_mask])
        if fresh_burst.any():
            is_portfolio_burst[np.flatnonzero(burst_cand_mask)[fresh_burst]] = True

    is_non_imm_blank_cpn_priced = (
        (~is_bilateral)
        & (~(is_imm_exp | df["coupon_bps"].notna().to_numpy(dtype=bool)))
        & (~is_all_quotes_blank)
        & (~is_portfolio_burst)
    )
    eligible_mask = (
        (~is_bilateral)
        & (~is_chum_event)
        & (~is_unpriced_nova)
        & (~is_portfolio_burst)
        & (~is_non_imm_blank_cpn_priced)
    )

    # Vectorized spread resolution + traceability arrays (native coupon_bps is NEVER overwritten)
    par_bps = np.full(n, np.nan, dtype=float)
    src = np.full(n, "missing", dtype=object)
    eff_cpn = df["coupon_bps"].to_numpy(dtype=float).copy()
    cpn_inferred = np.zeros(n, dtype=bool)
    clean_puf_pct = np.full(n, np.nan, dtype=float)
    eff_recovery = np.full(n, np.nan, dtype=float)

    # Observed unanimous (>=90%) standard coupon convention per (norm_entity_key, is_sub)
    is_sub_arr = df["is_sub"].fillna(False).astype(bool).to_numpy(dtype=bool)
    entity_keys = [_norm_entity_key(str(nm)) for nm in df["issuer"].tolist()]
    cpn_counts: dict[tuple[str, bool], list[int]] = {}
    for i in range(n):
        if not eligible_mask[i]:
            continue
        cv = eff_cpn[i]
        if cv == 100.0 or cv == 500.0:
            ck = (entity_keys[i], bool(is_sub_arr[i]))
            pair = cpn_counts.setdefault(ck, [0, 0])
            if cv == 100.0:
                pair[0] += 1
            else:
                pair[1] += 1
    unanimous_cpn_map: dict[tuple[str, bool], float] = {}
    for ck, (c100, c500) in cpn_counts.items():
        tot = c100 + c500
        if tot > 0:
            if c100 / tot >= 0.90:
                unanimous_cpn_map[ck] = 100.0
            elif c500 / tot >= 0.90:
                unanimous_cpn_map[ck] = 500.0
    if ice_priors:
        ice_cpn_map = _load_ice_eod_coupon_conventions(ice_archive_parquet=ice_archive_parquet)
        for ck, cv in ice_cpn_map.items():
            unanimous_cpn_map.setdefault(ck, cv)

    # Allow audit-only direct quotes on bilateral rows (excluding UWIN), strictly isolated from anchors/UFRO pricing
    direct_scope = eligible_mask | (is_bilateral_base & (~has_uwin))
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
        # Notation-3 percentage typo fix: integer/small percentage (1.0..25.0) matching >=2 decimal spreads within ±14d and 15%
        dec_refs_by_iss: dict[str, list[tuple[float, float]]] = defaultdict(list)
        if np.any(is_dec_unit & np.isfinite(resolved_spr) & (resolved_spr >= 150.0)):
            ts_spr_all = (
                (df["exec_ts"].iloc[spr_idx] - pd.Timestamp("1970-01-01", tz="UTC"))
                .dt.total_seconds()
                .fillna(0.0)
                .to_numpy(dtype=float)
            )
            for _lk in range(len(spr_idx)):
                if is_dec_unit[_lk] and np.isfinite(resolved_spr[_lk]) and resolved_spr[_lk] >= 150.0:
                    dec_refs_by_iss[str(df["issuer"].iloc[int(spr_idx[_lk])])].append(
                        (float(ts_spr_all[_lk]), float(resolved_spr[_lk]))
                    )
            for _lk in range(len(spr_idx)):
                if (
                    is_pct_unit[_lk]
                    and np.isfinite(sr[_lk])
                    and 1.0 <= sr[_lk] <= 25.0
                    and (not is_bps_unit[_lk])
                    and (not is_dec_unit[_lk])
                ):
                    iss_nm = str(df["issuer"].iloc[int(spr_idx[_lk])])
                    refs = dec_refs_by_iss.get(iss_nm)
                    if not refs:
                        continue
                    t0 = float(ts_spr_all[_lk])
                    cand_bps = float(sr[_lk]) * 100.0
                    near = [sv for tv, sv in refs if abs(tv - t0) <= 14.0 * 86_400.0]
                    if len(near) >= 2:
                        med = float(np.median(near))
                        if med >= 150.0 and abs(cand_bps - med) / med <= 0.15:
                            resolved_spr[_lk] = cand_bps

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
        min_err = np.minimum(err100, err500)
        exact_pts_upf = (
            np.isnan(cpn_s)
            & (upf_ratio > 0.001)
            & (resolved_spr <= 100.0)
            & (min_err <= 0.0020)
        )
        # Pitfall-guarded ISDA self-consistency rescue for blank-coupon direct_spread + UFRO
        # Excludes DEBT_STACK_OVERRIDES (e.g. HERTZ) and requires corroborated non-distressed issuer
        cpn_pop_med_by_iss: dict[str, float] = {}
        iss_has_cpn: set[tuple[str, float]] = set()
        for _iss, _grp in df.loc[eligible_mask & df["coupon_bps"].isin([100.0, 500.0])].groupby("issuer", sort=False):
            for _cv in _grp["coupon_bps"].dropna().unique():
                iss_has_cpn.add((str(_iss), float(_cv)))
        for _iss, _grp in df.loc[df["coupon_bps"].notna() & df["spread_raw"].notna()].groupby("issuer", sort=False):
            _vals = pd.to_numeric(_grp["spread_raw"], errors="coerce").dropna().to_numpy(dtype=float)
            _units = _grp["spread_unit"].fillna("").astype(str).to_numpy(dtype=object)
            _conv = [
                (v * 10_000.0 if (not BPS_UNIT_RE.search(str(u)) and v < 1.0) else v)
                for v, u in zip(_vals, _units)
                if np.isfinite(v) and v > 0
            ]
            if _conv:
                cpn_pop_med_by_iss[str(_iss)] = float(np.median(_conv))
        isda_self_consistent = np.zeros(len(spr_idx), dtype=bool)
        _rec_q_cache: dict[tuple[str, bool], float] = {}
        for _lk in np.flatnonzero(high_upf_guard & (~exact_pts_upf) & has_ufro_pmt):
            if not (np.isfinite(resolved_spr[_lk]) and resolved_spr[_lk] > 0):
                continue
            row_i = int(spr_idx[_lk])
            if not eligible_mask[row_i]:
                continue
            iss_nm = str(df["issuer"].iloc[row_i])
            ek_i = entity_keys[row_i]
            if ek_i in DEBT_STACK_OVERRIDES:
                continue
            ten_i = float(ten_s[_lk]) if np.isfinite(ten_s[_lk]) else np.nan
            if not (np.isfinite(ten_i) and ten_i >= 0.05):
                continue
            u_obs = abs(float(upf_ratio[_lk]))
            if abs(float(resolved_spr[_lk]) / 100.0 - u_obs) <= 0.02:
                continue
            cpn_med = cpn_pop_med_by_iss.get(iss_nm)
            if cpn_med is not None and cpn_med > max(float(resolved_spr[_lk]) * 2.0, 100.0):
                continue
            sb_i = bool(is_sub_arr[row_i])
            rk = (iss_nm, sb_i)
            r_q = _rec_q_cache.get(rk)
            if r_q is None:
                r_q = get_quoting_recovery(iss_nm, is_sub=sb_i, default_recovery=float(recovery))
                _rec_q_cache[rk] = r_q
            r_spr = float(resolved_spr[_lk]) / 10_000.0
            k_q = risk_free_rate + r_spr / max(1.0 - r_q, 0.05)
            rpv_q = (1.0 - np.exp(-k_q * ten_i)) / k_q
            theo100 = abs((r_spr - 0.01) * rpv_q - float(acc100[_lk]))
            theo500 = abs((r_spr - 0.05) * rpv_q - float(acc500[_lk]))
            e100 = abs(u_obs - theo100)
            e500 = abs(u_obs - theo500)
            best_cpn, best_e = (100.0, e100) if e100 <= e500 else (500.0, e500)
            if best_e > 0.0020:
                continue
            # Require issuer corroboration: core, matching coupon-populated row, or ICE prior < 350 bps
            corrob_ok = (
                bool(df["is_core"].iloc[row_i])
                or (iss_nm, best_cpn) in iss_has_cpn
                or (iss_nm, 100.0) in iss_has_cpn
                or (iss_nm, 500.0) in iss_has_cpn
            )
            if not corrob_ok and ice_priors:
                ip_entry = ice_priors.get((ek_i, sb_i))
                if ip_entry is not None:
                    ip_s = (
                        float(np.median(ip_entry[1]))
                        if isinstance(ip_entry[1], np.ndarray) and len(ip_entry[1]) > 0
                        else (float(ip_entry[0]) if not isinstance(ip_entry[1], np.ndarray) else np.nan)
                    )
                    if np.isfinite(ip_s) and ip_s < 350.0:
                        corrob_ok = True
            if not corrob_ok:
                continue
            eff_cpn[row_i] = best_cpn
            cpn_inferred[row_i] = True
            isda_self_consistent[_lk] = True
        # Path A: Backfill effective_coupon_bps (preserving native coupon_bps as NaN) for exact ISDA matches
        for local_k in np.where(exact_pts_upf)[0]:
            row_i = int(spr_idx[local_k])
            if not eligible_mask[row_i]:
                continue
            if abs(float(err100[local_k]) - float(err500[local_k])) >= 0.0008:
                eff_cpn[row_i] = 100.0 if float(err100[local_k]) <= float(err500[local_k]) else 500.0
            else:
                ck = (entity_keys[row_i], bool(is_sub_arr[row_i]))
                if ck in unanimous_cpn_map:
                    eff_cpn[row_i] = unanimous_cpn_map[ck]
                elif bool(is_sub_arr[row_i]) or float(pts[local_k]) >= 0.25 or (
                    bool(df["is_core"].iloc[row_i]) and bool(df["wide_default"].iloc[row_i])
                ):
                    eff_cpn[row_i] = 500.0
                else:
                    eff_cpn[row_i] = 100.0
            cpn_inferred[row_i] = True

        looks_like_pts_upfront = (high_upf_guard & (~isda_self_consistent)) | exact_pts_upf
        valid_spr = spr_idx[~looks_like_pts_upfront]
        par_bps[valid_spr] = resolved_spr[~looks_like_pts_upfront]
        src[valid_spr] = "direct_spread"

    # Path B: Blank-coupon + blank-spread + blank-price IMM-expiry UFROs (unanimous convention only, no 250bp guess)
    m_path_b = (
        eligible_mask
        & is_imm_exp
        & np.isnan(eff_cpn)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
        & (df["other_pmt"].notna() & (df["other_pmt"].fillna(0.0) != 0.0)).to_numpy(dtype=bool)
    )
    if m_path_b.any():
        not_arr_b = df["notional"].fillna(0.0).to_numpy(dtype=float)
        pmt_arr_b = df["other_pmt"].fillna(0.0).to_numpy(dtype=float)
        for row_i in np.where(m_path_b)[0]:
            ck = (entity_keys[row_i], bool(is_sub_arr[row_i]))
            if ck in unanimous_cpn_map:
                eff_cpn[row_i] = unanimous_cpn_map[ck]
                cpn_inferred[row_i] = True
            elif bool(df["is_core"].iloc[row_i]):
                eff_cpn[row_i] = 500.0 if bool(df["wide_default"].iloc[row_i]) else 100.0
                cpn_inferred[row_i] = True
            elif bool(is_sub_arr[row_i]) and not_arr_b[row_i] > 0 and abs(pmt_arr_b[row_i]) / not_arr_b[row_i] >= 0.05:
                eff_cpn[row_i] = 500.0
                cpn_inferred[row_i] = True

    df["effective_coupon_bps"] = eff_cpn
    df["coupon_inferred"] = cpn_inferred

    # Calibrate single issuer+seniority-consistent quoting recovery before clean_price & UFRO solving
    # ISDA convention: 0.40 corp/DM sov, 0.25 EM & LatAm sov, 0.20 sub (plus empirical distressed calibration)
    issuer_list_cal = df["issuer"].astype(str).tolist()
    base_rec_cache: dict[tuple[str, bool], float] = {}
    base_rec_arr = np.empty(n, dtype=float)
    entity_base_r: dict[tuple[str, bool], float] = {}
    for i in range(n):
        sb_i = bool(is_sub_arr[i])
        nm_i = issuer_list_cal[i]
        rk = (nm_i, sb_i)
        rv = base_rec_cache.get(rk)
        if rv is None:
            rv = get_quoting_recovery(nm_i, is_sub=sb_i, default_recovery=float(recovery))
            base_rec_cache[rk] = rv
        base_rec_arr[i] = rv
        ck = (entity_keys[i], sb_i)
        if ck not in entity_base_r:
            entity_base_r[ck] = rv
        else:
            entity_base_r[ck] = min(entity_base_r[ck], rv)
    row_recovery = base_rec_arr.copy()
    not_vals_cal = df["notional"].fillna(0.0).to_numpy(dtype=float)
    pmt_vals_cal = df["other_pmt"].to_numpy(dtype=float)
    cap_vals_cal = df["is_capped"].fillna(False).astype(bool).to_numpy(dtype=bool)
    eff_series_cal = df["eff_dt"] if "eff_dt" in df.columns else None
    acc_cal = compute_isda_accrued_pct(df["trade_date"], eff_cpn, effective_dates=eff_series_cal)
    ten_vals_cal = df["tenor_yrs"].to_numpy(dtype=float)
    td_vals_cal = df["trade_date"].tolist()

    # Build FX map for single-currency cross-FX conversion before distressed upfront calibration
    fx_cal_map: dict[str, float] = dict(DEFAULT_FX_TO_USD)
    if fx_rates_to_usd:
        for k, v in fx_rates_to_usd.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv) and fv > 0:
                fx_cal_map[str(k).upper()] = fv
    attr_fx_cal = df.attrs.get("fx_rates_to_usd")
    if isinstance(attr_fx_cal, dict):
        for k, v in attr_fx_cal.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv) and fv > 0:
                fx_cal_map[str(k).upper()] = fv
    fx_cal_map["USD"] = 1.0
    nc_cal_arr = df["notional_ccy"].fillna("").astype(str).str.strip().str.upper().to_numpy(dtype=object)
    oc_cal_arr = df["other_pmt_ccy"].fillna("").astype(str).str.strip().str.upper().to_numpy(dtype=object)

    # Direct-spread reference medians per (entity_key, is_sub) to protect IG/XO credits from single UFRO outliers
    direct_ref_by_entity: dict[tuple[str, bool], list[float]] = defaultdict(list)
    for i in range(n):
        if eligible_mask[i] and src[i] in ("direct_bps", "direct_spread") and np.isfinite(par_bps[i]) and par_bps[i] > 0:
            direct_ref_by_entity[(entity_keys[i], bool(is_sub_arr[i]))].append(float(par_bps[i]))

    cand_u_by_entity: dict[tuple[str, bool], list[float]] = defaultdict(list)
    dual_pairs_by_entity: dict[tuple[str, bool], dict[tuple, list[tuple[float, float, float]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for i in range(n):
        if not eligible_mask[i]:
            continue
        ck = (entity_keys[i], bool(is_sub_arr[i]))
        u_cand = np.nan
        px_v = price_vals[i]
        is_mon_u = bool(pd.notna(price_unit.iloc[i]) and MONETARY_UNIT_RE.search(str(price_unit.iloc[i])))
        is_pct_b = (str(price_unit.iloc[i]).strip() == "") or bool(PCT_UNIT_RE.search(str(price_unit.iloc[i])))
        if is_pct_b and not is_mon_u and np.isfinite(px_v) and 25.0 <= px_v <= 125.0:
            u_cand = (100.0 - float(px_v)) / 100.0
        elif (
            not cap_vals_cal[i]
            and np.isfinite(pmt_vals_cal[i])
            and pmt_vals_cal[i] > 0.0
            and not_vals_cal[i] > 0.0
            and np.isfinite(eff_cpn[i])
        ):
            # Exclude long-dated high-coupon unsigned UFROs (IG 15Y-20Y 500bp legitimately has >55% negative upfront)
            if eff_cpn[i] >= 300.0 and np.isfinite(ten_vals_cal[i]) and ten_vals_cal[i] > 7.5:
                continue
            nc_s = str(nc_cal_arr[i] or "")
            oc_s = str(oc_cal_arr[i] or "")
            if ";" in nc_s or ";" in oc_s:
                continue
            pmt_conv = float(pmt_vals_cal[i])
            if nc_s and oc_s and nc_s != oc_s:
                fx_nc = fx_cal_map.get(nc_s)
                fx_oc = fx_cal_map.get(oc_s)
                if fx_nc is None or fx_oc is None or fx_nc <= 0 or fx_oc <= 0:
                    continue
                pmt_conv = pmt_conv * (fx_oc / fx_nc)
            raw_u = abs(pmt_conv) / float(not_vals_cal[i])
            if raw_u < 0.98:
                u_cand = raw_u + float(acc_cal[i])
        if np.isfinite(u_cand) and 0.0 < u_cand < 0.98:
            cand_u_by_entity[ck].append(float(u_cand))
            if (eff_cpn[i] == 100.0 or eff_cpn[i] == 500.0) and np.isfinite(ten_vals_cal[i]) and ten_vals_cal[i] >= 1.0:
                dk = (td_vals_cal[i], str(df["tenor_bucket"].iloc[i]))
                dual_pairs_by_entity[ck][dk].append((float(eff_cpn[i]), float(u_cand), float(ten_vals_cal[i])))

    ice_rec_hints = (
        _load_ice_eod_recovery_hints(
            risk_free_rate=risk_free_rate,
            recovery=recovery,
            ice_archive_parquet=ice_archive_parquet,
        )
        if ice_priors
        else {}
    )
    entity_eff_r: dict[tuple[str, bool], float] = {}
    for ck, u_list in cand_u_by_entity.items():
        base_r = entity_base_r.get(ck, min(0.20, float(recovery)) if ck[1] else float(recovery))
        threshold = 1.0 - base_r - 0.05
        u_max = max(u_list)
        if u_max < threshold:
            continue
        dual_r_vals: list[float] = []
        for _dk, entries in dual_pairs_by_entity[ck].items():
            u100s = [u for c, u, _t in entries if c == 100.0]
            u500s = [u for c, u, _t in entries if c == 500.0]
            if u100s and u500s:
                t_med = float(np.median([_t for _c, _u, _t in entries]))
                dr = _implied_dual_coupon_recovery(float(np.median(u100s)), float(np.median(u500s)), t_med, r=risk_free_rate)
                if dr is not None:
                    dual_r_vals.append(dr)
        ice_hint = ice_rec_hints.get(ck)
        dual_r: float | None = float(np.median(dual_r_vals)) if dual_r_vals else ice_hint
        if dual_r is None and ice_hint is None:
            ref_spreads: list[float] = list(direct_ref_by_entity.get(ck, ()))
            if ice_priors and ck in ice_priors:
                ip_entry = ice_priors[ck]
                if isinstance(ip_entry[1], np.ndarray) and len(ip_entry[1]) > 0:
                    ref_spreads.append(float(np.median(ip_entry[1])))
                elif not isinstance(ip_entry[1], np.ndarray) and np.isfinite(ip_entry[0]):
                    ref_spreads.append(float(ip_entry[0]))
            if ref_spreads and float(np.median(ref_spreads)) < 750.0:
                continue
            if len(u_list) >= 4 and sum(1 for uv in u_list if uv >= threshold) < 2:
                continue
        entity_eff_r[ck] = _compute_distressed_entity_recovery(u_max, base_r, ck[1], dual_r=dual_r)
    for i in range(n):
        ck = (entity_keys[i], bool(is_sub_arr[i]))
        if ck in entity_eff_r:
            row_recovery[i] = entity_eff_r[ck]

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
        px_idx = np.where(m_px)[0]
        upf_px = (100.0 - df.loc[m_px, "price"].values) / 100.0
        solved_px = solve_par_spread_vec(
            upf_px,
            eff_cpn[px_idx],
            df.loc[m_px, "tenor_yrs"].values,
            r=risk_free_rate,
            recovery=row_recovery[px_idx],
        )
        ok_px = np.isfinite(solved_px)
        hit_px = px_idx[ok_px]
        par_bps[hit_px] = solved_px[ok_px]
        src[hit_px] = "clean_price"
        clean_puf_pct[hit_px] = upf_px[ok_px] * 100.0
        eff_recovery[hit_px] = row_recovery[hit_px]

    # Stamp bilateral rows BEFORE _resolve_ufro_spreads so they can never enter any anchor pool
    if is_bilateral.any():
        src[is_bilateral] = "bilateral_action"

    m_already_priced = np.isfinite(par_bps) | (~eligible_mask)
    exact_5m_fp, cap_basis, is_nova_split_post = _resolve_ufro_spreads(
        df=df,
        par_bps=par_bps,
        src=src,
        m_already_priced=m_already_priced,
        risk_free_rate=risk_free_rate,
        recovery=recovery,
        ice_priors=ice_priors,
        fx_rates_to_usd=fx_rates_to_usd,
        row_recovery=row_recovery,
        clean_puf_pct=clean_puf_pct,
        eff_recovery=eff_recovery,
        in_nova_event_block=in_nova_event_block,
        is_corr_of_nova=is_corr_of_nova,
        is_backdated_stub=is_backdated_stub,
    )

    # Post-solve isolated audit pricing for UWIN unwinds at close-out (event_ts)
    _solve_uwin_audit_spreads(
        df=df,
        par_bps=par_bps,
        src=src,
        has_uwin=has_uwin,
        eff_cpn=eff_cpn,
        row_recovery=row_recovery,
        clean_puf_pct=clean_puf_pct,
        eff_recovery=eff_recovery,
        risk_free_rate=risk_free_rate,
        ice_priors=ice_priors,
        fx_rates_to_usd=fx_rates_to_usd,
    )

    # Promote post-solve NOVA/block/backdated outlier stubs & high-ratio (0.55..0.98) unpriced stubs to bilateral:nova_split
    upf_abs_ratio = np.abs(df["other_pmt"].fillna(0.0).to_numpy(dtype=float)) / np.maximum(
        df["notional"].fillna(0.0).to_numpy(dtype=float), 1.0
    )
    is_nova_split_high_ratio = (
        (~is_bilateral)
        & (~has_uwin)
        & ((src == "missing") | (~np.isfinite(par_bps)) | (par_bps <= 0))
        & (upf_abs_ratio >= 0.55)
        & (upf_abs_ratio < 0.98)
        & (is_nova_linked | in_nova_event_block | is_corr_of_nova | is_backdated_stub)
    )
    is_nova_split_all = is_nova_split_pre | is_nova_split_post | is_nova_split_high_ratio
    if is_nova_split_all.any():
        is_bilateral = is_bilateral | is_nova_split_all
        src[is_nova_split_all] = "bilateral_action"
        par_bps[is_nova_split_post] = np.nan

    # Separate benign unpriced lifecycle rows from true solver/data failures (chum_bucket)
    unpriced_non_bilat = (~is_bilateral) & (
        is_portfolio_burst
        | is_chum_event
        | is_non_imm_blank_cpn_priced
        | is_unpriced_nova
        | (eligible_mask & ((src == "missing") | (~np.isfinite(par_bps)) | (par_bps <= 0)))
    )
    ref_ts = df["event_ts"].fillna(df["exec_ts"])
    is_tiny_notional = df["notional"].notna().to_numpy(dtype=bool) & (df["notional"].fillna(np.inf).to_numpy(dtype=float) <= 10.0)
    is_zero_pmt_no_quote = (
        df["other_pmt"].notna().to_numpy(dtype=bool)
        & (df["other_pmt"].fillna(np.nan).to_numpy(dtype=float) == 0.0)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
    )
    is_expired_no_quote = (
        df["exp_dt"].notna().to_numpy(dtype=bool)
        & ref_ts.notna().to_numpy(dtype=bool)
        & (df["exp_dt"] <= ref_ts).fillna(False).to_numpy(dtype=bool)
        & (~has_nonzero_pmt)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
    )
    is_blank_fee_std_cpn = (
        df["other_pmt"].isna().to_numpy(dtype=bool)
        & (df["other_pmt_type"] == "").to_numpy(dtype=bool)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
        & df["coupon_bps"].isin([0.0, 25.0, 100.0, 500.0]).to_numpy(dtype=bool)
    )
    is_clrg_unpriced = is_clrg_linked & (~has_nonzero_pmt) & df["spread_raw"].isna().to_numpy(dtype=bool) & df["price"].isna().to_numpy(dtype=bool)
    is_blank_quote = (
        (~is_chum_event)
        & (~has_nonzero_pmt)
        & (df["other_pmt_type"] == "").to_numpy(dtype=bool)
        & df["spread_raw"].isna().to_numpy(dtype=bool)
        & df["price"].isna().to_numpy(dtype=bool)
    )
    is_lifecycle_unpriced = (
        unpriced_non_bilat
        & (~is_chum_event)
        & (
            is_unpriced_nova
            | is_clrg_unpriced
            | is_tiny_notional
            | is_zero_pmt_no_quote
            | is_expired_no_quote
            | is_blank_fee_std_cpn
            | is_portfolio_burst
            | is_blank_quote
        )
    )
    is_chum_final = unpriced_non_bilat & (~is_lifecycle_unpriced)

    if is_lifecycle_unpriced.any():
        par_bps[is_lifecycle_unpriced] = np.nan
        src[is_lifecycle_unpriced] = "lifecycle_unpriced"
    if is_chum_final.any():
        par_bps[is_chum_final] = np.nan
        src[is_chum_final] = "chum_bucket"

    # Build extensible semicolon-delimited flag sub-flag keys in canonical FLAG_SUBFLAG_ORDER
    action_arr = df["action"].to_numpy(dtype=object)
    event_arr = df["event_type"].to_numpy(dtype=object)
    is_bilat_modi = is_bilateral_base & (action_arr == "MODI")
    is_bilat_term = is_bilateral_base & ((action_arr == "TERM") | (event_arr == "TERM"))
    is_bilat_exer = is_bilateral_base & ((action_arr == "EXER") | (event_arr == "EXER"))
    is_bilat_revi = is_bilateral_base & (action_arr == "REVI")

    # Complete chum:* diagnostic sub-flags so 100% of remaining chum_bucket rows are labeled
    not_usd_arr = df["notional_usd"].fillna(0.0).to_numpy(dtype=float)
    ten_arr_diag = df["tenor_yrs"].to_numpy(dtype=float)
    pmt_type_arr = df["other_pmt_type"].fillna("").astype(str).str.upper().to_numpy(dtype=object)
    is_chum_small_not = is_chum_final & (not_usd_arr > 0.0) & (not_usd_arr < 50_000.0)
    is_chum_non_ufro = is_chum_final & has_nonzero_pmt & (~np.isin(pmt_type_arr, ["", "UFRO", "UPFR"]))
    is_chum_ultra_short = is_chum_final & np.isfinite(ten_arr_diag) & (ten_arr_diag < 0.05)
    is_chum_mon_spr = is_chum_final & is_monetary_spread
    is_chum_blank_cpn = is_chum_final & np.isnan(eff_cpn) & has_nonzero_pmt
    is_chum_infeasible = is_chum_final & (
        ~(
            is_chum_event
            | is_chum_small_not
            | is_chum_non_ufro
            | is_chum_ultra_short
            | is_chum_mon_spr
            | is_chum_blank_cpn
        )
    )

    subflag_masks: list[tuple[str, np.ndarray]] = [
        ("unpriced:nova", is_lifecycle_unpriced & is_unpriced_nova),
        ("unpriced:clrg", is_lifecycle_unpriced & is_clrg_unpriced),
        ("unpriced:tiny_notional", is_lifecycle_unpriced & is_tiny_notional),
        ("unpriced:zero_fee", is_lifecycle_unpriced & is_zero_pmt_no_quote),
        ("unpriced:expired", is_lifecycle_unpriced & is_expired_no_quote),
        ("unpriced:blank_std_cpn", is_lifecycle_unpriced & is_blank_fee_std_cpn),
        ("unpriced:blank_quote", is_lifecycle_unpriced & is_blank_quote & (~is_unpriced_nova) & (~is_clrg_unpriced) & (~is_tiny_notional) & (~is_zero_pmt_no_quote) & (~is_expired_no_quote) & (~is_blank_fee_std_cpn) & (~is_portfolio_burst)),
        ("unpriced:portfolio_burst", is_lifecycle_unpriced & is_portfolio_burst),
        ("bilateral:modi", is_bilat_modi),
        ("bilateral:term", is_bilat_term),
        ("bilateral:exer", is_bilat_exer),
        ("bilateral:revi", is_bilat_revi),
        ("bilateral:uwin", has_uwin),
        ("bilateral:nova_split", is_nova_split_all),
        ("chum:comp", is_chum_final & is_chum_event),
        ("chum:small_notional", is_chum_small_not),
        ("chum:non_ufro_fee", is_chum_non_ufro),
        ("chum:ultra_short", is_chum_ultra_short),
        ("chum:monetary_spread", is_chum_mon_spr),
        ("chum:blank_cpn_ufro", is_chum_blank_cpn),
        ("chum:infeasible", is_chum_infeasible),
    ]
    subflag_lists: list[list[str]] = [[] for _ in range(n)]
    for sf_key, sf_mask in subflag_masks:
        for row_i in np.flatnonzero(sf_mask):
            subflag_lists[row_i].append(sf_key)
    subflag_strs = [";".join(items) if items else "" for items in subflag_lists]

    df["par_spread_bps"] = par_bps
    df["pricing_source"] = src
    df["flag_subflags"] = pd.Series(subflag_strs, index=df.index, dtype="object")
    df["exact_5m_fingerprint"] = exact_5m_fp
    df["capped_notional_basis"] = cap_basis
    df["clean_puf_pct"] = clean_puf_pct
    df["effective_recovery"] = eff_recovery
    df.attrs["excluded_lifecycle_count"] = excluded_lifecycle_count
    df.attrs["excluded_lifecycle_by_action"] = {str(k): int(v) for k, v in excluded_by_action.items()}
    df.attrs["excluded_trs_count"] = excluded_trs_count
    df.attrs["bilateral_action_count"] = int(is_bilateral.sum())
    df.attrs["lifecycle_unpriced_count"] = int(is_lifecycle_unpriced.sum())
    df.attrs["chum_bucket_count"] = int(is_chum_final.sum())
    return df


def parse_all_cds_csvs(
    paths: list[Path],
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    existing_archive: pd.DataFrame | None = None,
    ice_priors: dict[tuple[str, bool], tuple] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
    ice_archive_parquet: Path | None = None,
    extra_raw_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Parse DTCC SEC Cumulative CDS CSV files, optionally merging with an existing Parquet archive."""
    new_parts: list[pd.DataFrame] = []
    if paths:
        loaded = _load_raw_cds_frames(paths)
        if not loaded.empty:
            new_parts.append(loaded)
    if extra_raw_df is not None and not extra_raw_df.empty:
        er_clean = extra_raw_df[[c for c in extra_raw_df.columns if c not in ("slice_date", "slice_seq")]].copy()
        for col in ARCHIVE_RAW_COLS:
            if col not in er_clean.columns:
                er_clean[col] = False if col == "is_sub" else np.nan
        new_parts.append(er_clean)
    new_raw = pd.concat(new_parts, ignore_index=True) if new_parts else pd.DataFrame(columns=ARCHIVE_RAW_COLS)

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
        ice_archive_parquet=ice_archive_parquet,
    )


def overlay_slices_fast(
    existing_archive: pd.DataFrame | None,
    slice_df: pd.DataFrame | None,
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
    ice_priors: dict[tuple[str, bool], tuple] | None = None,
    fx_rates_to_usd: dict[str, float] | None = None,
    ice_archive_parquet: Path | None = None,
) -> pd.DataFrame:
    """Overlay intraday slices onto a solved rolling archive by re-solving only active issuers & recent 35d."""
    if slice_df is None or slice_df.empty:
        return existing_archive if existing_archive is not None else pd.DataFrame()

    solved_cols = {"par_spread_bps", "issuer", "pricing_source"}
    if existing_archive is None or existing_archive.empty or not solved_cols.issubset(existing_archive.columns):
        return parse_all_cds_csvs(
            [],
            risk_free_rate=risk_free_rate,
            recovery=recovery,
            existing_archive=existing_archive,
            ice_priors=ice_priors,
            fx_rates_to_usd=fx_rates_to_usd,
            ice_archive_parquet=ice_archive_parquet,
            extra_raw_df=slice_df,
        )

    raw_slices = slice_df[[c for c in slice_df.columns if c not in ("slice_date", "slice_seq")]].copy()
    for col in ARCHIVE_RAW_COLS:
        if col not in raw_slices.columns:
            raw_slices[col] = False if col == "is_sub" else np.nan
    raw_slices["exec_ts"] = pd.to_datetime(raw_slices["exec_ts"], utc=True, errors="coerce")

    slice_ids = set(raw_slices["dissem_id"].dropna().astype(str).str.strip()) | set(
        raw_slices["orig_id"].dropna().astype(str).str.strip()
    )
    slice_ids.discard("")

    arch_exec = pd.to_datetime(existing_archive["exec_ts"], utc=True, errors="coerce")
    min_slice_ts = raw_slices["exec_ts"].dropna().min()
    if pd.isna(min_slice_ts):
        min_slice_ts = arch_exec.dropna().max()
    cutoff_ts = (min_slice_ts - pd.Timedelta(days=35)) if pd.notna(min_slice_ts) else None

    recent_mask = (arch_exec >= cutoff_ts).fillna(False).to_numpy(dtype=bool) if cutoff_ts is not None else np.zeros(len(existing_archive), dtype=bool)
    id_match_mask = existing_archive["dissem_id"].fillna("").astype(str).str.strip().isin(slice_ids).to_numpy(dtype=bool)

    # Compact 1-row-per-unique-ID seed so Pass-2 cross-CSV ID/UPI rescue sees the full archive
    seed_cols = [c for c in ("asset_name", "upi_underlier", "underlier_id", "ref_entity", "product_name", "upi", "is_sub") if c in existing_archive.columns]
    seed_base = existing_archive[seed_cols].copy()
    if "issuer" in existing_archive.columns:
        seed_base["_prev_issuer"] = existing_archive["issuer"]
    seed_parts: list[pd.DataFrame] = []
    if "underlier_id" in seed_base.columns:
        non_empty_uid = seed_base["underlier_id"].fillna("").astype(str).str.strip() != ""
        seed_parts.append(seed_base.loc[non_empty_uid].drop_duplicates(subset=["underlier_id"], keep="last"))
    if "upi" in seed_base.columns:
        non_empty_upi = seed_base["upi"].fillna("").astype(str).str.strip() != ""
        seed_parts.append(seed_base.loc[non_empty_upi].drop_duplicates(subset=["upi"], keep="last"))
    if (recent_mask | id_match_mask).any():
        seed_parts.append(seed_base.loc[recent_mask | id_match_mask])

    res_in = pd.concat([*seed_parts, raw_slices], ignore_index=True) if seed_parts else raw_slices.copy()
    for col in ("asset_name", "upi_underlier", "underlier_id", "ref_entity", "product_name"):
        if col not in res_in.columns:
            res_in[col] = ""
    if "is_sub" not in res_in.columns:
        res_in["is_sub"] = False
    res_in["is_sub"] = res_in["is_sub"].fillna(False).astype(bool)
    res_tag = np.zeros(len(res_in), dtype=bool)
    res_tag[len(res_in) - len(raw_slices) :] = True
    res_in["_is_slice_row"] = res_tag
    resolved_all = _resolve_issuers_two_pass(res_in)
    resolved_slices = resolved_all.loc[resolved_all["_is_slice_row"].astype(bool)]
    active_entity_keys = {_norm_entity_key(str(nm)) for nm in resolved_slices["issuer"].dropna().tolist()}
    active_entity_keys.discard("")

    arch_eks = existing_archive["issuer"].map(lambda v: _norm_entity_key(str(v)) if pd.notna(v) else "")
    active_arch_mask = arch_eks.isin(active_entity_keys).to_numpy(dtype=bool) | id_match_mask | recent_mask

    untouched_df = existing_archive.loc[~active_arch_mask].copy()
    active_arch_df = existing_archive.loc[active_arch_mask].copy()

    solved_active = parse_all_cds_csvs(
        [],
        risk_free_rate=risk_free_rate,
        recovery=recovery,
        existing_archive=active_arch_df,
        ice_priors=ice_priors,
        fx_rates_to_usd=fx_rates_to_usd,
        ice_archive_parquet=ice_archive_parquet,
        extra_raw_df=raw_slices,
    )
    if untouched_df.empty:
        return solved_active

    combined = pd.concat([untouched_df, solved_active], ignore_index=True)
    if "fx_rates_to_usd" in solved_active.attrs:
        combined.attrs["fx_rates_to_usd"] = solved_active.attrs["fx_rates_to_usd"]
    return combined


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

    if "flag_subflags" in valid.columns:
        sf_strs = [str(v).strip() if pd.notna(v) else "" for v in valid["flag_subflags"].tolist()]
    else:
        sf_strs = [""] * len(valid)
    subflags_dict = sorted(set(sf_strs))
    sf_idx_map = {v: idx for idx, v in enumerate(subflags_dict)}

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

    uwin_ets: dict[str, int] = {}
    if "event_ts" in valid.columns:
        ev_ts_series = pd.to_datetime(valid["event_ts"], utc=True, errors="coerce")
        for row_k, (sf_s, ev_val) in enumerate(zip(sf_strs, ev_ts_series.tolist())):
            if "bilateral:uwin" in sf_s and pd.notna(ev_val):
                uwin_ets[str(row_k)] = int(ev_val.value // 1_000_000_000)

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
            "slice_validation": s_meta.get("validation"),
            "core_issuers": sorted(AI_WATCHLIST.keys()),
            "tenors": TENOR_ORDER,
            "sources": SOURCE_ORDER,
            "source_counts": src_counts,
            "flag_subflag_labels": FLAG_SUBFLAG_LABELS,
            "fx_rates_to_usd": eff_fx_rates,
            "fx_source": fx_m.get("fx_source"),
            "fx_as_of": fx_m.get("fx_as_of"),
            "taxonomy": build_taxonomy_metadata(),
        },
        "issuers": issuers,
        "issuer_taxonomy": build_issuer_taxonomy_payload(issuers),
        "dates": dates,
        "report_dates": report_dates,
        "subflags": subflags_dict,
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
            "puf": [
                round(float(v), 2) if pd.notna(v) and np.isfinite(float(v)) else None
                for v in pd.to_numeric(valid["clean_puf_pct"], errors="coerce").tolist()
            ] if "clean_puf_pct" in valid.columns else [None] * len(valid),
            "er": [
                round(float(v), 2) if pd.notna(v) and np.isfinite(float(v)) else None
                for v in pd.to_numeric(valid["effective_recovery"], errors="coerce").tolist()
            ] if "effective_recovery" in valid.columns else [None] * len(valid),
            "ec": [
                round(float(v), 1) if pd.notna(v) and np.isfinite(float(v)) else None
                for v in pd.to_numeric(valid["effective_coupon_bps"], errors="coerce").tolist()
            ] if "effective_coupon_bps" in valid.columns else [None] * len(valid),
            "src": [src_idx_map[x] for x in valid["pricing_source"].tolist()],
            "sf": [sf_idx_map[x] for x in sf_strs],
            "cap": [1 if bool(x) else 0 for x in valid["is_capped"].tolist()],
        },
        "uwin_ets": uwin_ets,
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
        "flag_subflags",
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
        ("clean_puf_pct", 2),
        ("effective_recovery", 2),
        ("effective_coupon_bps", 1),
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
    if "coupon_inferred" in valid.columns:
        cols_out["coupon_inferred"] = [1 if bool(v) else 0 for v in valid["coupon_inferred"].fillna(False).tolist()]
    else:
        cols_out["coupon_inferred"] = [0] * len(valid)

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
            "flag_subflag_labels": FLAG_SUBFLAG_LABELS,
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
    parser.add_argument(
        "--ice-archive-parquet",
        type=Path,
        default=None,
        help="Optional rolling Parquet archive of ICE Clear Credit EOD settlement snapshots",
    )
    parser.add_argument("--out-parquet", type=Path, default=None, help="Optional Parquet output path")
    parser.add_argument("--include-slices", action="store_true", help="Overlay intraday DTCC slice reports on top of cumulative data")
    parser.add_argument(
        "--slices-only",
        action="store_true",
        help="Fast intraday refresh: reuse existing --archive-parquet without downloading new cumulative reports or mutating the archive",
    )
    parser.add_argument(
        "--slices-parquet",
        type=Path,
        default=None,
        help="Optional persistent Parquet store for today's intraday DTCC slices",
    )
    parser.add_argument(
        "--slice-state-json",
        type=Path,
        default=None,
        help="Optional persistent JSON state/validation file for intraday DTCC slice sync",
    )
    parser.add_argument(
        "--slice-trigger",
        default="auto",
        choices=["auto", "manual", "schedule", "eod"],
        help="Trigger label recorded in slice_state.json (default: auto)",
    )
    parser.add_argument(
        "--slice-time-budget",
        type=float,
        default=120.0,
        help="Soft wall-clock budget in seconds for intraday slice sync (default: 120)",
    )
    parser.add_argument(
        "--include-today-eod",
        action="store_true",
        help="Include offset=0 (today's date) when fetching DTCC cumulative EOD reports",
    )
    parser.add_argument(
        "--eod-retry-seconds",
        type=int,
        default=0,
        help="Optional retry window when today's 7:15 PM ET cumulative report is not yet posted",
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
            csv_files = download_dtcc_reports(
                args.cache_dir,
                days_back=args.days_back,
                include_today=args.include_today_eod,
                today_retry_seconds=args.eod_retry_seconds,
            )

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
            ice_archive_parquet=args.ice_archive_parquet,
        )

        if args.archive_parquet is not None and not base_df.empty:
            arch_valid = base_df[_valid_export_mask(base_df)].copy()
            if arch_valid.empty:
                print("Error: 0 valid prints after merge; refusing to overwrite rolling archive.", file=sys.stderr)
                return 1
            _write_parquet_atomic(arch_valid, args.archive_parquet)
            arch_mb = args.archive_parquet.stat().st_size / (1024.0 * 1024.0)
            print(f"Updated rolling archive: {len(arch_valid):,} rows -> {args.archive_parquet} ({arch_mb:.2f} MB)")

    archive_max_rdate = _archive_max_report_date(base_df)
    if not run_slices_only:
        erased = erase_superseded_slices(
            args.slices_parquet,
            args.slice_state_json,
            args.cache_dir,
            archive_max_rdate,
        )
        if erased > 0:
            print(f"Erased {erased} superseded slice day(s) <= {archive_max_rdate}.")

    today_et = get_eastern_today()
    slice_meta: dict = {"slice_date": None, "slice_count": 0}
    if args.slice_trigger == "eod":
        # On 7:30 PM ET EOD rollover:
        # - If today's cumulative report landed, leave slices erased (pure EOD).
        # - If DTCC was delayed, retain today_slices.parquet overlaid so live prints do not vanish.
        today_covered = archive_max_rdate is not None and today_et.isoformat() <= archive_max_rdate
        if not today_covered and args.slices_parquet is not None and args.slices_parquet.exists():
            slice_df, slice_meta = load_cached_slice_dataset(args.slices_parquet, args.slice_state_json)
            if not slice_df.empty:
                final_df = overlay_slices_fast(
                    existing_archive=base_df,
                    slice_df=slice_df,
                    risk_free_rate=args.risk_free_rate,
                    recovery=args.recovery,
                    fx_rates_to_usd=fx_rates,
                    ice_archive_parquet=args.ice_archive_parquet,
                )
            else:
                final_df = base_df
        else:
            final_df = base_df
            if args.slice_state_json is not None or args.slices_parquet is not None:
                _sdf, slice_meta = load_cached_slice_dataset(args.slices_parquet, args.slice_state_json)
    elif use_slices:
        if args.skip_download and (args.slices_parquet is None or not args.slices_parquet.exists()):
            slice_csvs, slice_meta = _collect_cached_slices(args.cache_dir)
            if slice_csvs:
                final_df = parse_all_cds_csvs(
                    slice_csvs,
                    risk_free_rate=args.risk_free_rate,
                    recovery=args.recovery,
                    existing_archive=base_df,
                    fx_rates_to_usd=fx_rates,
                    ice_archive_parquet=args.ice_archive_parquet,
                )
            else:
                final_df = base_df
        elif args.skip_download:
            erase_superseded_slices(
                args.slices_parquet,
                args.slice_state_json,
                args.cache_dir,
                archive_max_rdate,
            )
            slice_df, slice_meta = load_cached_slice_dataset(args.slices_parquet, args.slice_state_json)
            final_df = overlay_slices_fast(
                existing_archive=base_df,
                slice_df=slice_df,
                risk_free_rate=args.risk_free_rate,
                recovery=args.recovery,
                fx_rates_to_usd=fx_rates,
                ice_archive_parquet=args.ice_archive_parquet,
            )
        else:
            slice_df, slice_meta = sync_intraday_slices(
                cache_dir=args.cache_dir,
                slices_parquet=args.slices_parquet,
                slice_state_json=args.slice_state_json,
                archive_max_report_date=archive_max_rdate,
                time_budget_sec=args.slice_time_budget,
                trigger=args.slice_trigger,
            )
            final_df = overlay_slices_fast(
                existing_archive=base_df,
                slice_df=slice_df,
                risk_free_rate=args.risk_free_rate,
                recovery=args.recovery,
                fx_rates_to_usd=fx_rates,
                ice_archive_parquet=args.ice_archive_parquet,
            )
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
