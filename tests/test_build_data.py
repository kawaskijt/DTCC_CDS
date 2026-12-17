"""Unit tests for scripts/build_data.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from build_data import (
    clean_issuer_name,
    export_dashboard_json,
    normalize_coupon_bps,
    parse_all_cds_csvs,
    solve_par_spread_vec,
)


def _theoretical_upfront(spread_bps: float, coupon_bps: float, tenor: float, r: float = 0.042, recovery: float = 0.40) -> float:
    s = spread_bps / 10_000.0
    c = coupon_bps / 10_000.0
    k = r + s / (1.0 - recovery)
    rpv01 = (1.0 - np.exp(-k * tenor)) / k
    return (s - c) * rpv01


def test_solve_par_spread_vec_cases():
    upf_pos = _theoretical_upfront(325.0, 100.0, 5.0)
    upf_neg = _theoretical_upfront(42.0, 100.0, 5.0)
    upf_zero = 0.0

    res = solve_par_spread_vec(
        [upf_pos, upf_neg, upf_zero, -0.50, 0.05],
        [100.0, 100.0, 100.0, 100.0, 100.0],
        [5.0, 5.0, 5.0, 5.0, 0.10],
    )

    assert np.isclose(res[0], 325.0, atol=0.05)
    assert np.isclose(res[1], 42.0, atol=0.05)
    assert np.isclose(res[2], 100.0, atol=0.01)
    # Infeasible huge negative upfront should return NaN rather than clamping to 1 bp
    assert np.isnan(res[3])
    # Tenor <= 0.25 should return NaN
    assert np.isnan(res[4])


def test_normalize_coupon_bps():
    s = pd.Series([0.0025, 0.25, 25, 0.01, 1.0, 100, 0.05, 5.0, 500, -10])
    out = normalize_coupon_bps(s)
    expected = [25.0, 25.0, 25.0, 100.0, 100.0, 100.0, 500.0, 500.0, 500.0]
    assert np.allclose(out.iloc[:9].values, expected)
    assert np.isnan(out.iloc[9])


def test_clean_issuer_name_index_and_red6():
    # Index exclusion must run before AI_WATCHLIST match
    assert clean_issuer_name("CDX.NA.IG.43 ORACLE", "CDX.NA.IG.43 ORACLE") == (None, True, False)
    # RED6 code 6EC42L in blob resolves to Oracle
    assert clean_issuer_name("6EC42L", " |  | 6EC42L") == ("Oracle", True, True)
    # Standard non-core name trims punctuation and whitespace
    assert clean_issuer_name("  Acme   Corp. - ", "Acme Corp.") == ("Acme Corp", True, False)


def test_parse_all_cds_csvs_lifecycle_and_columns(tmp_path: Path):
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_10.csv"
    rows = [
        # 1. Oracle matched via Underlier ID-Leg 1 even when Underlying Asset Name is blank
        {
            "UPI Underlier Name": "",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "6EC42L",
            "UPI FISN": "",
            "Dissemination Identifier": "D1",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T14:00:00Z",
            "Execution Timestamp": "2026-12-10T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "10,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "120.5",
            "Price unit of measure": "BASIS",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI1",
        },
        # 2. Duplicate D1 superseded by later event timestamp
        {
            "UPI Underlier Name": "",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "6EC42L",
            "UPI FISN": "",
            "Dissemination Identifier": "D1",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T14:05:00Z",
            "Execution Timestamp": "2026-12-10T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "10,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "122.0",
            "Price unit of measure": "BASIS",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI1",
        },
        # 3. Original print D2 that gets modified by D3 (MODI) -> D2 dropped, D3 kept
        {
            "UPI Underlier Name": "ACME CORP",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D2",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T15:00:00Z",
            "Execution Timestamp": "2026-12-10T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Fixed rate-Leg 1": "500",
            "Price": "",
            "Price unit of measure": "",
            "Spread-Leg 1": "0.025",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI2",
        },
        {
            "UPI Underlier Name": "Acme Corp",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D3",
            "Original Dissemination Identifier": "D2",
            "Action type": "MODI",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T15:10:00Z",
            "Execution Timestamp": "2026-12-10T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Fixed rate-Leg 1": "500",
            "Price": "",
            "Price unit of measure": "",
            "Spread-Leg 1": "260",
            "Spread notation-Leg 1": "BASP",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI2",
        },
        # 4. Print D4 cancelled by D5 (CANC) -> both D4 and D5 dropped
        {
            "UPI Underlier Name": "Acme Corp",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D4",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T16:00:00Z",
            "Execution Timestamp": "2026-12-10T16:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "300",
            "Price unit of measure": "BASP",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI2",
        },
        {
            "UPI Underlier Name": "Acme Corp",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D5",
            "Original Dissemination Identifier": "D4",
            "Action type": "CANC",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T16:05:00Z",
            "Execution Timestamp": "2026-12-10T16:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "300",
            "Price unit of measure": "BASP",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI2",
        },
        # 5. Print D6 is valid NEWT, later D7 is TERM referencing D6 -> D6 stays, D7 excluded
        {
            "UPI Underlier Name": "ACME CORP",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D6",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T17:00:00Z",
            "Execution Timestamp": "2026-12-10T17:00:00Z",
            "Expiration Date": "2046-12-20T00:00:00Z",  # ~20Y -> bucket "Other"
            "Notional amount-Leg 1": "1,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "180",
            "Price unit of measure": "BPS",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI3",
        },
        {
            "UPI Underlier Name": "ACME CORP",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D7",
            "Original Dissemination Identifier": "D6",
            "Action type": "TERM",
            "Event type": "TERM",
            "Event timestamp": "2026-12-10T18:00:00Z",
            "Execution Timestamp": "2026-12-10T17:00:00Z",
            "Expiration Date": "2046-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "180",
            "Price unit of measure": "BPS",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI3",
        },
        # 6. Portfolio compression print D8 (COMP) -> excluded
        {
            "UPI Underlier Name": "MICROSOFT CORPORATION",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "",
            "UPI FISN": "",
            "Dissemination Identifier": "D8",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "COMP",
            "Event timestamp": "2026-12-10T18:30:00Z",
            "Execution Timestamp": "2026-12-10T18:30:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Fixed rate-Leg 1": "100",
            "Price": "35",
            "Price unit of measure": "BPS",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
            "Unique Product Identifier": "UPI4",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)

    df = parse_all_cds_csvs([csv_path])
    assert set(df["dissem_id"]) == {"D1", "D3", "D6"}

    d1 = df.loc[df["dissem_id"] == "D1"].iloc[0]
    assert d1["issuer"] == "Oracle"
    assert np.isclose(d1["par_spread_bps"], 122.0)

    d3 = df.loc[df["dissem_id"] == "D3"].iloc[0]
    d6 = df.loc[df["dissem_id"] == "D6"].iloc[0]
    # Case unification merges "Acme Corp" and "ACME CORP"
    assert d3["issuer"] == d6["issuer"]
    assert bool(d3["is_capped"]) is True
    assert np.isclose(d3["par_spread_bps"], 260.0)
    assert d6["tenor_bucket"] == "Other"
    assert "nan" not in set(df["tenor_bucket"])

    out_json = tmp_path / "cds_data.json"
    payload = export_dashboard_json(df, out_json=out_json, days_back=45, files_processed=1)
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["meta"]["total_prints"] == 3
    assert len(loaded["cols"]["s"]) == 3
    assert payload["meta"]["total_issuers"] == 2


def test_sec_numeric_spread_notations_and_commas(tmp_path: Path):
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_16.csv"
    rows = [
        # Notation 1 = Monetary amount -> must NOT become direct_spread bps
        {
            "UPI Underlier Name": "ACME CORP",
            "Dissemination Identifier": "N1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "84,876,004.42",
            "Spread notation-Leg 1": "1",
        },
        # Notation 2 = Percentage (1.25 -> 125 bps)
        {
            "UPI Underlier Name": "ACME CORP",
            "Dissemination Identifier": "N2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:01:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "1.25",
            "Spread notation-Leg 1": "2",
        },
        # Notation 3 = Decimal (0.0295 -> 295 bps)
        {
            "UPI Underlier Name": "ORACLE CORPORATION",
            "Dissemination Identifier": "N3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:02:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0295",
            "Spread notation-Leg 1": "3",
        },
        # Notation 4 = Basis points with comma ("1,250" -> 1250 bps)
        {
            "UPI Underlier Name": "COREWEAVE, INC",
            "Dissemination Identifier": "N4",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:03:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Fixed rate-Leg 1": "0.05",
            "Spread-Leg 1": "1,250",
            "Spread notation-Leg 1": "4",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")
    assert by_id.loc["N1", "pricing_source"] == "missing"
    assert np.isnan(by_id.loc["N1", "par_spread_bps"])
    assert np.isclose(by_id.loc["N2", "par_spread_bps"], 125.0)
    assert np.isclose(by_id.loc["N3", "par_spread_bps"], 295.0)
    assert np.isclose(by_id.loc["N4", "par_spread_bps"], 1250.0)
