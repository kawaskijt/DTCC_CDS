# DTCC AI Buildout & Distressed CDS Tracker

Automated static dashboard tracking single-name Credit Default Swap (CDS) prints from the **DTCC SEC Security-Based Swap Cumulative Reports** (`pddata.dtcc.com`), hosted on GitHub Pages without Colab or Cloudflare tunnels.

**Live Dashboard URL:** https://kawaskijt.github.io/DTCC_CDS/

## Key Fixes Over the Original Colab Notebook

1. **Eliminated Cloudflare Tunnel Dropouts:** Replaced the ephemeral `streamlit` + `cloudflared` tunnel with a static HTML/CSS/JS + Plotly.js dashboard served natively from GitHub Pages and refreshed twice daily on weekdays via GitHub Actions.
2. **Resilient DTCC Downloader (`scripts/build_data.py`):**
   - Uses US Eastern time (`America/New_York`), skips weekends, adds HTTP retry/backoff (`429`/`5xx`), `(15s, 60s)` timeouts, browser-like headers, and per-request exception handling.
   - Validates ZIP integrity (`PK` header + CSV entry check) with atomic writes and auto-heals corrupt cached ZIPs.
   - **Permanent Rolling Archive (`--archive-parquet`):** Automatically backfills **366 calendar days** (~1 year) on the first GitHub Actions run, stores a compressed rolling Parquet archive on the `data-archive` GitHub Release (never expires, zero git history bloat), and incrementally merges & deduplicates **14 days** of new DTCC reports on every weekday run without ever dropping older history. Dashboard lookback supports `14`, `30`, `45`, `90`, `180 (6M)`, `365 (1Y)`, and `All`.
   - **Live Intraday Slice Refresh & Split Workflows (`--slices-parquet` / `--slice-state-json`):**
     - **`live_slices.yml`:** Syncs today's DTCC intraday slices (`SEC_SLICE_CREDITS_YYYY_MM_DD_{seq}.zip`) **newest-first** in memory, appends only new slices to `today_slices.parquet` on the `data-archive` Release, runs a fast **O(Δ) active-issuer overlay** on top of the rolling archive, skips redundant GitHub Pages deploys when 0 new slices exist, and exports a `slice_validation` badge flag (`Slices 1–N ✓` or amber `⚠️ gap_detected / partial_timeout` with auto-backfill on the next sync). Runs every ~30 minutes during Market-Extended hours (`5:30 AM – 7:00 PM ET`) and hourly overnight (`7:30 PM – 5:30 AM ET`). Clicking **`↻ Refresh Live`** cancels overlapping scheduled runs and snoozes any automatic run within **10 minutes**.
     - **`eod_cumulative.yml`:** Runs at **7:30 PM ET** (DST-safe, with a 6:15 AM ET safety check) to fetch today's DTCC 7:15 PM ET Cumulative Report (`--include-today-eod`), merge it into `dtcc_cds_archive.parquet`, and erase `today_slices.parquet` / `slice_state.json` (retaining slices automatically if DTCC delays publication).
     - **`deploy.yml`:** Handles `main` push deploys (with fast `ui_only` path when only `site/` changes) and manual full backfills while preserving active intraday slices.
3. **Accurate Underlier Resolution & Lifecycle Filtering:**
   - Coalesces non-empty underlier fields row-by-row and checks all underlier columns (so `Underlier ID-Leg 1` such as Oracle RED6 `6EC42L` is never skipped when `Underlying Asset Name` exists).
   - Evaluates index exclusions (`CDX`, `iTraxx`, etc.) before watchlist matching and merges case-only issuer duplicates.
   - Sorts by `Event timestamp` / `Execution Timestamp`, deduplicates `Dissemination Identifier`, supersedes `MODI`/`CORR`/`EROR`/`CANC`/`CANCEL` via `Original Dissemination Identifier`, and excludes `TERM`/`COMP` events without wiping prior `NEWT` executions.
4. **Institutional CDS Pricing & Data Hygiene:**
   - Filters strictly to Single-Name CDS (`UPI FISN`), separating Subordinated (`(Sub)`) prints from Senior Unsecured benchmarks and dropping non-CDS loan/total-return swaps, custom baskets, post-priced swaps, novations (`NOVA`), and non-IMM term-loan artifacts.
   - Resolves true issuer names from `Underlying Asset Name` + cross-CSV RED6/CUSIP6/ISIN entity lookup, eliminating generic bond titles (`BD`, `SR NT 144A`, `SHORT TERM NOTES`).
   - Detects and strips multi-issuer CDX skew / portfolio package allocations (`>= 3` issuers sharing identical penny upfronts).
   - Adjusts DTCC dirty `UFRO` cash payments for ISDA quarterly IMM accrued interest (`T+1`, Act/360) and resolves unsigned UFRO sign ambiguity via mathematical bounds (`ufro_unambiguous`), direct/cross-coupon issuer anchors (`ufro_anchored`), and Core AI market conventions (`ufro_prior`), hiding unanchored `ufro_ambiguous` and capped-notional UFRO prints by default.
   - Fixed `normalize_coupon_bps`, `Spread notation-Leg 1` SEC codes (`1`/`2`/`3`/`4`), and safeguarded damped Newton-Raphson convergence.

## One-Time GitHub Pages Setup

1. Create the repository `kawaskijt/DTCC_CDS` on GitHub (if not already created) and push `main`.
2. In the GitHub repository, open **Settings → Pages → Build and deployment**.
3. Set **Source** to **GitHub Actions**.
4. Trigger **Actions → Update DTCC Data & Deploy GitHub Pages → Run workflow** (or wait for the push/scheduled run).

## Local Development & Testing

```powershell
# Create virtual environment and install dependencies
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# Run unit tests
.venv\Scripts\pytest.exe -v

# Fetch DTCC cumulative reports, merge with a rolling Parquet archive, and build site/data/cds_data.json
.venv\Scripts\python.exe scripts/build_data.py --days-back 45 --cache-dir cache --archive-parquet cache/archive/dtcc_cds_archive.parquet --out-json site/data/cds_data.json

# Preview locally
python -m http.server 8000 --directory site
```
