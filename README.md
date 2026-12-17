# DTCC AI Buildout & Distressed CDS Tracker

Automated static dashboard tracking single-name Credit Default Swap (CDS) prints from the **DTCC SEC Security-Based Swap Cumulative Reports** (`pddata.dtcc.com`), hosted on GitHub Pages without Colab or Cloudflare tunnels.

**Live Dashboard URL:** https://kawaskijt.github.io/DTCC_CDS/

## Key Fixes Over the Original Colab Notebook

1. **Eliminated Cloudflare Tunnel Dropouts:** Replaced the ephemeral `streamlit` + `cloudflared` tunnel with a static HTML/CSS/JS + Plotly.js dashboard served natively from GitHub Pages and refreshed twice daily on weekdays via GitHub Actions.
2. **Resilient DTCC Downloader (`scripts/build_data.py`):**
   - Uses US Eastern time (`America/New_York`), skips weekends, adds HTTP retry/backoff (`429`/`5xx`), `(15s, 60s)` timeouts, browser-like headers, and per-request exception handling.
   - Validates ZIP integrity (`PK` header + CSV entry check) with atomic writes, auto-healing corrupt cached ZIPs, and defaults to a **90-day** fetch window matching the dashboard lookback options (`14`, `30`, `45`, `90`, `All`).
3. **Accurate Underlier Resolution & Lifecycle Filtering:**
   - Coalesces non-empty underlier fields row-by-row and checks all underlier columns (so `Underlier ID-Leg 1` such as Oracle RED6 `6EC42L` is never skipped when `Underlying Asset Name` exists).
   - Evaluates index exclusions (`CDX`, `iTraxx`, etc.) before watchlist matching and merges case-only issuer duplicates.
   - Sorts by `Event timestamp` / `Execution Timestamp`, deduplicates `Dissemination Identifier`, supersedes `MODI`/`CORR`/`EROR`/`CANC`/`CANCEL` via `Original Dissemination Identifier`, and excludes `TERM`/`COMP` events without wiping prior `NEWT` executions.
4. **Financial Math & Block Capping Fixes:**
   - Fixed `normalize_coupon_bps` threshold so `25 bps` (`0.25%`) coupons are not multiplied into `2,500 bps`.
   - Replaced the fixed-iteration solver with a safeguarded damped Newton-Raphson solver that returns `NaN` on infeasible solves instead of clamping to `1 bp` or `50,000 bps`.
   - Preserves `is_capped` (`+` block notionals) and adds a dashboard toggle (**Hide capped-notional UFRO prints**, enabled by default) to prevent DTCC block notional capping from distorting implied UFRO spreads.
   - Maps out-of-range tenors to `"Other"` instead of literal `"nan"`.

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

# Fetch DTCC cumulative reports and build site/data/cds_data.json
.venv\Scripts\python.exe scripts/build_data.py --days-back 45 --cache-dir cache --out-json site/data/cds_data.json

# Preview locally
python -m http.server 8000 --directory site
```
