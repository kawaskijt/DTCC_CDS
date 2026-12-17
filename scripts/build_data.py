"""Download, parse, and export DTCC SEC Cumulative CDS Reports for the static dashboard."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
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
    r"\b(CDX|ITRAXX|CMBX|MCDX|ABX|LCDX|SOVX|MBX|TRX|PRIMEX|BASKET|INDEX|TRANCHE|BESPOKE)\b",
    re.I,
)

TENOR_ORDER = ["1Y", "3Y", "5Y", "7Y", "10Y"]
SOURCE_ORDER = ["direct_bps", "direct_spread", "clean_price", "ufro_signed", "ufro_inferred"]

UNDERLIER_COLS = [
    "UPI Underlier Name",
    "Underlying Asset Name",
    "Underlier ID-Leg 1",
    "UPI FISN",
    "UPI Reference Entity",
    "Product name",
]

BPS_UNIT_RE = re.compile(r"^(?:4|BASIS|BASP|BPS)$|BASIS|BASP|BPS", re.I)
PCT_UNIT_RE = re.compile(r"^(?:2|PRCT|PERCENT|PCT|PRICE|CLEAN)$|PRCT|PERCENT|PCT|PRICE|CLEAN", re.I)
DEC_UNIT_RE = re.compile(r"^(?:3|DECM|DECIMAL)$", re.I)
MONETARY_UNIT_RE = re.compile(r"^(?:1|MONE|MONETARY)$|MONE|MONETARY|USD|EUR|GBP|JPY|CHF|CURR", re.I)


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


def solve_par_spread_vec(
    upfront_pct,
    coupon_bps,
    tenor_yrs,
    r: float = 0.042,
    recovery: float = 0.40,
) -> np.ndarray:
    """Safeguarded damped Newton-Raphson solver: (Upfront %, Coupon bps, Tenor) -> Par Spread (bps).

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
        # Damp large Newton steps to prevent overshooting into negative spreads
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


def clean_issuer_name(primary: str | float | None, blob: str | float | None) -> tuple[str | None, bool, bool]:
    """Resolve canonical issuer name, wide_default flag, and core AI watchlist membership."""
    blob_str = "" if blob is None or (isinstance(blob, float) and np.isnan(blob)) else str(blob)
    if INDEX_EXCLUDE_RE.search(blob_str):
        return None, True, False

    for label, (pattern, wide_flag) in AI_WATCHLIST.items():
        if re.search(pattern, blob_str, flags=re.IGNORECASE):
            return label, wide_flag, True

    name = re.sub(r"\s+", " ", "" if primary is None or (isinstance(primary, float) and np.isnan(primary)) else str(primary))
    name = name.strip(" -|,;.")
    if not name or name.upper() in {"NAN", "NONE", "N/A", "NA", "OTHER"}:
        return None, True, False
    return name, True, False


def _coalesce_nonempty(raw: pd.DataFrame, cols_map: dict[str, str], names: list[str]) -> pd.Series:
    """Return first non-empty string across candidate column names per row."""
    result = pd.Series(np.nan, index=raw.index, dtype="object")
    for name in names:
        col = cols_map.get(name.lower())
        if col is None:
            continue
        vals = raw[col].astype("object").where(raw[col].notna(), np.nan)
        cleaned = vals.map(lambda v: v.strip() if isinstance(v, str) else v)
        cleaned = cleaned.replace({"": np.nan, "nan": np.nan, "NaN": np.nan, "None": np.nan})
        result = result.fillna(cleaned)
    return result


def _get_col(raw: pd.DataFrame, cols_map: dict[str, str], *names: str) -> pd.Series:
    """Return the first matching column from raw, or an all-NaN Series."""
    for name in names:
        col = cols_map.get(name.lower())
        if col is not None:
            return raw[col]
    return pd.Series(np.nan, index=raw.index, dtype="object")


def _unify_issuer_case(df: pd.DataFrame) -> pd.DataFrame:
    """Merge case-only duplicates for non-watchlist issuers using the most frequent observed form."""
    if df.empty:
        return df
    non_core = df.loc[~df["is_core"], "issuer"]
    if non_core.empty:
        return df

    counts = non_core.value_counts()
    canonical_by_upper: dict[str, str] = {}
    for name, _cnt in counts.items():
        key = name.upper()
        if key not in canonical_by_upper:
            canonical_by_upper[key] = name

    mask = ~df["is_core"]
    df.loc[mask, "issuer"] = df.loc[mask, "issuer"].map(lambda s: canonical_by_upper.get(s.upper(), s))
    return df


def parse_all_cds_csvs(
    paths: list[Path],
    risk_free_rate: float = 0.042,
    recovery: float = 0.40,
) -> pd.DataFrame:
    """Parse DTCC SEC Cumulative CDS CSV files into a clean, deduplicated DataFrame."""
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
        primary = _coalesce_nonempty(raw, cols_map, UNDERLIER_COLS)

        blob_parts = []
        for col_name in UNDERLIER_COLS:
            col = cols_map.get(col_name.lower())
            if col is not None:
                blob_parts.append(raw[col].fillna("").astype(str))
        if blob_parts:
            blob = blob_parts[0]
            for part in blob_parts[1:]:
                blob = blob + " | " + part
        else:
            blob = pd.Series("", index=raw.index)

        pairs = pd.DataFrame({"p": primary, "b": blob})
        uniq = pairs.drop_duplicates()
        mapped = [clean_issuer_name(r.p, r.b) for r in uniq.itertuples(index=False)]
        uniq = uniq.assign(
            issuer=[m[0] for m in mapped],
            wide_default=[m[1] for m in mapped],
            is_core=[m[2] for m in mapped],
        )
        resolved = pairs.merge(uniq, on=["p", "b"], how="left")
        mask = resolved["issuer"].notna().values
        if not mask.any():
            continue

        sub = pd.DataFrame(
            {
                "issuer": resolved.loc[mask, "issuer"].values,
                "wide_default": resolved.loc[mask, "wide_default"].values,
                "is_core": resolved.loc[mask, "is_core"].values,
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
                "notional_raw": _get_col(raw, cols_map, "Notional amount-Leg 1")[mask].values,
                "coupon_bps": normalize_coupon_bps(_get_col(raw, cols_map, "Fixed rate-Leg 1")[mask]).values,
                "price": _to_numeric_clean(_get_col(raw, cols_map, "Price")[mask]).values,
                "price_unit": (
                    _get_col(raw, cols_map, "Price unit of measure", "Price notation")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .values
                ),
                "spread_raw": _to_numeric_clean(
                    _get_col(raw, cols_map, "Spread-Leg 1")[mask]
                ).values,
                "spread_unit": (
                    _get_col(raw, cols_map, "Spread notation-Leg 1", "Spread unit of measure-Leg 1", "Spread unit of measure")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .values
                ),
                "other_pmt": _to_numeric_clean(
                    _get_col(raw, cols_map, "Other payment amount")[mask]
                ).values,
                "other_pmt_type": (
                    _get_col(raw, cols_map, "Other payment type")[mask]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .str.upper()
                    .values
                ),
                "upi": _get_col(raw, cols_map, "Unique Product Identifier")[mask].values,
            }
        )
        frames.append(sub)

    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True)
    df["exec_ts"] = pd.to_datetime(df["exec_ts"], utc=True, errors="coerce")
    df["event_ts"] = pd.to_datetime(df["event_ts"], utc=True, errors="coerce")
    df["exp_dt"] = pd.to_datetime(df["exp_dt"], utc=True, errors="coerce")

    # Clean dissemination IDs
    for id_col in ("dissem_id", "orig_id"):
        df[id_col] = df[id_col].map(lambda v: v.strip() if isinstance(v, str) else v)
        df[id_col] = df[id_col].replace({"": np.nan, "nan": np.nan, "NaN": np.nan, "None": np.nan})

    # Sort chronologically by event_ts (fallback exec_ts) and deduplicate dissem_id
    df["_sort_ts"] = df["event_ts"].fillna(df["exec_ts"])
    df = df.sort_values("_sort_ts", ascending=True, na_position="first")

    has_id = df["dissem_id"].notna()
    df_with_id = df[has_id].drop_duplicates(subset=["dissem_id"], keep="last")
    df_no_id = df[~has_id]
    df = pd.concat([df_with_id, df_no_id], ignore_index=True).drop(columns=["_sort_ts"])

    # Lifecycle filtering: EROR/CANC/CANCEL/MODI/CORR supersede their orig_id.
    # TERM & COMP are excluded as pricing prints without wiping prior NEWT prints.
    supersede_actions = {"EROR", "CANC", "CANCEL", "MODI", "CORR"}
    drop_actions = {"EROR", "CANC", "CANCEL", "TERM"}
    superseded_ids = set(df.loc[df["action"].isin(supersede_actions), "orig_id"].dropna())

    keep_mask = (
        ~df["dissem_id"].isin(superseded_ids)
        & ~df["action"].isin(drop_actions)
        & (df["event_type"] != "COMP")
    )
    df = df[keep_mask].copy()
    if df.empty:
        return df

    df = _unify_issuer_case(df)

    df["is_capped"] = df["notional_raw"].astype(str).str.contains(r"\+", na=False)
    df["notional"] = pd.to_numeric(
        df["notional_raw"].astype(str).str.replace(r"[,+]", "", regex=True), errors="coerce"
    )
    tenor_yrs = (df["exp_dt"] - df["exec_ts"]).dt.days / 365.25
    df["tenor_yrs"] = tenor_yrs.where((tenor_yrs > 0) & (tenor_yrs <= 30), np.nan)
    bucket = pd.cut(
        df["tenor_yrs"],
        [0, 2, 4.25, 5.75, 8.5, 15],
        labels=TENOR_ORDER,
    )
    df["tenor_bucket"] = bucket.astype("object").fillna("Other")
    df["trade_date"] = df["exec_ts"].dt.date

    # Vectorized spread resolution
    n = len(df)
    par_bps = np.full(n, np.nan, dtype=float)
    src = np.full(n, "missing", dtype=object)

    price_vals = df["price"].values
    price_unit = df["price_unit"]
    m_bps = (
        price_unit.str.contains(BPS_UNIT_RE, na=False).values
        & np.isfinite(price_vals)
        & (price_vals > 0)
    )
    par_bps[m_bps] = price_vals[m_bps]
    src[m_bps] = "direct_bps"

    spread_vals = df["spread_raw"].values
    spread_unit = df["spread_unit"]
    is_monetary_spread = spread_unit.str.contains(MONETARY_UNIT_RE, na=False).values
    m_spr = (~m_bps) & (~is_monetary_spread) & np.isfinite(spread_vals) & (spread_vals > 0)
    if m_spr.any():
        sr = spread_vals[m_spr]
        su = spread_unit.iloc[m_spr]
        is_bps_unit = su.str.contains(BPS_UNIT_RE, na=False).values
        is_dec_unit = su.str.contains(DEC_UNIT_RE, na=False).values
        is_pct_unit = su.str.contains(PCT_UNIT_RE, na=False).values
        resolved_spr = np.where(
            is_bps_unit,
            sr,
            np.where(
                is_dec_unit,
                sr * 10_000.0,
                np.where(is_pct_unit, sr * 100.0, np.where(sr < 1.0, sr * 10_000.0, sr)),
            ),
        )
        par_bps[m_spr] = resolved_spr
        src[m_spr] = "direct_spread"

    is_monetary_unit = price_unit.str.contains(MONETARY_UNIT_RE, na=False).values
    is_pct_or_blank = (price_unit == "").values | price_unit.str.contains(PCT_UNIT_RE, na=False).values
    m_px = (
        (~m_bps)
        & (~m_spr)
        & (~is_monetary_unit)
        & is_pct_or_blank
        & df["price"].between(25, 125).values
    )
    if m_px.any():
        upf_px = (100.0 - df.loc[m_px, "price"].values) / 100.0
        par_bps[m_px] = solve_par_spread_vec(
            upf_px,
            df.loc[m_px, "coupon_bps"].values,
            df.loc[m_px, "tenor_yrs"].values,
            r=risk_free_rate,
            recovery=recovery,
        )
        src[m_px] = "clean_price"

    m_ufro = (
        (~m_bps)
        & (~m_spr)
        & (~m_px)
        & df["other_pmt"].notna().values
        & (df["notional"].fillna(0).values > 0)
        & df["other_pmt_type"].isin(["", "UFRO", "UPFR"]).values
    )
    if m_ufro.any():
        raw_upf = df.loc[m_ufro, "other_pmt"].values / df.loc[m_ufro, "notional"].values
        wide_flag = df.loc[m_ufro, "wide_default"].values.astype(bool)
        adj_upf = np.where((raw_upf > 0) & (~wide_flag), -raw_upf, raw_upf)
        par_bps[m_ufro] = solve_par_spread_vec(
            adj_upf,
            df.loc[m_ufro, "coupon_bps"].values,
            df.loc[m_ufro, "tenor_yrs"].values,
            r=risk_free_rate,
            recovery=recovery,
        )
        src[m_ufro] = np.where(raw_upf < 0, "ufro_signed", "ufro_inferred")

    df["par_spread_bps"] = par_bps
    df["pricing_source"] = src
    return df


def export_dashboard_json(
    df: pd.DataFrame,
    out_json: Path,
    days_back: int,
    files_processed: int,
) -> dict:
    """Export parsed CDS prints as compact columnar JSON for the static web dashboard."""
    valid = df.dropna(subset=["issuer", "trade_date", "exec_ts", "par_spread_bps"]).copy()
    valid = valid[np.isfinite(valid["par_spread_bps"]) & (valid["par_spread_bps"] > 0)]
    valid = valid[valid["pricing_source"].isin(SOURCE_ORDER)]

    if valid.empty:
        if out_json.exists():
            raise RuntimeError(
                f"Parsed 0 valid prints; refusing to overwrite existing {out_json}."
            )
        raise RuntimeError("Parsed 0 valid prints; cannot generate empty dashboard JSON.")

    valid = valid.sort_values(["exec_ts", "issuer"]).reset_index(drop=True)

    issuers = sorted(valid["issuer"].unique().tolist())
    issuer_idx_map = {name: idx for idx, name in enumerate(issuers)}

    date_strs = valid["trade_date"].map(lambda d: d.isoformat())
    dates = sorted(date_strs.unique().tolist())
    date_idx_map = {d: idx for idx, d in enumerate(dates)}

    tenor_idx_map = {t: idx for idx, t in enumerate(TENOR_ORDER)}
    src_idx_map = {s: idx for idx, s in enumerate(SOURCE_ORDER)}

    ts_epoch = (valid["exec_ts"].astype("int64") // 1_000_000_000).tolist()
    notional_m = [
        round(float(v) / 1_000_000.0, 3) if pd.notna(v) and float(v) > 0 else None
        for v in valid["notional"].tolist()
    ]
    coupons = [
        round(float(v), 1) if pd.notna(v) and np.isfinite(v) else None
        for v in valid["coupon_bps"].tolist()
    ]

    src_counts = {s: int((valid["pricing_source"] == s).sum()) for s in SOURCE_ORDER}

    payload = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "days_back": int(days_back),
            "min_date": dates[0],
            "max_date": dates[-1],
            "total_prints": int(len(valid)),
            "total_issuers": int(len(issuers)),
            "files_processed": int(files_processed),
            "core_issuers": sorted(AI_WATCHLIST.keys()),
            "tenors": TENOR_ORDER,
            "sources": SOURCE_ORDER,
            "source_counts": src_counts,
        },
        "issuers": issuers,
        "dates": dates,
        "cols": {
            "i": [issuer_idx_map[x] for x in valid["issuer"].tolist()],
            "d": [date_idx_map[x] for x in date_strs.tolist()],
            "ts": ts_epoch,
            "t": [tenor_idx_map.get(x, -1) for x in valid["tenor_bucket"].tolist()],
            "s": [round(float(x), 2) for x in valid["par_spread_bps"].tolist()],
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
    parser.add_argument("--out-parquet", type=Path, default=None, help="Optional Parquet output path")
    parser.add_argument("--skip-download", action="store_true", help="Only parse already-cached CSV files")
    parser.add_argument("--risk-free-rate", type=float, default=0.042, help="Flat risk-free rate (default: 0.042)")
    parser.add_argument("--recovery", type=float, default=0.40, help="Assumed recovery rate (default: 0.40)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.skip_download:
        csv_dir = args.cache_dir / "csvs"
        csv_files = _filter_csvs_by_window(list(csv_dir.glob("*.csv")), args.days_back, get_eastern_today())
    else:
        csv_files = download_dtcc_reports(args.cache_dir, days_back=args.days_back)

    if not csv_files:
        print("Error: no CSV files available to parse.", file=sys.stderr)
        return 1

    df = parse_all_cds_csvs(
        csv_files,
        risk_free_rate=args.risk_free_rate,
        recovery=args.recovery,
    )
    if df.empty:
        print("Error: parsed DataFrame is empty.", file=sys.stderr)
        return 1

    if args.out_parquet is not None:
        args.out_parquet.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(args.out_parquet, index=False)

    payload = export_dashboard_json(
        df,
        out_json=args.out_json,
        days_back=args.days_back,
        files_processed=len(csv_files),
    )
    meta = payload["meta"]
    size_kb = args.out_json.stat().st_size / 1024.0
    print(
        f"Exported {meta['total_prints']:,} prints across {meta['total_issuers']:,} issuers "
        f"({meta['min_date']}..{meta['max_date']}) -> {args.out_json} ({size_kb:,.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
