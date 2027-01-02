"""Unit tests for scripts/build_data.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

# pyrefly: ignore[missing-import]
from build_data import (
    _collect_cached_slices,
    bucket_tenor,
    clean_issuer_name,
    compute_isda_accrued_pct,
    compute_notional_usd,
    export_dashboard_json,
    export_raw_prints_json,
    main,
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
        [upf_pos, upf_neg, upf_zero, -0.50, 0.05, 0.005],
        [100.0, 100.0, 100.0, 100.0, 100.0, 100.0],
        [5.0, 5.0, 5.0, 5.0, 0.02, 0.10],
    )

    assert np.isclose(res[0], 325.0, atol=0.05)
    assert np.isclose(res[1], 42.0, atol=0.05)
    assert np.isclose(res[2], 100.0, atol=0.01)
    # Infeasible huge negative upfront should return NaN rather than clamping to 1 bp
    assert np.isnan(res[3])
    # Tenor < 0.05 should return NaN, while 0.10 is solvable
    assert np.isnan(res[4])
    assert np.isfinite(res[5]) and res[5] > 0

    # Vectorized recovery array support (Subordinated R=0.20 vs Senior R=0.40)
    res_rec = solve_par_spread_vec([0.65, 0.65], [100.0, 100.0], [5.0, 5.0], recovery=[0.40, 0.20])
    assert np.isnan(res_rec[0])  # infeasible at R=0.40
    assert np.isfinite(res_rec[1]) and res_rec[1] > 2000.0  # solvable at R=0.20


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
        # 3. Original print D2 that gets corrected by D3 (CORR) -> D2 dropped, D3 kept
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
            "Action type": "CORR",
            "Event type": "",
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
    # D7 (TERM) kept as bilateral_action, D8 (COMP) kept as chum_bucket; D4/D5 (CANC) & superseded D2 dropped
    assert set(df["dissem_id"]) == {"D1", "D3", "D6", "D7", "D8"}

    by_id = df.set_index("dissem_id")
    d1 = by_id.loc["D1"]
    assert d1["issuer"] == "Oracle"
    assert np.isclose(d1["par_spread_bps"], 122.0)

    d3 = by_id.loc["D3"]
    d6 = by_id.loc["D6"]
    # Case unification merges "Acme Corp" and "ACME CORP"
    assert d3["issuer"] == d6["issuer"]
    assert bool(d3["is_capped"]) is True
    assert np.isclose(d3["par_spread_bps"], 260.0)
    assert d6["tenor_bucket"] == ">10Y"
    assert "nan" not in set(df["tenor_bucket"])

    assert by_id.loc["D7", "pricing_source"] == "bilateral_action"
    assert by_id.loc["D8", "pricing_source"] == "chum_bucket"
    assert pd.isna(by_id.loc["D8", "par_spread_bps"])

    out_json = tmp_path / "cds_data.json"
    payload = export_dashboard_json(df, out_json=out_json, days_back=45, files_processed=1)
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["meta"]["total_prints"] == 5
    assert len(loaded["cols"]["s"]) == 5
    assert None in loaded["cols"]["s"]  # chum_bucket row preserves null spread
    assert payload["meta"]["total_issuers"] == 3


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
    assert by_id.loc["N1", "pricing_source"] == "chum_bucket"
    assert np.isnan(by_id.loc["N1", "par_spread_bps"])
    assert np.isclose(by_id.loc["N2", "par_spread_bps"], 125.0)
    assert np.isclose(by_id.loc["N3", "par_spread_bps"], 295.0)
    assert np.isclose(by_id.loc["N4", "par_spread_bps"], 1250.0)


def test_ufro_dual_branch_anchoring_and_isda_accrued(tmp_path: Path):
    """Netflix-style 500bp unsigned UFRO resolves to ~55 bps via direct or cross-coupon anchor."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_10.csv"
    rows = [
        # 1. Netflix 500bp coupon unsigned UFRO: tight ~55.7 bps (wide would be ~1221 bps)
        {
            "UPI Underlier Name": "NETFLIX, INC.",
            "Underlying Asset Name": "NETFLIX;INC.",
            "Underlier ID-Leg 1": "6A521L",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "NF1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-09T17:10:01Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "624609.45031",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 2. Netflix 100bp coupon unsigned UFRO: tight ~55 bps (no direct spread needed -> cross-coupon anchor!)
        {
            "UPI Underlier Name": "SR NT 144A",
            "Underlying Asset Name": "Netflix;Inc.",
            "Underlier ID-Leg 1": "6A521L",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "NF2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-11-02T19:26:58Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "4,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "80624.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 3. Unambiguous wide UFRO: 100bp coupon + 10.6% upfront (impossible tight branch)
        {
            "UPI Underlier Name": "TEST WIDE CORP",
            "Underlying Asset Name": "TEST WIDE CORP",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "TW1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "212000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 4. Ambiguous 500bp UFRO with no direct or cross-coupon anchor -> ufro_ambiguous
        {
            "UPI Underlier Name": "MYSTERY CORP",
            "Underlying Asset Name": "MYSTERY CORP",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "MY1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "360000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")

    # Cross-coupon anchor resolves both Netflix prints to ~50-65 bps
    assert by_id.loc["NF1", "pricing_source"] == "ufro_anchored"
    assert 45.0 <= by_id.loc["NF1", "par_spread_bps"] <= 65.0
    assert by_id.loc["NF2", "pricing_source"] == "ufro_anchored"
    assert 45.0 <= by_id.loc["NF2", "par_spread_bps"] <= 70.0
    assert by_id.loc["NF1", "issuer"] == by_id.loc["NF2", "issuer"]

    # 100bp coupon + 10.6% upfront cannot trade tight -> mathematically unambiguous
    assert by_id.loc["TW1", "pricing_source"] == "ufro_unambiguous"
    assert 360.0 <= by_id.loc["TW1", "par_spread_bps"] <= 400.0

    # Unanchored 500bp dual-feasible print -> ufro_ambiguous
    assert by_id.loc["MY1", "pricing_source"] == "ufro_ambiguous"


def test_entity_cleaning_red6_rescue_sub_and_fisn_filters(tmp_path: Path):
    """Verify entity priority, RED6 rescue, bond rejection, Sub suffix, and TRS exclusion."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_16.csv"
    rows = [
        # 1. Direct entity name in Underlying Asset Name even when UPI Underlier Name is "SR NT 144A"
        {
            "UPI Underlier Name": "SR NT 144A",
            "Underlying Asset Name": "Netflix;Inc.",
            "Underlier ID-Leg 1": "6A521L",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "E1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.006",
            "Spread notation-Leg 1": "3",
        },
        # 2. Blank Underlying Asset Name + bond title, rescued via 6A521LSN1 -> prefix 6A521L
        {
            "UPI Underlier Name": "SR NT 144A",
            "Underlying Asset Name": "",
            "Underlier ID-Leg 1": "6A521LSN1",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "E2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:05:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0061",
            "Spread notation-Leg 1": "3",
        },
        # 3. Subordinated CDS gets " (Sub)" suffix
        {
            "UPI Underlier Name": "BARCLAYS BANK PLC",
            "Underlying Asset Name": "BARCLAYS BANK PLC",
            "Underlier ID-Leg 1": "06DABK",
            "UPI FISN": "NA/CDS Corp SN Sub",
            "Dissemination Identifier": "E3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:10:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.012",
            "Spread notation-Leg 1": "3",
        },
        # 4. Unresolvable generic bond name "BD" with unknown ID -> dropped
        {
            "UPI Underlier Name": "BD",
            "Underlying Asset Name": "US999999AA11",
            "Underlier ID-Leg 1": "US999999AA11",
            "UPI FISN": "NA/CDS Sov SN Sr",
            "Dissemination Identifier": "E4",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:15:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.05",
            "Spread notation-Leg 1": "3",
        },
        # 5. Non-CDS loan/total-return swap FISN -> dropped
        {
            "UPI Underlier Name": "",
            "Underlying Asset Name": "CoreWeave Financing DDTL",
            "Underlier ID-Leg 1": "21882EAB4",
            "UPI FISN": "NA/Cr Sw Oth Oth Corp Cs",
            "Dissemination Identifier": "E5",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T14:20:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.011",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    assert set(df["dissem_id"]) == {"E1", "E2", "E3"}
    by_id = df.set_index("dissem_id")
    assert by_id.loc["E1", "issuer"] == by_id.loc["E2", "issuer"]
    assert by_id.loc["E1", "issuer"] == "Netflix, Inc"
    assert by_id.loc["E3", "issuer"] == "BARCLAYS BANK PLC (Sub)"


def test_portfolio_burst_notation3_bps_and_currency_mismatch(tmp_path: Path):
    """Verify CDX skew burst exclusion, notation-3 >=1 bps guard, and currency mismatch guard."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_16.csv"
    rows = [
        # 1-3: 3 distinct issuers sharing exact ($1M, $55,983.33) UFRO on same date -> neutralized
        {
            "Underlying Asset Name": "Issuer Alpha",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "B1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T19:04:47Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "55983.33",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        {
            "Underlying Asset Name": "Issuer Beta",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "B2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T19:04:48Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "55983.33",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        {
            "Underlying Asset Name": "Issuer Gamma",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "B3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T19:04:49Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "55983.33",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 4: Notation 3 with >= 1.0 value ("60.56") stays 60.56 bps instead of 605,600 bps
        {
            "Underlying Asset Name": "Issuer Delta",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "N3B",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T12:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "4,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "60.56",
            "Spread notation-Leg 1": "3",
        },
        # 5: Cross-currency UFRO with unknown currency (EUR notional vs ZZZ other payment) -> not priced
        {
            "Underlying Asset Name": "Issuer Delta",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-16T13:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "200000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "ZZZ",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")
    for bid in ("B1", "B2", "B3"):
        assert np.isnan(by_id.loc[bid, "par_spread_bps"])
    assert np.isclose(by_id.loc["N3B", "par_spread_bps"], 60.56)
    assert np.isnan(by_id.loc["FX1", "par_spread_bps"])


def test_incremental_archive_merge_and_cross_batch_lifecycle(tmp_path: Path):
    """Day 2 CSV supersedes/cancels Day 1 archived trades while preserving untouched Day 1 history."""
    cache_dir = tmp_path / "cache"
    csv_dir = cache_dir / "csvs"
    csv_dir.mkdir(parents=True)
    archive_path = tmp_path / "archive.parquet"
    out_json = tmp_path / "cds_data.json"

    day1_csv = csv_dir / "SEC_CUMULATIVE_CREDITS_2025_12_20.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A1",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2025-12-20T14:00:00Z",
                "Execution Timestamp": "2025-12-20T14:00:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.015",
                "Spread notation-Leg 1": "3",
            },
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A2",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2025-12-20T15:00:00Z",
                "Execution Timestamp": "2025-12-20T15:00:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.016",
                "Spread notation-Leg 1": "3",
            },
            {
                "Underlying Asset Name": "Beta Inc",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A3",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2025-12-20T16:00:00Z",
                "Execution Timestamp": "2025-12-20T16:00:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.008",
                "Spread notation-Leg 1": "3",
            },
        ]
    ).to_csv(day1_csv, index=False)

    df_day1 = parse_all_cds_csvs([day1_csv])
    df_day1.to_parquet(archive_path, index=False)

    # Day 2 (nearly a year later): only Day 2 CSV is passed alongside existing archive
    day2_csv = csv_dir / "SEC_CUMULATIVE_CREDITS_2026_12_16.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A1_CANC",
                "Original Dissemination Identifier": "A1",
                "Action type": "CANC",
                "Event type": "TRAD",
                "Event timestamp": "2026-12-16T10:00:00Z",
                "Execution Timestamp": "2025-12-20T14:00:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.015",
                "Spread notation-Leg 1": "3",
            },
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A2_CORR",
                "Original Dissemination Identifier": "A2",
                "Action type": "CORR",
                "Event type": "",
                "Event timestamp": "2026-12-16T11:00:00Z",
                "Execution Timestamp": "2025-12-20T15:00:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.0175",
                "Spread notation-Leg 1": "3",
            },
            {
                "Underlying Asset Name": "Gamma LLC",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "A4",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2026-12-16T12:00:00Z",
                "Execution Timestamp": "2026-12-16T12:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "3,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.009",
                "Spread notation-Leg 1": "3",
            },
        ]
    ).to_csv(day2_csv, index=False)

    arch_df = pd.read_parquet(archive_path)
    merged = parse_all_cds_csvs([day2_csv], existing_archive=arch_df)
    assert set(merged["dissem_id"]) == {"A2_CORR", "A3", "A4"}
    by_id = merged.set_index("dissem_id")
    assert np.isclose(by_id.loc["A2_CORR", "par_spread_bps"], 175.0)
    assert np.isclose(by_id.loc["A3", "par_spread_bps"], 80.0)
    assert np.isclose(by_id.loc["A4", "par_spread_bps"], 90.0)

    payload = export_dashboard_json(merged, out_json=out_json, days_back=14, files_processed=1)
    assert payload["meta"]["total_prints"] == 3
    assert payload["meta"]["min_date"] == "2025-12-20"
    assert payload["meta"]["max_date"] == "2026-12-16"


def test_time_localized_anchoring_across_regime_shift(tmp_path: Path):
    """+-45d local Tier 1 anchoring resolves tight Jan regime (~55 bps) and distressed Dec regime (~1,250 bps)."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_16.csv"
    rows = [
        # Jan 2026: direct spread at 55 bps + 500bp unsigned UFRO (~21% upfront)
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "R_JAN_DIR",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-01-15T15:00:00Z",
            "Expiration Date": "2031-03-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0055",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "R_JAN_UFRO",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-01-20T15:00:00Z",
            "Expiration Date": "2031-03-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "630000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Dec 2026: direct spread at 1,250 bps + 500bp unsigned UFRO (~21% upfront)
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "R_DEC_DIR",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Spread-Leg 1": "0.125",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "R_DEC_UFRO",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-15T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "630000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")
    assert by_id.loc["R_JAN_UFRO", "pricing_source"] == "ufro_anchored"
    assert 30.0 <= by_id.loc["R_JAN_UFRO", "par_spread_bps"] <= 90.0
    assert by_id.loc["R_DEC_UFRO", "pricing_source"] == "ufro_anchored"
    assert 1100.0 <= by_id.loc["R_DEC_UFRO", "par_spread_bps"] <= 1450.0


def test_archive_fallback_when_no_new_csvs(tmp_path: Path):
    """CLI main() succeeds cleanly using existing rolling archive when 0 CSVs match the window."""
    cache_dir = tmp_path / "cache"
    (cache_dir / "csvs").mkdir(parents=True)
    seed_csv = tmp_path / "seed.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Seed Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "S1",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-06-15T15:00:00Z",
                "Expiration Date": "2031-06-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.012",
                "Spread notation-Leg 1": "3",
            }
        ]
    ).to_csv(seed_csv, index=False)
    archive_path = tmp_path / "archive.parquet"
    parse_all_cds_csvs([seed_csv]).to_parquet(archive_path, index=False)

    out_json = tmp_path / "out.json"
    rc = main(
        [
            "--days-back",
            "7",
            "--skip-download",
            "--cache-dir",
            str(cache_dir),
            "--archive-parquet",
            str(archive_path),
            "--out-json",
            str(out_json),
        ]
    )
    assert rc == 0
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["meta"]["total_prints"] == 1
    assert loaded["issuers"] == ["Seed Corp"]


def test_slices_only_overlays_live_data_without_mutating_eod_archive(tmp_path: Path):
    """--slices-only overlays cached slices onto EOD archive without rewriting the EOD Parquet."""
    cache_dir = tmp_path / "cache"
    (cache_dir / "csvs").mkdir(parents=True)
    slice_day_dir = cache_dir / "slices" / "2026_12_18"
    slice_day_dir.mkdir(parents=True)

    seed_csv = tmp_path / "eod.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "EOD Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "EOD1",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-12-17T15:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.0095",
                "Spread notation-Leg 1": "3",
            }
        ]
    ).to_csv(seed_csv, index=False)

    archive_path = tmp_path / "eod_archive.parquet"
    parse_all_cds_csvs([seed_csv]).to_parquet(archive_path, index=False)

    slice_csv = slice_day_dir / "SEC_SLICE_CREDITS_2026_12_18_1.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Live Slice Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "SL1",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-12-18T14:30:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "3,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.0145",
                "Spread notation-Leg 1": "3",
            }
        ]
    ).to_csv(slice_csv, index=False)

    out_json = tmp_path / "out.json"
    rc = main(
        [
            "--slices-only",
            "--include-slices",
            "--skip-download",
            "--cache-dir",
            str(cache_dir),
            "--archive-parquet",
            str(archive_path),
            "--out-json",
            str(out_json),
        ]
    )
    assert rc == 0
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["meta"]["total_prints"] == 2
    assert loaded["meta"]["slice_count"] == 1
    assert loaded["meta"]["slice_date"] == "2026-12-18"
    assert set(loaded["issuers"]) == {"EOD Corp", "Live Slice Corp"}

    # EOD Parquet archive must remain pure EOD (SL1 not persisted into archive)
    arch_after = pd.read_parquet(archive_path)
    assert set(arch_after["dissem_id"]) == {"EOD1"}


def test_slice_pruning_when_cumulative_exists(tmp_path: Path):
    """Slice dir for a date is automatically pruned once the cumulative ZIP arrives."""
    cache_dir = tmp_path / "cache"
    zip_dir = cache_dir / "zips"
    zip_dir.mkdir(parents=True)
    d17 = cache_dir / "slices" / "2026_12_17"
    d18 = cache_dir / "slices" / "2026_12_18"
    d17.mkdir(parents=True)
    d18.mkdir(parents=True)
    (d17 / "SEC_SLICE_CREDITS_2026_12_17_1.csv").write_text("a\n", encoding="utf-8")
    (d18 / "SEC_SLICE_CREDITS_2026_12_18_1.csv").write_text("a\n", encoding="utf-8")

    # Cumulative ZIP exists for 2026_12_17, not for 2026_12_18
    (zip_dir / "SEC_CUMULATIVE_CREDITS_2026_12_17.zip").write_bytes(b"PK")

    csvs, meta = _collect_cached_slices(cache_dir)
    assert not d17.exists()
    assert d18.exists()
    assert len(csvs) == 1
    assert meta == {"slice_date": "2026-12-18", "slice_count": 1}


def test_spread_notation_3_100x_understatement_and_ig_preservation(tmp_path: Path):
    """Understated 100x Spread notation=3 prints are rescaled while tight IG prints stay intact."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    rows = [
        # CoreWeave 5Y 0.000375 with cpn=500 and no UFRO -> 375.0 bps
        {
            "Underlying Asset Name": "COREWEAVE;INC.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "U1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.000375",
            "Spread notation-Leg 1": "3",
        },
        # CoreWeave 5Y 0.000530 with cpn=500 and no UFRO -> 530.0 bps
        {
            "Underlying Asset Name": "CoreWeave;Inc.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "U2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.000530",
            "Spread notation-Leg 1": "3",
        },
        # Genuine tight 1Y IG print: 0.0006 with cpn=100 -> stays 6.0 bps
        {
            "Underlying Asset Name": "Tight IG Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "IG1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T16:00:00Z",
            "Expiration Date": "2027-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "0.0006",
            "Spread notation-Leg 1": "3",
        },
        # Genuine tight 3Y IG print: 0.00098 with cpn=100 -> stays 9.8 bps
        {
            "Underlying Asset Name": "Tight IG Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "IG3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T17:00:00Z",
            "Expiration Date": "2029-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "0.00098",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])

    by_id = df.set_index("dissem_id")["par_spread_bps"].to_dict()
    assert np.isclose(by_id["U1"], 375.0)
    assert np.isclose(by_id["U2"], 530.0)
    assert np.isclose(by_id["IG1"], 6.0)
    assert np.isclose(by_id["IG3"], 9.8)


def test_exact_isda_pts_upfront_guard(tmp_path: Path):
    """Exact ISDA accrued matching rejects points-upfront/100 while preserving real tight 1Y IG prints."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    rows = [
        # CoreWeave Apr 14 2026: 1.25 pts upfront misreported as 0.000125 with $17,778 UFRO on $2M (0.8889%)
        # Act/360 accrued from Mar 20 to Apr 15 = 26 days -> 500bps * 26/360 = 0.3611%; 1.25% - 0.3611% = 0.8889%
        {
            "Underlying Asset Name": "CoreWeave Inc",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "PTS1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-04-14T13:05:04Z",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.000125",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "17778.0",
            "Other payment type": "UFRO",
        },
        # Real tight 1Y IG print (May 26 2026): 0.0005 (5.0 bps), no coupon, $12,713.70 on $5M (0.254%) -> preserved
        {
            "Underlying Asset Name": "Northrop Grumman Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REAL1Y",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-05-26T18:01:27Z",
            "Expiration Date": "2027-06-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.0005",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "12713.70",
            "Other payment type": "UFRO",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])

    pts_row = df[df["dissem_id"] == "PTS1"].iloc[0]
    # Native coupon_bps stays NaN for full provenance, while effective_coupon_bps is backfilled to 500 bps
    assert pd.isna(pts_row["coupon_bps"])
    assert np.isclose(pts_row["effective_coupon_bps"], 500.0)
    assert bool(pts_row["coupon_inferred"]) is True
    assert pts_row["pricing_source"] != "direct_spread"
    assert pts_row["pricing_source"].startswith("ufro_")
    assert np.isfinite(pts_row["par_spread_bps"]) and pts_row["par_spread_bps"] > 500.0

    real_row = df.loc[df["dissem_id"] == "REAL1Y"].iloc[0]
    assert real_row["pricing_source"] == "direct_spread"
    assert np.isclose(real_row["par_spread_bps"], 5.0)


def test_tier1_anchor_staleness_cutoff_coreweave(tmp_path: Path):
    """Tier 1 prints older than 90 days must not override CoreWeave's wide_default prior."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    rows = [
        # Old direct_spread prints (> 12 months before Dec 2026), well outside +-90d window
        {
            "Underlying Asset Name": "CoreWeave;Inc.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "OLD1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2025-10-24T18:53:28Z",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.000450",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "",
            "Other payment type": "",
        },
        {
            "Underlying Asset Name": "CoreWeave;Inc.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "OLD2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2025-11-10T18:35:51Z",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.000530",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "",
            "Other payment type": "",
        },
        # Dec 17 2026 5Y print: $751,111.11 UFRO on $4M (~18.78%), 500bp coupon -> ~1,187 bps wide
        {
            "Underlying Asset Name": "CoreWeave Inc",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "DEC5Y",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-17T20:38:08Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "4,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "751111.11",
            "Other payment type": "UFRO",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})

    dec = df.loc[df["dissem_id"] == "DEC5Y"].iloc[0]
    assert dec["pricing_source"] == "ufro_prior"
    assert dec["par_spread_bps"] > 1100.0


def test_tenor_aware_curve_scaling_1y_and_same_tenor(tmp_path: Path):
    """5Y Tier 1 anchors scale down for 1Y IG curves, while same-tenor 1Y anchors take priority."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    rows = [
        # Alphabet: 5Y direct_spread = 90 bps + 1Y (0.56Y) UFRO 0.586765% -> should solve to ~28 bps (not ~240 bps)
        {
            "Underlying Asset Name": "ALPHABET INC.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "GOOG5",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T18:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "0.0090",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "",
            "Other payment type": "",
        },
        {
            "Underlying Asset Name": "ALPHABET INC.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "GOOG1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-11-25T16:54:25Z",
            "Expiration Date": "2027-06-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "29338.24",
            "Other payment type": "UFRO",
        },
        # Oracle: 5Y direct_spread = 340 bps AND same-tenor 1Y direct_spread = 170 bps -> 1Y UFRO stays wide (~186 bps)
        {
            "Underlying Asset Name": "ORACLE CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ORCL5",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-15T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "0.0340",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "",
            "Other payment type": "",
        },
        {
            "Underlying Asset Name": "ORACLE CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ORCL1_DIR",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-15T14:10:00Z",
            "Expiration Date": "2027-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "0.0170",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "",
            "Other payment type": "",
        },
        {
            "Underlying Asset Name": "ORACLE CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ORCL1_UFRO",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-15T15:00:00Z",
            "Expiration Date": "2027-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "",
            "Spread notation-Leg 1": "",
            "Other payment amount": "53000.0",
            "Other payment type": "UFRO",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])

    goog1 = df.loc[df["dissem_id"] == "GOOG1"].iloc[0]
    assert goog1["par_spread_bps"] < 45.0

    orcl1 = df.loc[df["dissem_id"] == "ORCL1_UFRO"].iloc[0]
    assert orcl1["par_spread_bps"] > 150.0


def test_tier2_cross_coupon_dedup_and_close_pair_constellation(tmp_path: Path):
    """Tier 2 daily deduplication and close-in-time cross-coupon pairing prevent duplicate bursts from flipping IG prints."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    rows = []
    # 6 intraday duplicate 500bp prints on 2026-03-11 at ~306-327 bps (noise burst)
    for k in range(6):
        rows.append(
            {
                "Underlying Asset Name": "Constellation Energy Generation;LLC",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": f"BURST_{k}",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": f"2026-03-11T04:1{k}:00Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "500,000",
                "Fixed rate-Leg 1": "500",
                "Spread-Leg 1": "",
                "Other payment amount": "43094.5",
                "Other payment type": "UFRO",
            }
        )
    # Apr 8 2026 1Y (1.7Y) 500bp print: s_minus ~ 7.6 bps, s_plus ~ 1,112 bps -> must stay < 25 bps
    rows.append(
        {
            "Underlying Asset Name": "Constellation Energy Generation;LLC",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CON_1Y",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-04-08T17:33:16Z",
            "Expiration Date": "2027-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "",
            "Other payment amount": "166735.58",
            "Other payment type": "UFRO",
        }
    )
    # Aug 10 2026 5Y 100bp print: s_minus ~ 59.6 bps, s_plus ~ 149.3 bps -> must resolve to ~60 bps
    rows.append(
        {
            "Underlying Asset Name": "Constellation Energy Generation;LLC",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CON_5Y",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-08-10T20:30:35Z",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Fixed rate-Leg 1": "100",
            "Spread-Leg 1": "",
            "Other payment amount": "17205.58",
            "Other payment type": "UFRO",
        }
    )
    # Same-day Nov 2 2026 cross-coupon pair (500bp at 52.6 bps & 100bp at 58.8 bps)
    rows.extend(
        [
            {
                "Underlying Asset Name": "Constellation Energy Generation;LLC",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "CON_NOV_500",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-11-02T18:40:01Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "1,000,000",
                "Fixed rate-Leg 1": "500",
                "Spread-Leg 1": "",
                "Other payment amount": "172755.0",
                "Other payment type": "UFRO",
            },
            {
                "Underlying Asset Name": "Constellation Energy Generation;LLC",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "CON_NOV_100",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-11-02T18:41:25Z",
                "Expiration Date": "2030-12-20T00:00:00Z",
                "Notional amount-Leg 1": "1,000,000",
                "Fixed rate-Leg 1": "100",
                "Spread-Leg 1": "",
                "Other payment amount": "16521.0",
                "Other payment type": "UFRO",
            },
        ]
    )

    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")["par_spread_bps"].to_dict()

    assert by_id["CON_1Y"] < 25.0
    assert 45.0 <= by_id["CON_5Y"] <= 75.0


def test_report_date_tracking_and_legacy_backdated_prints(tmp_path: Path):
    """Track DTCC report_date separately from back-dated trade timestamps and upgrade legacy archives."""
    csv_day1 = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_11_10.csv"
    csv_day2 = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_11_12.csv"
    out_json = tmp_path / "cds_data.json"

    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "R1",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2026-11-10T14:00:00Z",
                "Execution Timestamp": "2026-11-10T14:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.012",
                "Spread notation-Leg 1": "3",
            },
            {
                "Underlying Asset Name": "Legacy Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "R_OLD",
                "Original Dissemination Identifier": "",
                "Action type": "CORR",
                "Event type": "TRAD",
                "Event timestamp": "2012-01-13T15:00:00Z",
                "Execution Timestamp": "2012-01-13T15:00:00Z",
                "Expiration Date": "2027-12-20T00:00:00Z",
                "Notional amount-Leg 1": "1,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.025",
                "Spread notation-Leg 1": "3",
            },
        ]
    ).to_csv(csv_day1, index=False)

    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Beta LLC",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "R2",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2026-11-12T16:00:00Z",
                "Execution Timestamp": "2026-11-12T16:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "3,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.009",
                "Spread notation-Leg 1": "3",
            },
        ]
    ).to_csv(csv_day2, index=False)

    df = parse_all_cds_csvs([csv_day1, csv_day2])
    assert len(df) == 3
    payload = export_dashboard_json(df, out_json=out_json, days_back=14, files_processed=2)
    meta = payload["meta"]
    assert meta["total_prints"] == 3
    assert meta["min_date"] == "2012-01-13"
    assert meta["max_date"] == "2026-11-12"
    assert meta["report_min_date"] == "2026-11-10"
    assert meta["report_max_date"] == "2026-11-12"
    assert payload["report_dates"] == ["2026-11-10", "2026-11-12"]
    decoded_rd = [payload["report_dates"][i] for i in payload["cols"]["rd"]]
    assert decoded_rd.count("2026-11-10") == 2
    assert decoded_rd.count("2026-11-12") == 1
    assert decoded_rd[0] == "2026-11-10"  # 2012-01-13 backdated print sorted first

    # Legacy archive upgrade: drop report_date, re-ingest day1 CSV (covers R1 & R_OLD, not R2)
    legacy_arch = df.drop(columns=["report_date"]).copy()
    upgraded = parse_all_cds_csvs([csv_day1], existing_archive=legacy_arch)
    by_id = upgraded.set_index("dissem_id")["report_date"].to_dict()
    assert by_id["R1"] == "2026-11-10"
    assert by_id["R_OLD"] == "2026-11-10"
    assert pd.isna(by_id["R2"])

    # Partial coverage (< 90%) leaves report_min_date None while still populating report_max_date
    partial_payload = export_dashboard_json(
        upgraded, out_json=tmp_path / "partial.json", days_back=14, files_processed=1
    )
    assert partial_payload["meta"]["report_min_date"] is None
    assert partial_payload["meta"]["report_max_date"] == "2026-11-10"
    assert partial_payload["report_dates"] == ["2026-11-10"]
    assert -1 in partial_payload["cols"]["rd"]


def test_stellantis_corr_poison_and_same_regime_bracketing(tmp_path: Path):
    """Poisoned CORR ufro_unambiguous rows must not flip Tier-1A exact-anchored UFRO prints."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_10_22.csv"
    rows = [
        # Tier-1A exact anchor (Feb 10 2026)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_EX1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-02-10T14:00:00Z",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.017",
            "Spread notation-Leg 1": "3",
        },
        # Tier-1A exact anchor (Mar 16 2026)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_EX2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-03-16T14:00:00Z",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.01904",
            "Spread notation-Leg 1": "3",
        },
        # Poisoned CORR ufro_unambiguous (~2,233 bps) from reduced notional
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_POISON",
            "Action type": "CORR",
            "Event type": "",
            "Execution Timestamp": "2026-03-16T16:00:00Z",
            "Expiration Date": "2030-06-20T00:00:00Z",
            "Notional amount-Leg 1": "700,000",
            "Fixed rate-Leg 1": "500",
            "Other payment amount": "234275.14",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
            "Notional currency-Leg 1": "EUR",
        },
        # Apr 10 dual-feasible 500bp UFRO (tight ~175 bps vs wide ~1,020 bps)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_APR",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-04-10T14:00:00Z",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "500",
            "Other payment amount": "314740.90",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
            "Notional currency-Leg 1": "EUR",
        },
        # May 15 dual-feasible 500bp UFRO (within ±60d of Mar 16 Tier-1A)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_MAY",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-05-15T14:00:00Z",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "500",
            "Other payment amount": "314740.90",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
            "Notional currency-Leg 1": "EUR",
        },
        # Jun 25 dual-feasible 500bp UFRO (>90d from both Mar 16 and Oct 22 -> bracketed by Tier-1A)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_JUN",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-06-25T14:00:00Z",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "4,000,000",
            "Fixed rate-Leg 1": "500",
            "Other payment amount": "588303.80",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
            "Notional currency-Leg 1": "EUR",
        },
        # Tier-1A exact anchor (Oct 22 2026)
        {
            "Underlying Asset Name": "STELLANTIS N.V",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ST_EX3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-10-22T14:00:00Z",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "4,000,000",
            "Fixed rate-Leg 1": "500",
            "Spread-Leg 1": "0.0229",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    by_id = df.set_index("dissem_id")

    assert by_id.loc["ST_POISON", "pricing_source"] == "ufro_ambiguous"
    for did in ("ST_APR", "ST_MAY", "ST_JUN"):
        assert by_id.loc[did, "pricing_source"] == "ufro_anchored"
        assert 120.0 <= by_id.loc[did, "par_spread_bps"] <= 250.0


def test_hertz_blank_coupon_high_upfront_spread_guard(tmp_path: Path):
    """Blank-coupon Spread-Leg 1 with huge upfront ratio (>12%) must not be accepted as 49 bps."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_04_20.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "THE HERTZ CORPORATION",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "HTZ_BAD_SPR",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-04-20T14:00:00Z",
                "Expiration Date": "2031-06-20T00:00:00Z",
                "Notional amount-Leg 1": "3,000,000",
                "Fixed rate-Leg 1": "",
                "Spread-Leg 1": "0.0049",
                "Spread notation-Leg 1": "3",
                "Other payment amount": "645902.00",
                "Other payment type": "UFRO",
                "Other payment currency": "USD",
                "Notional currency-Leg 1": "USD",
            }
        ]
    ).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path])
    assert df.loc[0, "pricing_source"] != "direct_spread"


def test_export_raw_prints_json_columns_and_order(tmp_path: Path):
    """export_raw_prints_json emits newest-first dictionary-encoded rows with original DTCC CSV columns."""
    from build_data import export_raw_prints_json

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_10.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI Underlier Name": "ACME CORP",
                "Underlier ID-Leg 1": "US001234",
                "Unique Product Identifier": "QZ1234567890",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "OLD_1",
                "Original Dissemination Identifier": "",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2026-12-08T10:00:00Z",
                "Execution Timestamp": "2026-12-08T10:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "5,000,000+",
                "Notional currency-Leg 1": "USD",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.015",
                "Spread notation-Leg 1": "3",
                "Other payment amount": "",
                "Other payment type": "",
                "Other payment currency": "",
            },
            {
                "Underlying Asset Name": "Beta LLC",
                "UPI Underlier Name": "BETA LLC",
                "Underlier ID-Leg 1": "US998877",
                "Unique Product Identifier": "QZ0987654321",
                "UPI FISN": "NA/CDS Corp SN Sub",
                "Dissemination Identifier": "NEW_2",
                "Original Dissemination Identifier": "ORIG_0",
                "Action type": "CORR",
                "Event type": "TRAD",
                "Event timestamp": "2026-12-10T15:30:00Z",
                "Execution Timestamp": "2026-12-10T15:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000+",
                "Notional currency-Leg 1": "USD",
                "Fixed rate-Leg 1": "0.05",
                "Spread-Leg 1": "",
                "Spread notation-Leg 1": "",
                "Other payment amount": "250000.50",
                "Other payment type": "UFRO",
                "Other payment currency": "USD",
            },
        ]
    ).to_csv(csv_path, index=False)

    df = parse_all_cds_csvs([csv_path])
    out_raw = tmp_path / "raw_prints.json"
    payload = export_raw_prints_json(df, out_raw)
    assert out_raw.exists()
    assert payload["meta"]["total_prints"] == 2
    assert payload["meta"]["total_issuers"] == 2

    cols = payload["cols"]
    dicts = payload["dicts"]
    # Newest-first ordering by exec_ts
    assert cols["exec_ts"][0] > cols["exec_ts"][1]
    assert cols["dissem_id"] == ["NEW_2", "OLD_1"]
    assert cols["orig_id"] == ["ORIG_0", ""]
    assert cols["is_capped"] == [1, 1]
    assert cols["is_sub"] == [1, 0]
    assert dicts["report_date"][cols["report_date"][0]] == "2026-12-10"
    assert dicts["notional_raw"][cols["notional_raw"][0]] == "2,000,000+"
    assert dicts["action"][cols["action"][0]] == "CORR"
    assert dicts["upi"][cols["upi"][0]] == "QZ0987654321"
    assert dicts["exp_dt"][cols["exp_dt"][0]] == "2031-12-20"
    assert cols["other_pmt"][0] == 250000.5
    assert dicts["other_pmt_type"][cols["other_pmt_type"][0]] == "UFRO"
    assert dicts["spread_unit"][cols["spread_unit"][1]] == "3"
    assert cols["spread_raw"][1] == 0.015


def test_export_raw_prints_preserves_extra_native_columns(tmp_path: Path):
    """Non-empty extra native CSV columns are preserved as raw__*, always-empty ones are omitted, and legacy archives upgrade."""
    from build_data import export_raw_prints_json

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_10.csv"
    pd.DataFrame(
        [
            {
                "Underlying Asset Name": "Acme Corp",
                "UPI FISN": "NA/CDS Corp SN Sr",
                "Dissemination Identifier": "EX_1",
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Event timestamp": "2026-12-10T12:00:00Z",
                "Execution Timestamp": "2026-12-10T12:00:00Z",
                "Expiration Date": "2031-12-20T00:00:00Z",
                "Notional amount-Leg 1": "2,000,000",
                "Fixed rate-Leg 1": "0.01",
                "Spread-Leg 1": "0.011",
                "Spread notation-Leg 1": "3",
                "Cleared": "N",
                "Platform identifier": "CXRT",
                "Effective Date": "2026-12-10",
                "Always Empty Extra Col": "",
            }
        ]
    ).to_csv(csv_path, index=False)

    df = parse_all_cds_csvs([csv_path])
    assert df.loc[0, "raw__Cleared"] == "N"
    assert df.loc[0, "raw__Platform identifier"] == "CXRT"
    assert df.loc[0, "raw__UPI FISN"] == "NA/CDS Corp SN Sr"

    payload = export_raw_prints_json(df, tmp_path / "raw_prints.json")
    extra_keys = {c["key"] for c in payload["extra_native_cols"]}
    assert "raw__Cleared" in extra_keys
    assert "raw__Platform identifier" in extra_keys
    assert "raw__Effective Date" in extra_keys
    assert "raw__UPI FISN" in extra_keys
    assert "raw__Always Empty Extra Col" not in extra_keys
    assert payload["dicts"]["raw__Platform identifier"][payload["cols"]["raw__Platform identifier"][0]] == "CXRT"

    # Legacy archive upgrade: drop raw__* columns and re-ingest CSV
    legacy = df.drop(columns=[c for c in df.columns if c.startswith("raw__")]).copy()
    upgraded = parse_all_cds_csvs([csv_path], existing_archive=legacy)
    assert upgraded.loc[0, "raw__Cleared"] == "N"
    assert upgraded.loc[0, "raw__Platform identifier"] == "CXRT"


def test_expanded_tenor_bucketing_imm_cutoffs(tmp_path: Path):
    """Half-year-centered IMM cutoffs map 2028-12-20 on 2026-12-14 and 2026-12-21 both to 2Y."""
    pts = pd.Series([0.50, 0.74, 0.75, 1.49, 1.50, 2.00, 2.02, 2.49, 2.50, 3.49, 3.50, 4.49, 4.50, 5.99, 6.00, 8.49, 8.50, 12.00, 12.01])
    expected = ["6M", "6M", "1Y", "1Y", "2Y", "2Y", "2Y", "2Y", "3Y", "3Y", "4Y", "4Y", "5Y", "5Y", "7Y", "7Y", "10Y", "10Y", ">10Y"]
    assert bucket_tenor(pts).tolist() == expected

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_21.csv"
    rows = [
        {
            "Underlying Asset Name": "Roll Test Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "T_14",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-14T15:00:00Z",
            "Expiration Date": "2028-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.010",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Roll Test Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "T_21",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-21T15:00:00Z",
            "Expiration Date": "2028-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.010",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert list(df["tenor_bucket"]) == ["2Y", "2Y"]


def test_lifecycle_hygiene_corr_null_event_and_modi_term_exer_excluded(tmp_path: Path):
    """CORR with null Event Type supersedes prior NEWT; MODI, TERM, and EXER are excluded without wiping NEWT."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_21.csv"
    rows = [
        # NEWT -> superseded by CORR with blank Event type
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H1",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-10T10:00:00Z",
            "Execution Timestamp": "2026-12-10T10:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.010",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H1_CORR",
            "Original Dissemination Identifier": "H1",
            "Action type": "CORR",
            "Event type": "",
            "Event timestamp": "2026-12-10T10:05:00Z",
            "Execution Timestamp": "2026-12-10T10:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0125",
            "Spread notation-Leg 1": "3",
        },
        # NEWT -> later MODI must be excluded WITHOUT deleting H2
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H2",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-11T10:00:00Z",
            "Execution Timestamp": "2026-12-11T10:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.013",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H2_MODI",
            "Original Dissemination Identifier": "H2",
            "Action type": "MODI",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-18T10:00:00Z",
            "Execution Timestamp": "2026-12-11T10:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.045",
            "Spread notation-Leg 1": "3",
        },
        # TERM and EXER excluded
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H3_TERM",
            "Original Dissemination Identifier": "H2",
            "Action type": "TERM",
            "Event type": "TERM",
            "Event timestamp": "2026-12-12T10:00:00Z",
            "Execution Timestamp": "2026-12-12T10:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.050",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H4_EXER",
            "Original Dissemination Identifier": "",
            "Action type": "EXER",
            "Event type": "EXER",
            "Event timestamp": "2026-12-12T11:00:00Z",
            "Execution Timestamp": "2026-12-12T11:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.050",
            "Spread notation-Leg 1": "3",
        },
        # COMP event -> chum_bucket
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H5_COMP",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "COMP",
            "Event timestamp": "2026-12-12T12:00:00Z",
            "Execution Timestamp": "2026-12-12T12:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.050",
            "Spread notation-Leg 1": "3",
        },
        # Corrupted blank-coupon guarded print with no solvable spread -> chum_bucket
        {
            "Underlying Asset Name": "Hygiene Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "H6_CHUM_CORRUPT",
            "Original Dissemination Identifier": "",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Event timestamp": "2026-12-12T13:00:00Z",
            "Execution Timestamp": "2026-12-12T13:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.004",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "1050000",
            "Other payment type": "UFRO",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert set(df["dissem_id"]) == {"H1_CORR", "H2", "H2_MODI", "H3_TERM", "H4_EXER", "H5_COMP", "H6_CHUM_CORRUPT"}
    by_id = df.set_index("dissem_id")
    assert np.isclose(by_id.loc["H1_CORR", "par_spread_bps"], 125.0)
    assert np.isclose(by_id.loc["H2", "par_spread_bps"], 130.0)
    for bid in ("H2_MODI", "H3_TERM", "H4_EXER"):
        assert by_id.loc[bid, "pricing_source"] == "bilateral_action"
    for cid in ("H5_COMP", "H6_CHUM_CORRUPT"):
        assert by_id.loc[cid, "pricing_source"] == "chum_bucket"
        assert pd.isna(by_id.loc[cid, "par_spread_bps"])
    assert df.attrs["excluded_lifecycle_count"] == 1  # only H1 superseded by H1_CORR
    assert df.attrs["bilateral_action_count"] == 3
    assert df.attrs["chum_bucket_count"] == 2

    dash = export_dashboard_json(df, tmp_path / "dash.json", days_back=14, files_processed=1)
    assert dash["meta"]["total_prints"] == 7
    assert dash["cols"]["s"].count(None) == 2
    raw_out = export_raw_prints_json(df, tmp_path / "raw.json")
    assert raw_out["meta"]["total_prints"] == 7


def test_capped_ufro_tiered_classification_and_eur_clip(tmp_path: Path):
    """Tiered capped UFRO: verified $5M exact clip, block outlier, <1.5Y near-coupon, unanchored, and EUR €5M clip."""
    # Check weekend IMM roll: 2026-09-20 is Sunday -> rolls to 2026-09-21 (Mon)
    acc_sun = compute_isda_accrued_pct(
        pd.Series([pd.Timestamp("2026-09-20").date()]),
        np.array([100.0]),
        effective_dates=pd.Series([pd.Timestamp("2026-09-22", tz="UTC")]),
    )
    # 2026-09-22 minus 2026-09-21 = 1 day -> 0.01 * (1/360)
    assert np.isclose(acc_sun[0], 0.01 * (1.0 / 360.0), atol=1e-9)

    exec_dt = pd.Timestamp("2026-12-10T15:00:00Z")
    eff_dt = pd.Timestamp("2026-12-11T00:00:00Z")
    exp_5y = pd.Timestamp("2031-12-20T00:00:00Z")
    exp_1y = pd.Timestamp("2027-12-20T00:00:00Z")
    t_5y = (exp_5y - exec_dt).days / 365.25
    acc_100 = float(compute_isda_accrued_pct(pd.Series([exec_dt.date()]), np.array([100.0]), pd.Series([eff_dt]))[0])
    # Choose upfront clean % exactly on 1/8-pt grid (e.g. 0.04375 = 4.375%) -> ~200 bps
    u_clean = 0.04375
    s_exact = float(solve_par_spread_vec([u_clean], [100.0], [t_5y])[0])
    # Dirty upfront cash for $5M clip = (u_clean - acc_100) * 5M
    pmt_5m = abs(u_clean - acc_100) * 5_000_000.0
    pmt_15m = pmt_5m * 3.0  # $15M multi-clip block reported as 5,000,000+

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_11.csv"
    rows = [
        # Direct 5Y anchor for CapTest Corp
        {
            "Underlying Asset Name": "CapTest Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CAP_ANC",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T14:00:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": f"{s_exact / 10_000.0:.6f}",
            "Spread notation-Leg 1": "3",
        },
        # Exact $5M capped print within anchor band -> ufro_capped_verified + exact_5m_fingerprint=True
        {
            "Underlying Asset Name": "CapTest Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CAP_VER",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:00:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_5m:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Multi-clip $15M blow-up reported as 5,000,000+ -> ufro_capped_block_outlier
        {
            "Underlying Asset Name": "CapTest Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CAP_OUT",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:10:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_15m:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Short-tenor (<1.5Y) near-coupon (<1%) capped print -> low_confidence_capped
        {
            "Underlying Asset Name": "CapTest Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CAP_SHORT",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:20:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": exp_1y.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "5,000,000+",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "25000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Unanchored issuer capped print -> ufro_capped_unanchored
        {
            "Underlying Asset Name": "Mystery Unanchored Inc",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CAP_UNANC",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:30:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_5m:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # EUR issuer with FX-converted cap 4,605,499+ whose UFRO corresponds to institutional €5M clip
        {
            "Underlying Asset Name": "EuroCap AG",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "EUR_ANC",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T14:00:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": f"{s_exact / 10_000.0:.6f}",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "EuroCap AG",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "EUR_VER",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-10T15:40:00Z",
            "Effective Date": "2026-12-11",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "4,605,499+",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_5m:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")

    assert by_id.loc["CAP_VER", "pricing_source"] == "ufro_capped_verified"
    assert bool(by_id.loc["CAP_VER", "exact_5m_fingerprint"]) is True
    assert by_id.loc["CAP_VER", "capped_notional_basis"] == "reported_cap"

    assert by_id.loc["CAP_OUT", "pricing_source"] == "ufro_capped_block_outlier"
    assert by_id.loc["CAP_SHORT", "pricing_source"] == "low_confidence_capped"
    assert by_id.loc["CAP_UNANC", "pricing_source"] == "ufro_capped_unanchored"
    assert bool(by_id.loc["CAP_UNANC", "exact_5m_fingerprint"]) is True

    assert by_id.loc["EUR_VER", "pricing_source"] == "ufro_capped_verified"
    assert by_id.loc["EUR_VER", "capped_notional_basis"] == "eur_5m_clip"

    # Ensure raw export includes exact_5m_fingerprint and capped_notional_basis
    raw_out = export_raw_prints_json(df, tmp_path / "raw_prints.json")
    assert "exact_5m_fingerprint" in raw_out["cols"]
    assert "capped_notional_basis" in raw_out["dicts"]


def test_fx_conversion_jpy_eur_idr_and_unknown_ccy(tmp_path: Path):
    """DTCC $5M-cap-implied FX converts JPY, EUR, and IDR accurately; unknown ccy becomes null."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # JPY capped at 800,000,000+ => implied 1 JPY = 5M / 800M = 0.00625 USD ($5.0M)
        {
            "Underlying Asset Name": "SoftBank Group Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_JPY_CAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "800,000,000+",
            "Notional currency-Leg 1": "JPY",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.05",
            "Spread notation-Leg 1": "3",
        },
        # JPY uncapped 400,000,000 => uses implied 0.00625 => $2.5M
        {
            "Underlying Asset Name": "SoftBank Group Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_JPY_UNCAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:05:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "400,000,000",
            "Notional currency-Leg 1": "JPY",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.05",
            "Spread notation-Leg 1": "3",
        },
        # EUR capped at 4,605,499+ => implied $5.0M
        {
            "Underlying Asset Name": "EuroFx AG",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_EUR_CAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:10:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "4,605,499+",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
        # IDR capped at 90,744,101,633+ => implied $5.0M (never $90.7B!)
        {
            "Underlying Asset Name": "IndoTest Tbk",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_IDR_CAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:15:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "90,744,101,633+",
            "Notional currency-Leg 1": "IDR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.02",
            "Spread notation-Leg 1": "3",
        },
        # GBP uncapped (no capped print) => falls back to spot FX (1.27 => $2.54M)
        {
            "Underlying Asset Name": "BritTest PLC",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_GBP_FB",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:20:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "GBP",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.01",
            "Spread notation-Leg 1": "3",
        },
        # Unknown currency uncapped => notional_usd_m must be None (never treated as USD)
        {
            "Underlying Asset Name": "ExoticTest Co",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "FX_UNK",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:25:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Notional currency-Leg 1": "ZZZ",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs(
        [csv_path],
        ice_priors={},
        fx_rates_to_usd={"USD": 1.0, "GBP": 1.27, "JPY": 0.0064, "EUR": 1.08, "IDR": 0.000062},
    )
    by_id = df.set_index("dissem_id")
    assert np.isclose(by_id.loc["FX_JPY_CAP", "notional_usd"], 5_000_000.0, rtol=1e-4)
    assert np.isclose(by_id.loc["FX_JPY_UNCAP", "notional_usd"], 2_500_000.0, rtol=1e-4)
    assert np.isclose(by_id.loc["FX_EUR_CAP", "notional_usd"], 5_000_000.0, rtol=1e-4)
    assert np.isclose(by_id.loc["FX_IDR_CAP", "notional_usd"], 5_000_000.0, rtol=1e-4)
    assert np.isclose(by_id.loc["FX_GBP_FB", "notional_usd"], 2_540_000.0, rtol=1e-4)
    assert np.isnan(by_id.loc["FX_UNK", "notional_usd"])

    dash = export_dashboard_json(df, tmp_path / "cds_data.json", days_back=7, files_processed=1, fx_meta={"fx_source": "test"})
    assert dash["meta"]["fx_source"] == "test"
    assert "JPY" in dash["meta"]["fx_rates_to_usd"]
    iss_list = dash["issuers"]
    n_col = dash["cols"]["n"]
    i_col = dash["cols"]["i"]
    vol_by_iss = {}
    for ii, nm in zip(i_col, n_col):
        name = iss_list[ii]
        if nm is not None:
            vol_by_iss[name] = vol_by_iss.get(name, 0.0) + nm
    assert np.isclose(vol_by_iss["SoftBank Group Corp"], 7.5, rtol=1e-3)
    assert np.isclose(vol_by_iss["IndoTest Tbk"], 5.0, rtol=1e-3)
    assert "ExoticTest Co" not in vol_by_iss

    raw_out = export_raw_prints_json(df, tmp_path / "raw_prints.json")
    assert "notional_usd_m" in raw_out["cols"]
    d_idx_map = {v: idx for idx, v in enumerate(raw_out["cols"]["dissem_id"])}
    assert np.isclose(raw_out["cols"]["notional_usd_m"][d_idx_map["FX_JPY_UNCAP"]], 2.5, rtol=1e-3)
    assert raw_out["cols"]["notional_usd_m"][d_idx_map["FX_UNK"]] is None
    # Native notional columns remain untouched
    nraw_idx = raw_out["cols"]["notional_raw"][d_idx_map["FX_JPY_UNCAP"]]
    assert raw_out["dicts"]["notional_raw"][nraw_idx] == "400,000,000"


def test_jpy_capped_1b_institutional_clip_recovery(tmp_path: Path):
    """SoftBank-style JPY cap 807,623,970+ resolves cleanly via jpy_1b_clip against ~497 bps anchor."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    trade_dt = pd.Timestamp("2026-12-18T11:00:00Z")
    eff_dt = pd.Timestamp("2026-12-19")
    exp_dt = pd.Timestamp("2029-06-20T00:00:00Z")
    ten_yrs = (exp_dt - trade_dt).days / 365.25
    acc = float(compute_isda_accrued_pct(pd.Series([trade_dt.date()]), np.array([100.0]), pd.Series([eff_dt]))[0])
    # Institutional ¥1B clip at 497 bps par spread
    upf_clean = float(_theoretical_upfront(497.0, 100.0, ten_yrs))
    pmt_1b = (upf_clean - acc) * 1_000_000_000.0

    rows = [
        # Anchor: direct spread at 497 bps in 3Y bucket
        {
            "Underlying Asset Name": "SoftBank Group Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "SB_ANC",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T10:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": exp_dt.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "500,000,000",
            "Notional currency-Leg 1": "JPY",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0497",
            "Spread notation-Leg 1": "3",
        },
        # Capped JPY print masked at 807,623,970+ with UFRO for ¥1B clip
        {
            "Underlying Asset Name": "SoftBank Group Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "SB_1B",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T11:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": exp_dt.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "807,623,970+",
            "Notional currency-Leg 1": "JPY",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_1b:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "JPY",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    assert by_id.loc["SB_1B", "pricing_source"] == "ufro_capped_verified"
    assert by_id.loc["SB_1B", "capped_notional_basis"] == "jpy_1b_clip"
    assert abs(by_id.loc["SB_1B", "par_spread_bps"] - 497.0) < 1.0


def test_cross_currency_ufro_and_usd_notional_floor(tmp_path: Path):
    """Mismatched single-ccy EUR/USD UFRO converts and solves; IDR;USD stays chum; tiny JPY fails $50k floor."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    trade_dt = pd.Timestamp("2026-12-18T14:00:00Z")
    eff_dt = pd.Timestamp("2026-12-19")
    exp_dt = pd.Timestamp("2031-12-20T00:00:00Z")
    ten_yrs = (exp_dt - trade_dt).days / 365.25
    acc = float(compute_isda_accrued_pct(pd.Series([trade_dt.date()]), np.array([100.0]), pd.Series([eff_dt]))[0])
    # 600 bps clean upfront on €2,000,000 notional (unambiguous single root > coupon), paid in USD at 1 EUR = 1.08 USD
    upf_clean = float(_theoretical_upfront(600.0, 100.0, ten_yrs))
    pmt_eur = (upf_clean - acc) * 2_000_000.0
    pmt_usd = pmt_eur * 1.08

    rows = [
        # Single-currency mismatched: EUR notional, USD UFRO
        {
            "Underlying Asset Name": "CrossFx Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XCCY_OK",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": exp_dt.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{pmt_usd:.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Multi-currency string "IDR;USD" must remain rejected as chum_bucket
        {
            "Underlying Asset Name": "MultiPmt Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XCCY_MULTI",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:05:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": exp_dt.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "50,000,000,000",
            "Notional currency-Leg 1": "IDR",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "100000000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "IDR;USD",
        },
        # Tiny 1,000,000 JPY (~$6.4k USD) must fail the $50k USD UFRO floor
        {
            "Underlying Asset Name": "TinyJpy Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "TINY_JPY",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:10:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": exp_dt.strftime("%Y-%m-%dT00:00:00Z"),
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "JPY",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "-50000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "JPY",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs(
        [csv_path],
        ice_priors={},
        fx_rates_to_usd={"USD": 1.0, "EUR": 1.08, "JPY": 0.0064, "IDR": 0.000062},
    )
    by_id = df.set_index("dissem_id")
    assert by_id.loc["XCCY_OK", "pricing_source"] == "ufro_unambiguous"
    assert abs(by_id.loc["XCCY_OK", "par_spread_bps"] - 600.0) < 1.0
    assert by_id.loc["XCCY_MULTI", "pricing_source"] == "chum_bucket"
    assert by_id.loc["TINY_JPY", "pricing_source"] == "chum_bucket"


def test_archive_safe_trs_purge_preserves_secd_nt_hy_cds(tmp_path: Path):
    """Archive-safe TRS filter drops LX/BL loans, local-ccy TRS, and MODI resets while keeping SR SECD NT HY CDS."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # Legacy Xerox/loan 1ST LIEN MODI TRS reset (no UPI FISN) -> purged
        {
            "Underlying Asset Name": "XEROX 1ST LIEN TL",
            "UPI FISN": "",
            "Underlier ID-Leg 1": "LX123456",
            "Dissemination Identifier": "TRS_LX",
            "Action type": "MODI",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Expiration Date": "2030-06-30T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.0135",
            "Spread notation-Leg 1": "3",
        },
        # Local currency sovereign TRS in BRL -> purged
        {
            "Underlying Asset Name": "Brazil Letras do Tesouro Nacional",
            "UPI FISN": "",
            "Dissemination Identifier": "TRS_BRL",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:01:00Z",
            "Expiration Date": "2028-01-01T00:00:00Z",
            "Notional amount-Leg 1": "25,000,000",
            "Notional currency-Leg 1": "BRL",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.0075",
            "Spread notation-Leg 1": "3",
        },
        # Legitimate HY CDS whose ISDA Ref Obl is SR SECD NT 144A -> MUST BE KEPT
        {
            "Underlying Asset Name": "American Airlines Group Inc.",
            "UPI Underlier Name": "SR SECD NT 144A",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "AAL_KEEP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:02:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "12000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert set(df["dissem_id"]) == {"AAL_KEEP"}
    assert df.attrs["excluded_trs_count"] == 2


def test_semicolon_ufro_uwin_extraction_and_ambiguous_rejection(tmp_path: Path):
    """Single-UFRO UFRO;UWIN is extracted cleanly with provenance; UFRO;UFRO remains chum_bucket."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        {
            "Underlying Asset Name": "LANXESS AKTIENGESELLSCHAFT",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "SEMI_OK",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-11-25T16:32:55Z",
            "Effective Date": "2026-11-26",
            "Expiration Date": "2030-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "141157.58;55189.38",
            "Other payment type": "UFRO;UWIN",
            "Other payment currency": "EUR;EUR",
        },
        {
            "Underlying Asset Name": "Radiate Holdco LLC",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "SEMI_AMBIG",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T16:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "24109.52;617.98",
            "Other payment type": "UFRO;UFRO",
            "Other payment currency": "USD;USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    ok = by_id.loc["SEMI_OK"]
    assert ok["pricing_source"] != "chum_bucket"
    assert np.isfinite(ok["par_spread_bps"]) and ok["par_spread_bps"] > 100.0
    assert "raw__Other payment (Original Multi-Leg)" in df.columns
    assert "UFRO;UWIN" in str(ok["raw__Other payment (Original Multi-Leg)"])
    assert by_id.loc["SEMI_AMBIG", "pricing_source"] == "chum_bucket"


def test_distressed_xerox_solver_and_traceability_roundtrip(tmp_path: Path):
    """Distressed Xerox 65-91% UFRO solves consistently across 100/500bp, blank-coupon 0.0091, and capped $5M+."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_04.csv"
    rows = [
        # 5Y 100bp clean ~89.2%
        {
            "Underlying Asset Name": "XEROX CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XRX_100",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T15:00:00Z",
            "Effective Date": "2026-12-05",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "1780000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 5Y 500bp clean ~86.3%
        {
            "Underlying Asset Name": "XEROX CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XRX_500",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T15:10:00Z",
            "Effective Date": "2026-12-05",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "1722000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Real blank-coupon 0.0091 = 91 pts upfront on $2M 3Y (Dec 4 -> Dec 5 eff, 76d from Sep 21 -> acc100=0.2111%)
        # $1,815,833 / $2,000,000 = 0.9079165 -> 0.91 - 0.002111 = 0.907889 (err100 ~ 0.00003!)
        {
            "Underlying Asset Name": "Xerox Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XRX_BLANK91",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T13:34:33Z",
            "Effective Date": "2026-12-05",
            "Expiration Date": "2029-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.0091",
            "Spread notation-Leg 1": "3",
            "Other payment amount": "1815833.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Capped $5M+ Xerox print at ~86% upfront anchored by >5,000 bps uncapped pool
        {
            "Underlying Asset Name": "XEROX CORPORATION",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "XRX_CAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-04T15:20:00Z",
            "Effective Date": "2026-12-05",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000+",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "4305000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")

    for rid in ("XRX_100", "XRX_500", "XRX_BLANK91", "XRX_CAP"):
        r = by_id.loc[rid]
        assert np.isfinite(r["par_spread_bps"]) and r["par_spread_bps"] > 5000.0
        assert np.isfinite(r["clean_puf_pct"]) and r["clean_puf_pct"] >= 80.0
        assert np.isfinite(r["effective_recovery"]) and r["effective_recovery"] < 0.20

    # Same issuer+seniority quoting recovery eliminates cross-coupon sawtoothing
    assert by_id.loc["XRX_100", "effective_recovery"] == by_id.loc["XRX_500", "effective_recovery"]
    # Blank-coupon 0.0091 inferred 100 bps coupon while keeping native coupon_bps NaN
    assert pd.isna(by_id.loc["XRX_BLANK91", "coupon_bps"])
    assert by_id.loc["XRX_BLANK91", "effective_coupon_bps"] == 100.0
    assert bool(by_id.loc["XRX_BLANK91", "coupon_inferred"]) is True
    # Capped $5M+ print verified by >5,000 bps distressed anchor pool
    assert by_id.loc["XRX_CAP", "pricing_source"] == "ufro_capped_verified"

    # Deterministic local regeneration check from (clean_puf_pct, effective_coupon_bps, tenor_yrs, effective_recovery)
    regen = solve_par_spread_vec(
        by_id["clean_puf_pct"].to_numpy(dtype=float) / 100.0,
        by_id["effective_coupon_bps"].to_numpy(dtype=float),
        by_id["tenor_yrs"].to_numpy(dtype=float),
        r=0.042,
        recovery=by_id["effective_recovery"].to_numpy(dtype=float),
    )
    assert np.allclose(regen, by_id["par_spread_bps"].to_numpy(dtype=float), atol=0.05)

    dash = export_dashboard_json(df, tmp_path / "dash.json", days_back=14, files_processed=1)
    raw = export_raw_prints_json(df, tmp_path / "raw.json")
    assert all(k in dash["cols"] for k in ("puf", "er", "ec"))
    assert all(k in raw["cols"] for k in ("clean_puf_pct", "effective_recovery", "effective_coupon_bps", "coupon_inferred"))


def test_subordinated_recovery_priced_nova_and_lifecycle_unpriced(tmp_path: Path):
    """is_sub solves at R=0.20; priced NOVA solves isolated from anchors; benign unpriced rows become lifecycle_unpriced."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # Subordinated 5Y print at 40% clean upfront with 500bp coupon -> R=0.20
        {
            "Underlying Asset Name": "Barclays Bank PLC",
            "UPI FISN": "NA/CDS Corp SN Sub",
            "Dissemination Identifier": "SUB_20",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "800000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Priced NOVA with non-zero UFRO -> solves via UFRO (not chum_bucket)
        {
            "Underlying Asset Name": "Acme Novation Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "NOVA_PRICED",
            "Action type": "NEWT",
            "Event type": "NOVA",
            "Execution Timestamp": "2026-12-18T14:05:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "-25000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # Unpriced NOVA -> lifecycle_unpriced
        {
            "Underlying Asset Name": "Acme Novation Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "NOVA_ZERO",
            "Action type": "NEWT",
            "Event type": "NOVA",
            "Execution Timestamp": "2026-12-18T14:10:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "",
            "Other payment type": "",
        },
        # Dummy $5 notional row -> lifecycle_unpriced
        {
            "Underlying Asset Name": "Dollar Tree, Inc.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "DUMMY_5",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:15:00Z",
            "Expiration Date": "2027-05-31T00:00:00Z",
            "Notional amount-Leg 1": "5",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "",
            "Other payment amount": "0",
            "Other payment type": "UFRO",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    assert by_id.loc["SUB_20", "effective_recovery"] == 0.20
    assert np.isfinite(by_id.loc["SUB_20", "par_spread_bps"])
    assert by_id.loc["NOVA_PRICED", "pricing_source"] == "ufro_signed"
    assert np.isfinite(by_id.loc["NOVA_PRICED", "par_spread_bps"])
    assert by_id.loc["NOVA_ZERO", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["NOVA_ZERO", "flag_subflags"] == "unpriced:nova;unpriced:blank_std_cpn"
    assert by_id.loc["DUMMY_5", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["DUMMY_5", "flag_subflags"] == "unpriced:tiny_notional;unpriced:zero_fee"
    assert by_id.loc["SUB_20", "flag_subflags"] == ""
    assert by_id.loc["NOVA_PRICED", "flag_subflags"] == ""


def test_flag_subflags_and_json_export(tmp_path: Path):
    """All 5 lifecycle_unpriced scenarios, all 4 bilateral sub-types, chum_bucket, and JSON exports."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # 1. Clean priced print -> flag_subflags == ""
        {
            "Underlying Asset Name": "Clean Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CLEAN_1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "-25000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 2. unpriced:nova
        {
            "Underlying Asset Name": "Nova Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_NOVA",
            "Action type": "NEWT",
            "Event type": "NOVA",
            "Execution Timestamp": "2026-12-18T14:01:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "",
            "Other payment type": "",
        },
        # 3. unpriced:tiny_notional (non-zero pmt so only tiny_notional triggers)
        {
            "Underlying Asset Name": "Tiny Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_TINY",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:02:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "5",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "2",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 4. unpriced:zero_fee
        {
            "Underlying Asset Name": "Zero Fee Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_ZERO",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:03:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "0",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 5. unpriced:expired (non-IMM blank cpn wouldn't trigger blank_std_cpn)
        {
            "Underlying Asset Name": "Expired Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_EXP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:04:00Z",
            "Event timestamp": "2026-12-18T14:04:00Z",
            "Expiration Date": "2026-12-01T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "",
            "Other payment amount": "",
            "Other payment type": "",
        },
        # 6. unpriced:blank_std_cpn
        {
            "Underlying Asset Name": "Blank Fee Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_BLANK",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:05:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "3,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "",
            "Other payment type": "",
        },
        # 7. Multi-match: unpriced:tiny_notional;unpriced:zero_fee
        {
            "Underlying Asset Name": "Multi Unp Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "UNP_MULTI",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:06:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "0",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # 8. Bilateral sub-types: MODI, TERM (action), EXER (event_type), REVI (action)
        {
            "Underlying Asset Name": "Bilat Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "BIL_MODI",
            "Action type": "MODI",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:07:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
        {
            "Underlying Asset Name": "Bilat Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "BIL_TERM",
            "Action type": "TERM",
            "Event type": "ETRM",
            "Execution Timestamp": "2026-12-18T14:08:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
        {
            "Underlying Asset Name": "Bilat Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "BIL_EXER",
            "Action type": "NEWT",
            "Event type": "EXER",
            "Execution Timestamp": "2026-12-18T14:09:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
        {
            "Underlying Asset Name": "Bilat Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "BIL_REVI",
            "Action type": "REVI",
            "Event type": "",
            "Execution Timestamp": "2026-12-18T14:10:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
        # 9. Chum bucket (COMP event) -> flag_subflags == ""
        {
            "Underlying Asset Name": "Chum Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "CHUM_COMP",
            "Action type": "NEWT",
            "Event type": "COMP",
            "Execution Timestamp": "2026-12-18T14:11:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")

    assert by_id.loc["CLEAN_1", "flag_subflags"] == ""
    assert by_id.loc["UNP_NOVA", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_NOVA", "flag_subflags"] == "unpriced:nova;unpriced:blank_std_cpn"
    assert by_id.loc["UNP_TINY", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_TINY", "flag_subflags"] == "unpriced:tiny_notional"
    assert by_id.loc["UNP_ZERO", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_ZERO", "flag_subflags"] == "unpriced:zero_fee"
    assert by_id.loc["UNP_EXP", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_EXP", "flag_subflags"] == "unpriced:expired"
    assert by_id.loc["UNP_BLANK", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_BLANK", "flag_subflags"] == "unpriced:blank_std_cpn"
    assert by_id.loc["UNP_MULTI", "pricing_source"] == "lifecycle_unpriced"
    assert by_id.loc["UNP_MULTI", "flag_subflags"] == "unpriced:tiny_notional;unpriced:zero_fee"
    assert by_id.loc["BIL_MODI", "flag_subflags"] == "bilateral:modi"
    assert by_id.loc["BIL_TERM", "flag_subflags"] == "bilateral:term"
    assert by_id.loc["BIL_EXER", "flag_subflags"] == "bilateral:exer"
    assert by_id.loc["BIL_REVI", "flag_subflags"] == "bilateral:revi"
    assert by_id.loc["CHUM_COMP", "pricing_source"] == "chum_bucket"
    assert by_id.loc["CHUM_COMP", "flag_subflags"] == "chum:comp"

    dash_path = tmp_path / "cds_data.json"
    raw_path = tmp_path / "raw_prints.json"
    dash = export_dashboard_json(df, out_json=dash_path, days_back=14, files_processed=1)
    raw = export_raw_prints_json(df, out_json=raw_path)

    assert "flag_subflag_labels" in dash["meta"]
    assert "unpriced:nova" in dash["meta"]["flag_subflag_labels"]
    assert "bilateral:modi" in dash["meta"]["flag_subflag_labels"]
    assert "subflags" in dash and "sf" in dash["cols"]
    assert len(dash["cols"]["sf"]) == dash["meta"]["total_prints"]
    dash_sfs = {dash["subflags"][i] for i in dash["cols"]["sf"]}
    assert "unpriced:tiny_notional;unpriced:zero_fee" in dash_sfs
    assert "unpriced:expired" in dash_sfs

    assert "flag_subflag_labels" in raw["meta"]
    assert "flag_subflags" in raw["dicts"] and "flag_subflags" in raw["cols"]
    assert len(raw["cols"]["flag_subflags"]) == raw["meta"]["total_prints"]
    raw_by_id = {
        raw["cols"]["dissem_id"][i]: raw["dicts"]["flag_subflags"][raw["cols"]["flag_subflags"][i]]
        for i in range(raw["meta"]["total_prints"])
    }
    assert raw_by_id["UNP_MULTI"] == "unpriced:tiny_notional;unpriced:zero_fee"
    assert raw_by_id["BIL_EXER"] == "bilateral:exer"
    assert raw_by_id["CLEAN_1"] == ""
    assert raw_by_id["CHUM_COMP"] == "chum:comp"


def test_ice_timeseries_priors_parquet_merge_and_regime_shift(tmp_path: Path):
    """Multi-date ICE archive matches each DTCC print to its nearest clearing date within +-45 days."""
    from build_data import load_ice_eod_priors

    ice_dir = tmp_path / "ice_csvs"
    ice_dir.mkdir()
    ice_arch = tmp_path / "ice_settlements_archive.parquet"

    # June 2026: tight IG regime (~85 bps on 100bp coupon -> eod_price ~100.7)
    jun_df = pd.DataFrame(
        [
            {
                "clearing_date": "2026-06-15",
                "name": "Regime Shift Corp",
                "instrument_name": "RSC.SNRFOR.USD.XR14.100.2031-06-20",
                "eod_price": 100.65,
                "ticker": "RSC",
                "seniority": "SNRFOR",
                "currency": "USD",
                "doc_clause": "XR14",
                "coupon_bps": 100.0,
                "maturity_date": "2031-06-20",
            },
            {
                # Duplicate row with older price -> superseded by keep="last" CSV below if same key
                "clearing_date": "2026-12-15",
                "name": "Regime Shift Corp",
                "instrument_name": "RSC.SNRFOR.USD.XR14.100.2031-12-20",
                "eod_price": 99.0,
                "ticker": "RSC",
                "seniority": "SNRFOR",
                "currency": "USD",
                "doc_clause": "XR14",
                "coupon_bps": 100.0,
                "maturity_date": "2031-12-20",
            },
        ]
    )
    jun_df.to_parquet(ice_arch, index=False)

    # December 2026 CSV: wide HY regime (500bp coupon at ~103.5 -> ~415 bps) overrides duplicate above
    dec_csv = ice_dir / "icc_single_names_2026-12-15.csv"
    pd.DataFrame(
        [
            {
                "clearing_date": "2026-12-15",
                "name": "Regime Shift Corp",
                "instrument_name": "RSC.SNRFOR.USD.XR14.100.2031-12-20",
                "eod_price": 87.50,
                "ticker": "RSC",
                "seniority": "SNRFOR",
                "currency": "USD",
                "doc_clause": "XR14",
                "coupon_bps": 100.0,
                "maturity_date": "2031-12-20",
            },
            {
                "clearing_date": "2026-12-15",
                "name": "Regime Shift Corp",
                "instrument_name": "RSC.SNRFOR.USD.XR14.500.2031-12-20",
                "eod_price": 103.50,
                "ticker": "RSC",
                "seniority": "SNRFOR",
                "currency": "USD",
                "doc_clause": "XR14",
                "coupon_bps": 500.0,
                "maturity_date": "2031-12-20",
            },
        ]
    ).to_csv(dec_csv, index=False)

    priors = load_ice_eod_priors(ice_dir=ice_dir, ice_archive_parquet=ice_arch)
    key = ("REGIME SHIFT", False)
    assert key in priors
    ts_arr, s_arr, t_arr = priors[key]
    assert isinstance(ts_arr, np.ndarray) and len(ts_arr) == 2
    assert ts_arr[0] < ts_arr[1]
    # June spread is tight (< 100 bps); December spread is wide (> 350 bps)
    assert s_arr[0] < 100.0
    assert s_arr[1] > 350.0

    # Build 3 unsigned dual-branch 500bp UFRO prints on Regime Shift Corp:
    # - June 2026 -> anchors to tight June branch (~85 bps)
    # - September 2026 (>45d from both June 15 and Dec 15) -> ufro_ambiguous
    # - December 2026 -> anchors to wide December branch (~415 bps)
    dtcc_csv = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ICE_JUN",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-06-18T15:00:00Z",
            "Effective Date": "2026-06-19",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "300000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ICE_GAP",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-09-15T15:00:00Z",
            "Effective Date": "2026-09-16",
            "Expiration Date": "2031-06-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "300000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        {
            "Underlying Asset Name": "Regime Shift Corp",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "ICE_DEC",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T15:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "70000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(dtcc_csv, index=False)
    df = parse_all_cds_csvs([dtcc_csv], ice_priors=priors, ice_archive_parquet=ice_arch)
    by_id = df.set_index("dissem_id")

    assert by_id.loc["ICE_JUN", "pricing_source"] == "ufro_anchored"
    assert by_id.loc["ICE_JUN", "par_spread_bps"] < 200.0
    assert by_id.loc["ICE_GAP", "pricing_source"] == "ufro_ambiguous"
    assert by_id.loc["ICE_DEC", "pricing_source"] == "ufro_anchored"
    assert by_id.loc["ICE_DEC", "par_spread_bps"] > 350.0


def test_fetch_ice_settlements_archive_update_and_soft_fail(tmp_path: Path, monkeypatch):
    """fetch_ice_settlements merges seed CSV + new rows atomically and exits 0 under --soft-fail."""
    import fetch_ice_settlements as fis

    seed_dir = tmp_path / "seed"
    out_dir = tmp_path / "out"
    arch_path = tmp_path / "archive" / "ice_settlements_archive.parquet"
    seed_dir.mkdir()

    # Existing seed CSV with 2026-12-21
    pd.DataFrame(
        [
            {
                "clearing_date": "2026-12-21",
                "name": "Acme Corp",
                "instrument_name": "ACME.SNRFOR.USD.XR14.100.2031-12-20",
                "eod_price": 100.5,
                "ticker": "ACME",
                "seniority": "SNRFOR",
                "currency": "USD",
                "doc_clause": "XR14",
                "coupon_bps": 100,
                "maturity_date": "2031-12-20",
            }
        ]
    ).to_csv(seed_dir / "icc_single_names_2026-12-21.csv", index=False)

    fake_records = [
        {
            "clearingDate": "2026-12-26",
            "name": "Acme Corp",
            "instrumentName": "ACME.SNRFOR.USD.XR14.100.2031-12-20",
            "eodPrice": 100.25,
        }
    ]
    assert fis._resolve_snapshot_tag(fake_records, None) == "2026-12-26"

    monkeypatch.setattr(fis, "fetch_records", lambda timeout=30: fake_records)
    rc = fis.main(
        [
            "--out-dir", str(out_dir),
            "--seed-dir", str(seed_dir),
            "--archive-parquet", str(arch_path),
        ]
    )
    assert rc == 0
    assert (out_dir / "icc_single_names_2026-12-26.csv").exists()
    assert arch_path.exists()
    arch_df = pd.read_parquet(arch_path)
    assert len(arch_df) == 2
    assert set(arch_df["clearing_date"]) == {"2026-12-21", "2026-12-26"}

    # Re-running with the same record must deduplicate cleanly
    rc2 = fis.main(
        [
            "--out-dir", str(out_dir),
            "--seed-dir", str(seed_dir),
            "--archive-parquet", str(arch_path),
        ]
    )
    assert rc2 == 0
    assert len(pd.read_parquet(arch_path)) == 2

    # Soft-fail returns 0 on network error
    def _boom(timeout=30):
        raise RuntimeError("Simulated ICE outage")

    monkeypatch.setattr(fis, "fetch_records", _boom)
    rc3 = fis.main(
        [
            "--out-dir", str(out_dir),
            "--seed-dir", str(seed_dir),
            "--archive-parquet", str(arch_path),
            "--soft-fail",
        ]
    )
    assert rc3 == 0


def test_entity_cleaning_coupon_bonds_html_entities_and_ordinals(tmp_path: Path):
    """HTML entities unescape, ordinals like 1st Data survive, and coupon-prefixed bonds are rescued via RED6."""
    from build_data import _clean_entity_string

    assert _clean_entity_string("AT&amp;T Inc.") == "AT&T Inc"
    assert _clean_entity_string("1st Data Corp") == "1st Data Corp"
    assert _clean_entity_string("1ST LIEN TERM LOAN") is None
    assert _clean_entity_string("0,571%20-170327 EMTN") is None
    assert _clean_entity_string("4 1/2 % NOTES REG S") is None
    assert _clean_entity_string("4.25% GILT 07/06/2032 GBP0.01") is None
    assert _clean_entity_string("5 % Obl.Lineaires 2004-28.03.35 OLO 44 Unitary") is None

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        {
            "Underlying Asset Name": "Renault SA",
            "UPI Underlier Name": "Renault SA",
            "Underlier ID-Leg 1": "7CECE9",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN_OK",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.012",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "",
            "UPI Underlier Name": "0,571%20-170327 EMTN",
            "Underlier ID-Leg 1": "7CECE9SN1",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN_RESCUED",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:05:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0125",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert set(df["dissem_id"]) == {"REN_OK", "REN_RESCUED"}
    assert set(df["issuer"]) == {"Renault SA"}


def test_issuer_taxonomy_coverage_and_js_parity():
    """Verify data/issuer_taxonomy.json classifications, 100% ICE coverage, and app.js parity."""
    import issuer_taxonomy as itax

    repo_root = Path(__file__).resolve().parents[1]
    reg = itax.load_taxonomy_registry(force_reload=True)
    assert len(reg["themes"]) >= 20
    assert len(reg["subsectors"]) >= 40

    checks = {
        "Xerox Corp": ("office_print", "office_print", 0.20, 0.40),
        "AVGO": ("semiconductors", "semiconductors", 0.38, 0.40),
        "Amern Airls Group Inc": ("airlines_travel", "airlines", 0.24, 0.40),
        "COCACOLA CO": ("retail_consumer", "consumer_staples_food_bev", 0.42, 0.40),
        "Macy's, Inc.": ("retail_consumer", "specialty_dept_retail", 0.25, 0.40),
        "Cloud Software Group, LLC": ("tech_software", "enterprise_software", 0.20, 0.40),
        "ARROW ELECTRS INC": ("tech_software", "it_hardware_ems", 0.40, 0.40),
        "Argentine Rep": ("sovereign", "sovereign_em", 0.25, 0.25),
        "Rep Turkey": ("sovereign", "sovereign_em", 0.25, 0.25),
        "Fed Rep Germany": ("sovereign", "sovereign_dm", 0.40, 0.40),
        "Barclays Bank PLC (Sub)": ("financials", "banks_brokers", 0.20, 0.20),
    }
    for name, (exp_theme, exp_sub, exp_rec, exp_quote_r) in checks.items():
        info = itax.classify_issuer(name, registry=reg)
        assert info["theme_key"] == exp_theme, f"{name}: theme {info['theme_key']} != {exp_theme}"
        assert info["subsector_key"] == exp_sub, f"{name}: sub {info['subsector_key']} != {exp_sub}"
        assert np.isclose(info["recovery"], exp_rec), f"{name}: rec {info['recovery']} != {exp_rec}"
        assert np.isclose(info["quoting_recovery"], exp_quote_r), f"{name}: qrec {info['quoting_recovery']} != {exp_quote_r}"

    # Verify < 3% corporate_other on ICE Clear Credit snapshot
    ice_path = repo_root / "data" / "ice_settlements" / "icc_single_names_2026-12-22.json"
    ice_names = sorted({r["name"] for r in json.loads(ice_path.read_text(encoding="utf-8"))["records"] if r.get("name")})
    unclassified = [nm for nm in ice_names if itax.classify_issuer(nm, registry=reg)["subsector_key"] == "corporate_other"]
    assert len(unclassified) / len(ice_names) < 0.03, f"Unclassified ICE ({len(unclassified)}): {unclassified[:20]}"

    # Verify every theme_key and subsector_key in data/issuer_taxonomy.json exists in site/app.js
    app_js = (repo_root / "site" / "app.js").read_text(encoding="utf-8")
    for t in reg["themes"]:
        assert f'key: "{t["key"]}"' in app_js, f"Missing theme key {t['key']} in site/app.js"
    for s in reg["subsectors"]:
        if s["key"] != "corporate_other":
            assert f'key: "{s["key"]}"' in app_js, f"Missing subsector key {s['key']} in site/app.js"


def test_em_sovereign_25pct_quoting_recovery_and_ig_distressed_guard(tmp_path: Path):
    """EM sovereign solves at ISDA R=0.25, DM sov/corp at 0.40, and IG names resist single UFRO outliers."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # EM Sovereign (Rep Turkey) 5Y 100bp & 500bp at 300 bps true spread using R=0.25
        {
            "Underlying Asset Name": "Republic of Turkey",
            "UPI FISN": "NA/CDS Sov SN Sr",
            "Dissemination Identifier": "TR_100",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{2_000_000.0 * _theoretical_upfront(300.0, 100.0, 5.0, recovery=0.25):.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # DM Sovereign (France) 5Y 100bp at 40 bps using R=0.40
        {
            "Underlying Asset Name": "French Republic",
            "UPI FISN": "NA/CDS Sov SN Sr",
            "Dissemination Identifier": "FR_100",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:05:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": f"{2_000_000.0 * _theoretical_upfront(40.0, 100.0, 5.0, recovery=0.40):.2f}",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        # IG Corporate (Stellantis) with direct spread 120 bps + one huge anomalous 500bp UFRO (86.5%)
        # Must keep base quoting recovery 0.40 (NOT slashed to 0.08!)
        {
            "Underlying Asset Name": "Stellantis N.V.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "STLA_DIR",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:10:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.012",
            "Spread notation-Leg 1": "3",
        },
        {
            "Underlying Asset Name": "Stellantis N.V.",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "STLA_NOISE",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:11:00Z",
            "Effective Date": "2026-12-19",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "1,000,000",
            "Notional currency-Leg 1": "EUR",
            "Fixed rate-Leg 1": "0.05",
            "Other payment amount": "865000.00",
            "Other payment type": "UFRO",
            "Other payment currency": "EUR",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")

    assert np.isclose(by_id.loc["TR_100", "effective_recovery"], 0.25)
    assert np.isclose(by_id.loc["FR_100", "effective_recovery"], 0.40)
    # Stellantis outlier must NOT overwrite recovery to <0.40 when direct spread is 120 bps
    if np.isfinite(by_id.loc["STLA_NOISE", "effective_recovery"]):
        assert np.isclose(by_id.loc["STLA_NOISE", "effective_recovery"], 0.40)

    out_json = tmp_path / "cds_data.json"
    payload = export_dashboard_json(df, out_json=out_json, days_back=14, files_processed=1)
    assert "taxonomy" in payload["meta"]
    assert "issuer_taxonomy" in payload
    it = payload["issuer_taxonomy"]
    n_iss = len(payload["issuers"])
    assert len(it["sub"]) == n_iss
    assert len(it["rec"]) == n_iss
    assert len(it["sic"]) == n_iss
    assert len(it["ek"]) == n_iss


def test_ice_reference_map_loader():
    """Verify ICE Clear Credit reference map lookups and exclusion of placeholder SRO IDs."""
    from build_ice_reference_map import load_ice_reference_map

    ice_ref = load_ice_reference_map()
    assert ice_ref["red6"]["7CEFDA"] == "RENAULT"
    assert ice_ref["isin"]["FR0014000NZ4"] == "RENAULT"
    assert ice_ref["red6"]["27C85T"] == "Dominican Republic"
    assert ice_ref["red6"]["7I343A"] == "People's Republic of China"
    assert "XSSNRREFOBL0" not in ice_ref["isin"]
    assert "XSLACREFOBL0" not in ice_ref["isin"]
    assert "XSSUBREFOBL0" not in ice_ref["isin"]


def test_renault_emtn_multi_pass_resolution(tmp_path: Path):
    """All four Renault EMTN representations merge into RENAULT (auto_oems)."""
    from issuer_taxonomy import classify_issuer

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # 1. Resolved via 9-char RED pair code 7CEFDASN1 -> 7CEFDA -> RENAULT
        {
            "Underlying Asset Name": "",
            "UPI Underlier Name": "1,125%19-041027 EMTN",
            "Underlier ID-Leg 1": "7CEFDASN1",
            "Unique Product Identifier": "QZVFK6LRZNP0",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN1",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:00:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
        # 2. Resolved via ISIN FR0013451416
        {
            "Underlying Asset Name": "FR0013451416",
            "UPI Underlier Name": "1,125%19-041027 EMTN",
            "Underlier ID-Leg 1": "FR0013451416",
            "Unique Product Identifier": "QZVFK6LRZNP0",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN2",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:01:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
        # 3. Blank underlier_id rescued via shared UPI code
        {
            "Underlying Asset Name": "",
            "UPI Underlier Name": "1,125%19-041027 EMTN",
            "Underlier ID-Leg 1": "",
            "Unique Product Identifier": "QZVFK6LRZNP0",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN3",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:02:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
        # 4. Blank underlier_id + different UPI rescued via unanimous specific bond title
        {
            "Underlying Asset Name": "",
            "UPI Underlier Name": "1,125%19-041027 EMTN",
            "Underlier ID-Leg 1": "",
            "Unique Product Identifier": "QZCFWWGTFM58",
            "UPI FISN": "NA/CDS Corp SN Sr",
            "Dissemination Identifier": "REN4",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-18T14:03:00Z",
            "Expiration Date": "2031-12-20T00:00:00Z",
            "Notional amount-Leg 1": "2,000,000",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.015",
            "Spread notation-Leg 1": "3",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert set(df["dissem_id"]) == {"REN1", "REN2", "REN3", "REN4"}
    assert set(df["issuer"]) == {"RENAULT"}
    assert classify_issuer("RENAULT")["subsector_key"] == "auto_oems"


def test_multi_sovereign_global_bd_and_spinoff_and_ticker_resolution(tmp_path: Path):
    """Test US$ GLOBAL BD splitting, ticker preference, spinoff protection, sovereign bonds, and archive self-healing."""
    from build_data import process_cds_dataframe
    from issuer_taxonomy import classify_issuer

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    base = {
        "UPI FISN": "NA/CDS Sov SN Sr",
        "Action type": "NEWT",
        "Event type": "TRAD",
        "Execution Timestamp": "2026-12-18T14:00:00Z",
        "Expiration Date": "2031-12-20T00:00:00Z",
        "Notional amount-Leg 1": "2,000,000",
        "Fixed rate-Leg 1": "0.01",
        "Spread-Leg 1": "0.012",
        "Spread notation-Leg 1": "3",
    }
    rows = [
        # US$ GLOBAL BD multi-sovereign splitting
        {**base, "Dissemination Identifier": "GB1", "UPI Underlier Name": "US$ GLOBAL BD", "Underlier ID-Leg 1": "6FHABI"},
        {**base, "Dissemination Identifier": "GB2", "UPI Underlier Name": "US$ GLOBAL BD", "Underlier ID-Leg 1": "6EA256"},
        {**base, "Dissemination Identifier": "GB3", "UPI Underlier Name": "US$ GLOBAL BD", "Underlier ID-Leg 1": "1AE857"},
        # asset_name == underlier_id ticker preference
        {**base, "Dissemination Identifier": "TK1", "Underlying Asset Name": "AVIVALN", "UPI Underlier Name": "AVIVA PLC", "Underlier ID-Leg 1": "AVIVALN", "UPI FISN": "NA/CDS Corp SN Sr"},
        {**base, "Dissemination Identifier": "TK2", "Underlying Asset Name": "ALIGROUP", "UPI Underlier Name": "Alibaba Group Holding Limited", "Underlier ID-Leg 1": "ALIGROUP", "UPI FISN": "NA/CDS Corp SN Sr"},
        {**base, "Dissemination Identifier": "TK3", "Underlying Asset Name": "XSNOSROSNRL00", "UPI Underlier Name": "MUENCH.RUECKV.UANL.ALV", "Underlier ID-Leg 1": "XSNOSROSNRL00", "UPI FISN": "NA/CDS Corp SN Sr"},
        # Spinoff protection: clean asset_name kept despite legacy ISIN
        {**base, "Dissemination Identifier": "SP1", "Underlying Asset Name": "Discovery Global Holdings;Inc.", "UPI Underlier Name": "SR NT", "Underlier ID-Leg 1": "US55903VBC63", "UPI FISN": "NA/CDS Corp SN Sr"},
        # Sovereign bond instrument fallbacks
        {**base, "Dissemination Identifier": "SV1", "UPI Underlier Name": "0,00PCT22-25052032 OAT", "Underlier ID-Leg 1": "FR0014007L00"},
        {**base, "Dissemination Identifier": "SV2", "UPI Underlier Name": "4.375% CONV GILT 31/01/40 GBP0.03 (WI)", "Underlier ID-Leg 1": ""},
        {**base, "Dissemination Identifier": "SV3", "UPI Underlier Name": "2 pct DSL per 15 januari 2054", "Underlier ID-Leg 1": ""},
        {**base, "Dissemination Identifier": "SV4", "UPI Underlier Name": "15.45% FGN JUN 2038", "Underlier ID-Leg 1": ""},
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")["issuer"].to_dict()

    assert by_id["GB1"] == "Republic of Panama"
    assert by_id["GB2"] == "Sultanate of Oman"
    assert by_id["GB3"] == "Republic of Colombia"
    assert by_id["TK1"] == "AVIVA PLC"
    assert by_id["TK2"] == "Alibaba Group Holding Limited"
    assert "XSNOSROSNRL00" not in by_id.values()
    assert by_id["SP1"] == "Discovery Global Holdings, Inc"
    assert by_id["SV1"] == "French Republic"
    assert by_id["SV2"] == "United Kingdom of Great Britain and Northern Ireland"
    assert by_id["SV3"] == "Kingdom of the Netherlands"
    assert by_id["SV4"] == "Federal Republic of Nigeria"

    # Archive self-healing: stale garbage _prev_issuer re-resolves cleanly via RED9
    arch = pd.DataFrame(
        [
            {
                "asset_name": None,
                "upi_underlier": "1,125%19-041027 EMTN",
                "underlier_id": "7CEFDASN1",
                "ref_entity": None,
                "product_name": None,
                "is_sub": False,
                "dissem_id": "ARCH_REN",
                "orig_id": None,
                "action": "NEWT",
                "event_type": "TRAD",
                "event_ts": "2026-12-10T14:00:00Z",
                "exec_ts": "2026-12-10T14:00:00Z",
                "exp_dt": "2031-12-20T00:00:00Z",
                "eff_dt": "2026-12-11T00:00:00Z",
                "notional_raw": "2,000,000",
                "notional_ccy": "EUR",
                "coupon_bps": 100.0,
                "price": None,
                "price_unit": "",
                "spread_raw": 150.0,
                "spread_unit": "BASP",
                "other_pmt": None,
                "other_pmt_type": "",
                "other_pmt_ccy": "",
                "upi": "QZVFK6LRZNP0",
                "report_date": "2026-12-10",
                "_prev_issuer": "1,125%19-041027 EMTN",
            }
        ]
    )
    healed = process_cds_dataframe(arch, ice_priors={})
    assert healed.loc[0, "issuer"] == "RENAULT"

    # Diacritic normalization in issuer_taxonomy
    assert classify_issuer("Südzucker AG")["subsector_key"] == "consumer_staples_food_bev"
    assert classify_issuer("Hannover Rück SE")["subsector_key"] == "insurance"
    assert (
        classify_issuer("Münchener Rückversicherungs-Gesellschaft Aktiengesellschaft in München")["subsector_key"]
        == "insurance"
    )


def _make_slice_zip_bytes(csv_name: str, rows: list[dict]) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_name, pd.DataFrame(rows).to_csv(index=False))
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, status_code: int, content: bytes = b""):
        self.status_code = status_code
        self.content = content


class _FakeSliceSession:
    def __init__(self, payloads: dict[str, bytes], failures: dict[str, int] | None = None):
        self.payloads = payloads
        self.failures = failures or {}
        self.requested_urls: list[str] = []

    def get(self, url: str, timeout=None):
        self.requested_urls.append(url)
        if url in self.failures:
            return _FakeResponse(self.failures[url], b"")
        if url in self.payloads:
            return _FakeResponse(200, self.payloads[url])
        return _FakeResponse(404, b"")


def _slice_row(dissem_id: str, issuer: str, spread: str = "0.012", ts: str = "2026-12-18T14:00:00Z", action: str = "NEWT", orig_id: str = "") -> dict:
    return {
        "Underlying Asset Name": issuer,
        "UPI FISN": "NA/CDS Corp SN Sr",
        "Dissemination Identifier": dissem_id,
        "Original Dissemination Identifier": orig_id,
        "Action type": action,
        "Event type": "TRAD",
        "Event timestamp": ts,
        "Execution Timestamp": ts,
        "Expiration Date": "2031-12-20T00:00:00Z",
        "Notional amount-Leg 1": "2,000,000",
        "Notional currency-Leg 1": "USD",
        "Fixed rate-Leg 1": "0.01",
        "Spread-Leg 1": spread,
        "Spread notation-Leg 1": "3",
    }


def test_newest_first_backward_slice_sync_and_incremental_append(tmp_path: Path):
    """sync_intraday_slices discovers newest seq, pulls backwards, and appends only new slices on subsequent runs."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from build_data import SLICE_API_FMT, sync_intraday_slices

    cache_dir = tmp_path / "cache"
    slices_pq = tmp_path / "today_slices.parquet"
    state_json = tmp_path / "slice_state.json"
    now_et = datetime(2026, 12, 18, 12, 0, tzinfo=ZoneInfo("America/New_York"))

    def _url(seq: int) -> str:
        return SLICE_API_FMT.format(y=2026, m=12, d=18, seq=seq)

    # First sync: slices 1..5 (slice 3 has 2 rows; slice 4 is index-only -> 0 CDS rows)
    payloads = {
        _url(1): _make_slice_zip_bytes("s1.csv", [_slice_row("S1", "Alpha Corp")]),
        _url(2): _make_slice_zip_bytes("s2.csv", [_slice_row("S2", "Beta Corp")]),
        _url(3): _make_slice_zip_bytes("s3.csv", [_slice_row("S3A", "Gamma Corp"), _slice_row("S3B", "Delta Corp")]),
        _url(4): _make_slice_zip_bytes("s4.csv", [{"UPI FISN": "NA/Cr Sw Idx", "Dissemination Identifier": "IDX1"}]),
        _url(5): _make_slice_zip_bytes("s5.csv", [_slice_row("S5", "Epsilon Corp")]),
    }
    sess1 = _FakeSliceSession(payloads)
    df1, meta1 = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=1,
        trigger="manual",
        session=sess1,
    )
    assert meta1["slice_date"] == "2026-12-18"
    assert meta1["slice_count"] == 5
    assert meta1["new_slices_pulled"] == 5
    assert meta1["data_changed"] is True
    assert meta1["validation"]["complete"] is True
    assert meta1["validation"]["status"] == "ok"
    assert meta1["validation"]["latest_contiguous_seq"] == 5
    assert set(df1["dissem_id"]) == {"S1", "S2", "S3A", "S3B", "S5"}

    # Verify backward pull order for non-probed interior slices
    pulled_seqs = [int(u.rsplit("_", 1)[1].split(".")[0]) for u in sess1.requested_urls]
    interior = [s for s in pulled_seqs if s in (2, 3, 4)]
    assert interior.index(4) < interior.index(3) < interior.index(2)

    # Second sync: add slices 6..8 -> must NOT re-fetch 1..5
    payloads[_url(6)] = _make_slice_zip_bytes("s6.csv", [_slice_row("S6", "Zeta Corp")])
    payloads[_url(7)] = _make_slice_zip_bytes("s7.csv", [_slice_row("S7", "Eta Corp")])
    payloads[_url(8)] = _make_slice_zip_bytes("s8.csv", [_slice_row("S8", "Theta Corp")])
    sess2 = _FakeSliceSession(payloads)
    df2, meta2 = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=1,
        trigger="schedule",
        session=sess2,
    )
    sess2_seqs = {int(u.rsplit("_", 1)[1].split(".")[0]) for u in sess2.requested_urls}
    assert sess2_seqs.isdisjoint({1, 2, 3, 4, 5})
    assert meta2["new_slices_pulled"] == 3
    assert meta2["slice_count"] == 8
    assert meta2["data_changed"] is True
    assert meta2["validation"]["latest_contiguous_seq"] == 8
    assert len(df2) == 8
    assert set(df2["dissem_id"]) == {"S1", "S2", "S3A", "S3B", "S5", "S6", "S7", "S8"}

    # Third sync: 0 new slices -> data_changed is False
    sess3 = _FakeSliceSession(payloads)
    _df3, meta3 = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=1,
        trigger="schedule",
        session=sess3,
    )
    assert meta3["new_slices_pulled"] == 0
    assert meta3["data_changed"] is False
    assert meta3["validation"]["complete"] is True


def test_slice_gap_validation_flag_and_auto_backfill(tmp_path: Path):
    """Missing/timed-out slices raise gap_detected/partial_timeout flags and self-heal on next sync."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from build_data import SLICE_API_FMT, sync_intraday_slices

    cache_dir = tmp_path / "cache"
    slices_pq = tmp_path / "today_slices.parquet"
    state_json = tmp_path / "slice_state.json"
    now_et = datetime(2026, 12, 18, 13, 0, tzinfo=ZoneInfo("America/New_York"))

    def _url(seq: int) -> str:
        return SLICE_API_FMT.format(y=2026, m=12, d=18, seq=seq)

    payloads = {
        _url(i): _make_slice_zip_bytes(f"s{i}.csv", [_slice_row(f"G{i}", "Acme Corp")])
        for i in range(1, 6)
    }
    # Slice #3 returns HTTP 503
    sess_gap = _FakeSliceSession(payloads, failures={_url(3): 503})
    df_gap, meta_gap = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=2,
        trigger="manual",
        session=sess_gap,
    )
    assert meta_gap["validation"]["complete"] is False
    assert meta_gap["validation"]["status"] == "gap_detected"
    assert meta_gap["validation"]["missing_seqs"] == [3]
    assert meta_gap["validation"]["latest_contiguous_seq"] == 2
    assert set(df_gap["dissem_id"]) == {"G1", "G2", "G4", "G5"}

    # Export dashboard JSON and verify slice_validation is surfaced
    parsed = parse_all_cds_csvs([], extra_raw_df=df_gap, ice_priors={})
    out_json = tmp_path / "cds_data.json"
    payload = export_dashboard_json(parsed, out_json=out_json, days_back=14, files_processed=0, slice_meta=meta_gap)
    assert payload["meta"]["slice_validation"]["status"] == "gap_detected"
    assert payload["meta"]["slice_validation"]["missing_seqs"] == [3]

    # Time-budget expiry sets timed_out=True and status='partial_timeout'
    _df_to, meta_to = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=2,
        time_budget_sec=0.0,
        trigger="manual",
        session=_FakeSliceSession(payloads),
    )
    assert meta_to["validation"]["timed_out"] is True
    assert meta_to["validation"]["status"] == "partial_timeout"

    # Next healthy sync backfills slice #3 and restores complete=True / status='ok'
    df_healed, meta_healed = sync_intraday_slices(
        cache_dir=cache_dir,
        slices_parquet=slices_pq,
        slice_state_json=state_json,
        archive_max_report_date="2026-12-17",
        now_et=now_et,
        max_workers=2,
        trigger="schedule",
        session=_FakeSliceSession(payloads),
    )
    assert meta_healed["validation"]["complete"] is True
    assert meta_healed["validation"]["status"] == "ok"
    assert meta_healed["validation"]["missing_seqs"] == []
    assert meta_healed["validation"]["latest_contiguous_seq"] == 5
    assert set(df_healed["dissem_id"]) == {"G1", "G2", "G3", "G4", "G5"}


def test_eod_730pm_cumulative_rollover_erases_todays_slices(tmp_path: Path):
    """7:30 PM ET EOD rollover erases today's slices once the cumulative report lands, and retains them if delayed."""
    from build_data import erase_superseded_slices

    cache_dir = tmp_path / "cache"
    csv_dir = cache_dir / "csvs"
    zip_dir = cache_dir / "zips"
    slice_day_dir = cache_dir / "slices" / "2026_12_18"
    csv_dir.mkdir(parents=True)
    zip_dir.mkdir(parents=True)
    slice_day_dir.mkdir(parents=True)
    (slice_day_dir / "SEC_SLICE_CREDITS_2026_12_18_1.csv").write_text("a\n", encoding="utf-8")

    # Seed EOD archive through 2026-12-17
    arch_path = tmp_path / "dtcc_cds_archive.parquet"
    day17_csv = csv_dir / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    pd.DataFrame([_slice_row("EOD17", "Old Corp", ts="2026-12-17T15:00:00Z")]).to_csv(day17_csv, index=False)
    parse_all_cds_csvs([day17_csv], ice_priors={}).to_parquet(arch_path, index=False)

    # Seed today_slices.parquet + slice_state.json for 2026-12-18
    slices_pq = tmp_path / "today_slices.parquet"
    state_json = tmp_path / "slice_state.json"
    from build_data import _parse_single_cds_csv

    s_df = _parse_single_cds_csv(
        pd.io.common.StringIO(pd.DataFrame([_slice_row("SL18", "Slice Only Corp")]).to_csv(index=False)),
        report_dt="2026-12-18",
    )
    s_df["slice_date"] = "2026-12-18"
    s_df["slice_seq"] = 1
    s_df.to_parquet(slices_pq, index=False)
    state_json.write_text(
        json.dumps(
            {
                "version": 2,
                "active_date": "2026-12-18",
                "slice_count": 1,
                "days": {
                    "2026-12-18": {
                        "fetched_seqs": [1],
                        "max_seen_seq": 1,
                        "latest_contiguous_seq": 1,
                        "total_fetched": 1,
                        "missing_seqs": [],
                        "complete": True,
                        "timed_out": False,
                        "status": "ok",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    # Safety check: when max_completed_date is still 2026-12-17, 2026-12-18 slices MUST be retained
    erase_superseded_slices(slices_pq, state_json, cache_dir, "2026-12-17")
    assert len(pd.read_parquet(slices_pq)) == 1
    assert slice_day_dir.exists()

    # Now 2026-12-18 cumulative report arrives -> run erase_superseded_slices with 2026-12-18
    day18_csv = csv_dir / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    pd.DataFrame([_slice_row("CUM18", "Cumulative Corp", ts="2026-12-18T16:00:00Z")]).to_csv(day18_csv, index=False)
    merged = parse_all_cds_csvs([day18_csv], existing_archive=pd.read_parquet(arch_path), ice_priors={})
    merged.to_parquet(arch_path, index=False)

    erased = erase_superseded_slices(slices_pq, state_json, cache_dir, "2026-12-18")
    assert erased >= 1
    assert len(pd.read_parquet(slices_pq)) == 0
    assert not slice_day_dir.exists()
    reset_state = json.loads(state_json.read_text(encoding="utf-8"))
    assert reset_state["days"] == {}
    assert reset_state["validation"]["status"] == "none"
    assert reset_state["slice_count"] == 0
    assert {"EOD17", "CUM18"}.issubset(set(pd.read_parquet(arch_path)["dissem_id"]))


def test_fast_active_issuer_slice_overlay_equivalence(tmp_path: Path):
    """overlay_slices_fast matches full parse_all_cds_csvs across untouched, CORR, and CANC prints."""
    from build_data import overlay_slices_fast, _parse_single_cds_csv

    hist_csv = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_17.csv"
    pd.DataFrame(
        [
            # Untouched old issuer (>35d ago)
            _slice_row("OLD_UNTOUCHED", "Dormant Holdings", spread="0.0185", ts="2026-08-01T14:00:00Z"),
            # Active issuer old print that will be corrected by slice CORR
            _slice_row("ACT_OLD", "Active Corp", spread="0.0110", ts="2026-08-05T14:00:00Z"),
            # Active issuer old print that will be cancelled by slice CANC
            _slice_row("ACT_CANC", "Active Corp", spread="0.0115", ts="2026-08-06T14:00:00Z"),
            # Recent print inside 35d window
            _slice_row("RECENT_1", "Recent Corp", spread="0.0095", ts="2026-12-15T14:00:00Z"),
        ]
    ).to_csv(hist_csv, index=False)
    archive = parse_all_cds_csvs([hist_csv], ice_priors={})

    slice_csv_text = pd.DataFrame(
        [
            _slice_row("ACT_CORR", "Active Corp", spread="0.0125", ts="2026-12-18T14:00:00Z", action="CORR", orig_id="ACT_OLD"),
            _slice_row("ACT_CANC_MSG", "Active Corp", spread="0.0115", ts="2026-12-18T14:01:00Z", action="CANC", orig_id="ACT_CANC"),
            _slice_row("ACT_NEW", "Active Corp", spread="0.0130", ts="2026-12-18T14:02:00Z", action="NEWT"),
        ]
    ).to_csv(index=False)
    slice_df = _parse_single_cds_csv(pd.io.common.StringIO(slice_csv_text), report_dt="2026-12-18")
    slice_df["slice_date"] = "2026-12-18"
    slice_df["slice_seq"] = 1

    full = parse_all_cds_csvs([], existing_archive=archive, extra_raw_df=slice_df, ice_priors={})
    fast = overlay_slices_fast(existing_archive=archive, slice_df=slice_df, ice_priors={})

    assert set(fast["dissem_id"]) == set(full["dissem_id"]) == {"OLD_UNTOUCHED", "ACT_CORR", "ACT_NEW", "RECENT_1"}
    f_idx = full.set_index("dissem_id").sort_index()
    o_idx = fast.set_index("dissem_id").sort_index()
    assert (f_idx["issuer"] == o_idx["issuer"]).all()
    assert (f_idx["pricing_source"] == o_idx["pricing_source"]).all()
    assert np.allclose(f_idx["par_spread_bps"].to_numpy(dtype=float), o_idx["par_spread_bps"].to_numpy(dtype=float))


def test_uwin_reclassification_and_audit_spread_export(tmp_path: Path):
    """Policy 1: UWIN rows move out of chum_bucket into bilateral:uwin with isolated audit spread & uwin_ets export."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # Clean direct anchor at close-out date (2026-12-01) around ~250 bps
        {
            "Dissemination Identifier": "ANC_250",
            "Underlying Asset Name": "Stellantis N.V.",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-01T14:00:00Z",
            "Event timestamp": "2026-12-01T14:00:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Spread-Leg 1": "0.0250",
            "Spread notation-Leg 1": "3",
        },
        # UWIN opened 90 days earlier, unwound at 2026-12-01 with UFRO;UWIN payment
        {
            "Dissemination Identifier": "UWIN_1",
            "Underlying Asset Name": "Stellantis N.V.",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-09-02T14:00:00Z",
            "Event timestamp": "2026-12-01T15:30:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "280000",
            "Other payment type": "UWIN",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    assert by_id.loc["UWIN_1", "pricing_source"] == "bilateral_action"
    assert "bilateral:uwin" in str(by_id.loc["UWIN_1", "flag_subflags"])
    assert np.isfinite(float(by_id.loc["UWIN_1", "par_spread_bps"]))
    assert float(by_id.loc["UWIN_1", "par_spread_bps"]) > 0

    out_json = tmp_path / "cds_data.json"
    payload = export_dashboard_json(df, out_json, days_back=30, files_processed=1)
    assert "uwin_ets" in payload
    assert len(payload["uwin_ets"]) == 1
    ev_ts_expected = int(pd.Timestamp("2026-12-01T15:30:00Z").value // 1_000_000_000)
    assert list(payload["uwin_ets"].values())[0] == ev_ts_expected


def test_partial_novation_block_and_running_ledger_guard(tmp_path: Path):
    """Policy 2: Split-lot >=98% payment tied to a NOVA event routes to bilateral:nova_split, not chum_bucket or Clean."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        {
            "Dissemination Identifier": "NOVA_PARENT",
            "Underlying Asset Name": "Acme Corp",
            "Action type": "NEWT",
            "Event type": "NOVA",
            "Execution Timestamp": "2026-12-01T14:00:00Z",
            "Event timestamp": "2026-12-01T14:00:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "",
            "Other payment type": "",
        },
        {
            "Dissemination Identifier": "NOVA_STUB",
            "Original Dissemination Identifier": "NOVA_PARENT",
            "Underlying Asset Name": "Acme Corp",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-01T14:00:01Z",
            "Event timestamp": "2026-12-01T14:00:01Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "100000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
            "Other payment amount": "120000",
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
        {
            "Dissemination Identifier": "CLRG_LEG",
            "Underlying Asset Name": "Acme Corp",
            "Action type": "NEWT",
            "Event type": "CLRG",
            "Execution Timestamp": "2026-12-01T14:05:00Z",
            "Event timestamp": "2026-12-01T14:05:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.01",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    assert by_id.loc["NOVA_STUB", "pricing_source"] == "bilateral_action"
    assert "bilateral:nova_split" in str(by_id.loc["NOVA_STUB", "flag_subflags"])
    assert by_id.loc["CLRG_LEG", "pricing_source"] == "lifecycle_unpriced"
    assert "unpriced:clrg" in str(by_id.loc["CLRG_LEG", "flag_subflags"])


def test_portfolio_burst_preserves_raw_pmt_and_sets_subflag(tmp_path: Path):
    """Non-destructive burst detection preserves raw other_pmt and tags unpriced:portfolio_burst."""
    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = []
    for k, nm in enumerate(["Alpha Inc", "Beta Inc", "Gamma Inc"], start=1):
        rows.append(
            {
                "Dissemination Identifier": f"BURST_{k}",
                "Underlying Asset Name": nm,
                "Action type": "NEWT",
                "Event type": "TRAD",
                "Execution Timestamp": "2026-12-01T14:00:00Z",
                "Event timestamp": "2026-12-01T14:00:00Z",
                "Expiration Date": "2031-12-20",
                "Notional amount-Leg 1": "5000000",
                "Notional currency-Leg 1": "USD",
                "Fixed rate-Leg 1": "0.01",
                "Other payment amount": "12345.67",
                "Other payment type": "UFRO",
                "Other payment currency": "USD",
            }
        )
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    assert (df["pricing_source"] == "lifecycle_unpriced").all()
    assert df["flag_subflags"].str.contains("unpriced:portfolio_burst").all()
    assert np.allclose(df["other_pmt"].to_numpy(dtype=float), 12345.67)


def test_blank_coupon_direct_spread_ufro_isda_self_consistency(tmp_path: Path):
    """Corroborated blank-coupon direct_spread + UFRO is rescued via ISDA self-consistency."""
    from build_data import compute_isda_accrued_pct

    # Compute exact theoretical upfront for 84 bps par spread, 500 bps coupon, ~5Y tenor
    # (upf_ratio ~ 0.194 > 0.12 and resolved_spr <= 100.0 genuinely triggers high_upf_guard)
    td = pd.Timestamp("2026-12-01").date()
    exp = pd.Timestamp("2031-12-20")
    ten = (exp - pd.Timestamp("2026-12-01")).days / 365.25
    r, rec = 0.042, 0.40
    s_frac, c_frac = 0.0084, 0.0500
    k = r + s_frac / (1.0 - rec)
    rpv = (1.0 - np.exp(-k * ten)) / k
    u_clean = (s_frac - c_frac) * rpv
    acc = float(compute_isda_accrued_pct(pd.Series([td]), np.array([500.0]))[0])
    u_dirty = abs(u_clean - acc)
    pmt = round(u_dirty * 5_000_000.0, 2)

    csv_path = tmp_path / "SEC_CUMULATIVE_CREDITS_2026_12_18.csv"
    rows = [
        # Corroborating 500 bps coupon-populated row on same issuer
        {
            "Dissemination Identifier": "CORROB_1",
            "Underlying Asset Name": "Vistra Corp",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-01T13:00:00Z",
            "Event timestamp": "2026-12-01T13:00:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "0.05",
            "Spread-Leg 1": "0.0086",
            "Spread notation-Leg 1": "3",
        },
        # Blank-coupon direct_spread + matching UFRO (triggers high_upf_guard without rescue)
        {
            "Dissemination Identifier": "RESCUE_1",
            "Underlying Asset Name": "Vistra Corp",
            "Action type": "NEWT",
            "Event type": "TRAD",
            "Execution Timestamp": "2026-12-01T14:00:00Z",
            "Event timestamp": "2026-12-01T14:00:00Z",
            "Expiration Date": "2031-12-20",
            "Notional amount-Leg 1": "5000000",
            "Notional currency-Leg 1": "USD",
            "Fixed rate-Leg 1": "",
            "Spread-Leg 1": "0.0084",
            "Spread notation-Leg 1": "3",
            "Other payment amount": str(pmt),
            "Other payment type": "UFRO",
            "Other payment currency": "USD",
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    df = parse_all_cds_csvs([csv_path], ice_priors={})
    by_id = df.set_index("dissem_id")
    assert by_id.loc["RESCUE_1", "pricing_source"] == "direct_spread"
    assert np.isclose(float(by_id.loc["RESCUE_1", "par_spread_bps"]), 84.0, atol=1.0)
    assert float(by_id.loc["RESCUE_1", "effective_coupon_bps"]) == 500.0
    assert bool(by_id.loc["RESCUE_1", "coupon_inferred"]) is True


def test_local_first_anchor_cascade_and_enhanced_ice_entity_keys():
    """Enhanced _norm_entity_key unifies DTCC/ICE sovereign, Nordic, PLC, and banking suffixes."""
    from build_data import _norm_entity_key

    assert _norm_entity_key("ST. QATAR") == _norm_entity_key("State of Qatar")
    assert _norm_entity_key("AKTIEBOLAGET VOLVO") == _norm_entity_key("AB Volvo")
    assert _norm_entity_key("Barclays P.L.C.") == _norm_entity_key("Barclays PLC")
    assert _norm_entity_key("BCO Santander S.A.") == _norm_entity_key("Banco Santander SA")
    assert _norm_entity_key("ZIGGO BOND COMPANY B.V") == _norm_entity_key("Ziggo Bd Co BV")
    assert _norm_entity_key("WORLDLINE SA/FRANCE") == _norm_entity_key("WORLDLINE")
    assert _norm_entity_key("Acme Holdings Group/DE") == _norm_entity_key("Acme")



