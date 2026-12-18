(() => {
  "use strict";

  const GH_OWNER = "kawaskijt";
  const GH_REPO = "DTCC_CDS";
  const GH_WORKFLOW = "deploy.yml";
  const GH_TOKEN_KEY = "dtcc_gh_pat";

  const TENOR_ORDER = ["1Y", "3Y", "5Y", "7Y", "10Y"];
  const SOURCE_COLORS = {
    direct_bps: "#3b82f6",
    direct_spread: "#10b981",
    clean_price: "#f59e0b",
    ufro_signed: "#06b6d4",
    ufro_unambiguous: "#8b5cf6",
    ufro_anchored: "#ec4899",
    ufro_prior: "#eab308",
    ufro_ambiguous: "#94a3b8",
  };
  const SOURCE_LABELS = {
    direct_bps: "Direct BPS",
    direct_spread: "Direct Spread",
    clean_price: "Clean Price",
    ufro_signed: "UFRO (Signed)",
    ufro_unambiguous: "UFRO (Exact)",
    ufro_anchored: "UFRO (Anchored)",
    ufro_prior: "UFRO (Watchlist)",
    ufro_ambiguous: "UFRO (Ambiguous)",
  };

  function sourceLabel(srcName) {
    return SOURCE_LABELS[srcName] || srcName;
  }

  const state = {
    raw: null,
    rows: [],
    cleanRows: [],
    coreSet: new Set(),
    allAvailable: [],
    top10Worst: new Set(),
    selectedIssuers: new Set(),
    manualOverride: false,
    lastPreset: "both",
    activeTab: "trends",
    theme: localStorage.getItem("dtcc_theme") || "dark",
    tableSort: { col: "5Y", asc: false },
    tableRows: [],
    tableTenors: [],
    dbAllRows: [],
    dbFilteredRows: [],
    dbTenors: [],
    dbSort: { col: "5Y", asc: false },
    dbPage: 1,
    sparkCards: [],
  };

  const el = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function median(arr) {
    if (!arr.length) return NaN;
    const sorted = [...arr].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
  }

  function fmtNum(v, decimals = 1) {
    if (v === null || v === undefined || !Number.isFinite(v)) return "—";
    return v.toLocaleString("en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  }

  function fmtShortDate(isoDate) {
    if (!isoDate || typeof isoDate !== "string") return "";
    const parts = isoDate.split("-");
    if (parts.length !== 3) return isoDate;
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const mIdx = Number(parts[1]) - 1;
    const day = Number(parts[2]);
    return `${months[mIdx] || parts[1]} ${day}`;
  }

  function fmtUtc(tsSec, withYear = false) {
    if (!Number.isFinite(tsSec)) return "N/A";
    const d = new Date(tsSec * 1000);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const hh = String(d.getUTCHours()).padStart(2, "0");
    const mm = String(d.getUTCMinutes()).padStart(2, "0");
    if (withYear) {
      const m = String(d.getUTCMonth() + 1).padStart(2, "0");
      const day = String(d.getUTCDate()).padStart(2, "0");
      return `${d.getUTCFullYear()}-${m}-${day} ${hh}:${mm} UTC`;
    }
    return `${months[d.getUTCMonth()]} ${String(d.getUTCDate()).padStart(2, "0")}, ${hh}:${mm} UTC`;
  }

  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("dtcc_theme", theme);
    el("themeToggle").textContent = theme === "dark" ? "☀️" : "🌙";
    if (state.raw) renderActiveView();
  }

  function getFilters() {
    const checkedPreset = document.querySelector('input[name="preset"]:checked')?.value;
    if (checkedPreset) state.lastPreset = checkedPreset;
    return {
      outlierCap: Math.max(200, Number(el("outlierCap").value) || 5000),
      lookbackDays: Number(el("lookbackSelect").value) || 0,
      hideAmbiguous: el("hideAmbiguous").checked,
      hideCappedUfro: el("hideCappedUfro").checked,
      minPrintsTop10: Math.max(1, Number(el("minPrintsTop10").value) || 2),
      preset: state.lastPreset,
    };
  }

  function syncPresetRadios() {
    document.querySelectorAll('input[name="preset"]').forEach((radio) => {
      radio.checked = !state.manualOverride && radio.value === state.lastPreset;
    });
  }

  function unpackDataset(raw) {
    const { issuers, dates, cols, meta } = raw;
    const tenors = meta.tenors || TENOR_ORDER;
    const sources = meta.sources || [];
    const n = cols.s.length;
    const rows = new Array(n);

    for (let k = 0; k < n; k++) {
      const tIdx = cols.t[k];
      rows[k] = {
        issuer: issuers[cols.i[k]],
        date: dates[cols.d[k]],
        ts: cols.ts[k],
        tenor: tIdx >= 0 && tIdx < tenors.length ? tenors[tIdx] : "Other",
        spread: cols.s[k],
        notionalM: cols.n[k],
        coupon: cols.c[k],
        source: sources[cols.src[k]] || "unknown",
        isCapped: cols.cap[k] === 1,
      };
    }

    state.raw = raw;
    state.rows = rows;
    state.coreSet = new Set(meta.core_issuers || []);

    const gen = meta.generated_at ? meta.generated_at.replace("T", " ").replace("Z", " UTC") : "";
    const baseTxt = `Updated ${gen} · ${meta.total_prints.toLocaleString()} prints · ${meta.total_issuers.toLocaleString()} issuers · ${meta.min_date} to ${meta.max_date}`;
    if (meta.slice_count > 0 && meta.slice_date) {
      el("freshnessBadge").innerHTML = `<span class="live-slice-tag">LIVE ${escapeHtml(meta.slice_date)} (${meta.slice_count.toLocaleString()} slices)</span>${escapeHtml(baseTxt)}`;
    } else {
      el("freshnessBadge").textContent = baseTxt;
    }
  }

  function computeFilteredData() {
    const f = getFilters();
    let cutoffDate = null;
    if (f.lookbackDays > 0 && state.raw.dates.length > 0) {
      const maxDate = state.raw.dates[state.raw.dates.length - 1];
      const maxMs = Date.parse(`${maxDate}T00:00:00Z`);
      cutoffDate = new Date(maxMs - f.lookbackDays * 86400000).toISOString().slice(0, 10);
    }

    const cleanRows = [];
    for (const r of state.rows) {
      if (r.spread < 0.5 || r.spread > f.outlierCap) continue;
      if (cutoffDate && r.date < cutoffDate) continue;
      if (f.hideAmbiguous && r.source === "ufro_ambiguous") continue;
      if (f.hideCappedUfro && r.isCapped && r.source.startsWith("ufro_")) continue;
      cleanRows.push(r);
    }

    // Compute Top 10 Worst on cleaned 5Y daily medians (always excluding ufro_ambiguous)
    const trustedRows = cleanRows.filter((r) => r.source !== "ufro_ambiguous");
    const clean5y = trustedRows.filter((r) => r.tenor === "5Y");
    const rankPool = clean5y.length ? clean5y : trustedRows;

    const countsByIssuer = new Map();
    for (const r of rankPool) {
      countsByIssuer.set(r.issuer, (countsByIssuer.get(r.issuer) || 0) + 1);
    }

    let eligible = new Set(
      [...countsByIssuer.entries()].filter(([, cnt]) => cnt >= f.minPrintsTop10).map(([iss]) => iss)
    );
    if (eligible.size === 0) {
      eligible = new Set(countsByIssuer.keys());
    }

    const byIssuerDate = new Map();
    for (const r of rankPool) {
      if (!eligible.has(r.issuer)) continue;
      if (!byIssuerDate.has(r.issuer)) byIssuerDate.set(r.issuer, new Map());
      const dm = byIssuerDate.get(r.issuer);
      if (!dm.has(r.date)) dm.set(r.date, []);
      dm.get(r.date).push(r.spread);
    }

    const latestScores = [];
    for (const [issuer, dm] of byIssuerDate.entries()) {
      const sortedDates = [...dm.keys()].sort();
      const lastDate = sortedDates[sortedDates.length - 1];
      latestScores.push({ issuer, spread: median(dm.get(lastDate)) });
    }
    latestScores.sort((a, b) => b.spread - a.spread);
    state.top10Worst = new Set(latestScores.slice(0, 10).map((x) => x.issuer));

    const availSet = new Set(cleanRows.map((r) => r.issuer));
    state.cleanRows = cleanRows;
    state.allAvailable = [...availSet].sort((a, b) => a.localeCompare(b));

    const presetDefaults = getPresetIssuers(f.preset, availSet);
    if (!state.manualOverride) {
      state.selectedIssuers = new Set(presetDefaults);
    }

    renderWatchlistControls();
    return cleanRows.filter((r) => state.selectedIssuers.has(r.issuer));
  }

  function getPresetIssuers(preset, availSet) {
    const out = [];
    for (const iss of state.allAvailable) {
      if (!availSet.has(iss)) continue;
      const inCore = state.coreSet.has(iss);
      const inWorst = state.top10Worst.has(iss);
      if (preset === "core" && inCore) out.push(iss);
      else if (preset === "top10" && inWorst) out.push(iss);
      else if (preset === "both" && (inCore || inWorst)) out.push(iss);
    }
    return out;
  }

  function renderWatchlistControls() {
    syncPresetRadios();
    el("watchlistCountLabel").textContent = `Issuer Watchlist (${state.allAvailable.length.toLocaleString()} in DB)`;
    const container = el("selectedPills");
    const sortedSel = [...state.selectedIssuers].sort((a, b) => a.localeCompare(b));
    container.innerHTML = sortedSel
      .map((iss) => {
        const cls = state.coreSet.has(iss) ? "issuer-pill core" : "issuer-pill";
        return `<span class="${cls}">${escapeHtml(iss)}<button type="button" data-remove="${escapeHtml(iss)}" aria-label="Remove ${escapeHtml(iss)}">×</button></span>`;
      })
      .join("");
    const watchedKpi = el("dbKpiWatched");
    if (watchedKpi) watchedKpi.textContent = `${state.selectedIssuers.size.toLocaleString()} selected`;
  }

  function renderIssuerDropdown(query, showOnEmpty = false) {
    const dropdown = el("issuerDropdown");
    const q = query.trim().toLowerCase();
    if (!q && !showOnEmpty) {
      dropdown.classList.add("hidden");
      dropdown.innerHTML = "";
      return;
    }
    const matches = (q
      ? state.allAvailable.filter((iss) => iss.toLowerCase().includes(q))
      : state.allAvailable
    ).slice(0, 60);
    if (!matches.length) {
      dropdown.innerHTML = `<div class="dropdown-item">No matching issuers</div>`;
      dropdown.classList.remove("hidden");
      return;
    }
    dropdown.innerHTML = matches
      .map((iss) => {
        const sel = state.selectedIssuers.has(iss);
        return `<div class="dropdown-item ${sel ? "selected" : ""}" data-toggle="${escapeHtml(iss)}">
          <span>${escapeHtml(iss)}</span>
          <span>${sel ? "✓" : "+"}</span>
        </div>`;
      })
      .join("");
    dropdown.classList.remove("hidden");
  }

  function isMobileViewport() {
    return window.matchMedia("(max-width: 640px)").matches;
  }

  function plotlyLayoutBase(mobile = false) {
    const isDark = state.theme === "dark";
    return {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      dragmode: mobile ? false : "zoom",
      font: {
        family: "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
        color: isDark ? "#e6edf5" : "#111827",
        size: mobile ? 10 : 12,
      },
      xaxis: {
        gridcolor: isDark ? "#222e3f" : "#e5eaf1",
        linecolor: isDark ? "#2d3b50" : "#cbd5e1",
        zeroline: false,
        tickfont: { size: mobile ? 10 : 11 },
      },
      yaxis: {
        gridcolor: isDark ? "#222e3f" : "#e5eaf1",
        linecolor: isDark ? "#2d3b50" : "#cbd5e1",
        zeroline: false,
        tickfont: { size: mobile ? 10 : 11 },
      },
      legend: mobile
        ? {
            orientation: "h",
            yanchor: "top",
            y: -0.22,
            xanchor: "left",
            x: 0,
            font: { size: 10 },
          }
        : {
            orientation: "h",
            yanchor: "bottom",
            y: 1.02,
            xanchor: "left",
            x: 0,
          },
      margin: mobile ? { l: 44, r: 10, t: 14, b: 56 } : { l: 58, r: 20, t: 36, b: 48 },
    };
  }

  function renderTrends(filteredRows) {
    const df5y = filteredRows.filter((r) => r.tenor === "5Y");

    el("kpiIssuers").textContent = String(state.selectedIssuers.size);
    el("kpiPrints").textContent = df5y.length.toLocaleString();

    // Compute latest 5Y daily medians per issuer for KPI summary
    const dailyByIssuer = new Map();
    for (const r of df5y) {
      if (!dailyByIssuer.has(r.issuer)) dailyByIssuer.set(r.issuer, new Map());
      const dm = dailyByIssuer.get(r.issuer);
      if (!dm.has(r.date)) dm.set(r.date, []);
      dm.get(r.date).push(r.spread);
    }

    let widest = null;
    const coreMedians = [];
    for (const [issuer, dm] of dailyByIssuer.entries()) {
      const ds = [...dm.keys()].sort();
      const latestMed = median(dm.get(ds[ds.length - 1]));
      if (!widest || latestMed > widest.spread) widest = { issuer, spread: latestMed };
      if (state.coreSet.has(issuer)) coreMedians.push(latestMed);
    }
    el("kpiWidest").textContent = widest ? `${widest.issuer} (${fmtNum(widest.spread, 1)} bps)` : "—";
    el("kpiCoreMedian").textContent = coreMedians.length ? `${fmtNum(median(coreMedians), 1)} bps` : "—";

    const lineBox = el("chartLine");
    const lineEmpty = el("chartLineEmpty");
    const scatBox = el("chartScatter");
    const scatEmpty = el("chartScatterEmpty");

    if (state.selectedIssuers.size === 0) {
      lineBox.classList.add("hidden");
      scatBox.classList.add("hidden");
      lineEmpty.textContent = "Select at least one issuer in the sidebar watchlist.";
      scatEmpty.textContent = "Select at least one issuer in the sidebar watchlist.";
      lineEmpty.classList.remove("hidden");
      scatEmpty.classList.remove("hidden");
      return;
    }

    if (df5y.length === 0) {
      lineBox.classList.add("hidden");
      scatBox.classList.add("hidden");
      lineEmpty.textContent = "No 5Y prints match the current watchlist and filters.";
      scatEmpty.textContent = "No 5Y prints match the current watchlist and filters.";
      lineEmpty.classList.remove("hidden");
      scatEmpty.classList.remove("hidden");
      return;
    }

    lineBox.classList.remove("hidden");
    lineEmpty.classList.add("hidden");

    const lineTraces = [];
    const sortedIssuers = [...dailyByIssuer.keys()].sort((a, b) => a.localeCompare(b));
    for (const issuer of sortedIssuers) {
      const dm = dailyByIssuer.get(issuer);
      const dates = [...dm.keys()].sort();
      const ys = [];
      const custom = [];
      for (const d of dates) {
        const vals = dm.get(d);
        ys.push(Number(median(vals).toFixed(2)));
        custom.push(vals.length);
      }
      lineTraces.push({
        type: "scatter",
        mode: "lines+markers",
        name: issuer,
        x: dates,
        y: ys,
        customdata: custom,
        marker: { size: 6 },
        line: { width: 2 },
        hovertemplate: `<b>${escapeHtml(issuer)}</b>: %{y:,.1f} bps (%{customdata} trades)<extra></extra>`,
      });
    }

    const mobile = isMobileViewport();
    const base = plotlyLayoutBase(mobile);
    Plotly.react(
      lineBox,
      lineTraces,
      {
        ...base,
        hovermode: mobile ? "closest" : "x unified",
        xaxis: mobile ? base.xaxis : { ...base.xaxis, title: "Trade Date" },
        yaxis: mobile ? base.yaxis : { ...base.yaxis, title: "5Y Par Spread (bps)" },
      },
      { responsive: true, displaylogo: false, displayModeBar: !mobile }
    );

    const scatterRows = df5y.filter((r) => r.notionalM && r.notionalM > 0);
    if (scatterRows.length === 0) {
      scatBox.classList.add("hidden");
      scatEmpty.textContent = "No 5Y prints with positive reported notional match the current filters.";
      scatEmpty.classList.remove("hidden");
      return;
    }

    scatBox.classList.remove("hidden");
    scatEmpty.classList.add("hidden");

    const bySource = new Map();
    for (const r of scatterRows) {
      if (!bySource.has(r.source)) bySource.set(r.source, []);
      bySource.get(r.source).push(r);
    }

    const scatterType = scatterRows.length > 4000 ? "scattergl" : "scatter";
    const scatTraces = [];
    for (const [srcName, list] of bySource.entries()) {
      scatTraces.push({
        type: scatterType,
        mode: "markers",
        name: sourceLabel(srcName),
        x: list.map((r) => new Date(r.ts * 1000).toISOString()),
        y: list.map((r) => r.spread),
        customdata: list.map((r) => [
          r.issuer,
          r.coupon !== null ? `${r.coupon.toFixed(0)} bps` : "n/a",
          r.notionalM !== null ? `$${r.notionalM.toFixed(2)}M` : "n/a",
          r.isCapped ? "Yes (+)" : "No",
        ]),
        marker: {
          color: SOURCE_COLORS[srcName] || "#94a3b8",
          size: list.map((r) => Math.min(24, Math.max(6, 5 + Math.sqrt(r.notionalM || 1) * 2.2))),
          opacity: 0.78,
          line: { width: 0.7, color: "rgba(255,255,255,0.45)" },
        },
        hovertemplate:
          "<b>%{customdata[0]}</b><br>" +
          "Spread: %{y:,.1f} bps<br>" +
          "Notional: %{customdata[2]} (Capped: %{customdata[3]})<br>" +
          "Coupon: %{customdata[1]}<br>" +
          "Time: %{x}<extra>%{fullData.name}</extra>",
      });
    }

    Plotly.react(
      scatBox,
      scatTraces,
      {
        ...base,
        hovermode: "closest",
        xaxis: mobile ? base.xaxis : { ...base.xaxis, title: "Execution Time (UTC)" },
        yaxis: mobile ? base.yaxis : { ...base.yaxis, title: "Par Spread (bps)" },
      },
      { responsive: true, displaylogo: false, displayModeBar: !mobile }
    );
  }

  function renderSparkline(points, cardIdx) {
    if (!points || !points.length) {
      return `<div class="sparkline-empty">No daily series in window</div>`;
    }

    if (points.length === 1) {
      const p = points[0];
      const lbl = `${fmtShortDate(p.date)}: ${fmtNum(p.value, 1)} bps (${p.count} ${p.count === 1 ? "print" : "prints"})`;
      return `<div class="sparkline-wrap sparkline-single">
        <div class="sparkline-header">
          <span class="spark-label">1 trading day · ${escapeHtml(lbl)}</span>
        </div>
        <div class="sparkline-canvas">
          <svg class="sparkline-svg" viewBox="0 0 240 56" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(lbl)}">
            <line x1="6" y1="28" x2="234" y2="28" stroke="var(--border)" stroke-width="1" stroke-dasharray="3 3" />
            <circle cx="120" cy="28" r="3.5" fill="var(--accent)" />
          </svg>
        </div>
      </div>`;
    }

    const w = 240;
    const h = 56;
    const padX = 6;
    const padY = 6;
    const values = points.map((p) => p.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const isFlat = Math.abs(max - min) < 1e-9;

    const coords = points.map((p, idx) => {
      const x = padX + (idx / (points.length - 1)) * (w - 2 * padX);
      const y = isFlat ? h / 2 : h - padY - ((p.value - min) / (max - min)) * (h - 2 * padY);
      p._x = x;
      p._y = y;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

    const firstVal = values[0];
    const lastVal = values[values.length - 1];
    const stroke =
      lastVal - firstVal > 0.05
        ? "var(--danger)"
        : lastVal - firstVal < -0.05
        ? "var(--success)"
        : "var(--accent)";

    const gradId = `sparkGrad-${cardIdx}`;
    const lastPt = points[points.length - 1];
    const firstDate = fmtShortDate(points[0].date);
    const lastDate = fmtShortDate(lastPt.date);
    const defLabel = `${points.length}d daily median · ${firstDate}–${lastDate}`;
    const defRange = `${fmtNum(min, 0)}–${fmtNum(max, 0)} bps`;
    const areaPts = `${padX},${h - padY} ${coords.join(" ")} ${(w - padX).toFixed(1)},${h - padY}`;

    return `<div class="sparkline-wrap" data-spark-idx="${cardIdx}">
      <div class="sparkline-header">
        <span class="spark-label" data-default="${escapeHtml(defLabel)}">${escapeHtml(defLabel)}</span>
        <span class="spark-range" data-default="${escapeHtml(defRange)}">${escapeHtml(defRange)}</span>
      </div>
      <div class="sparkline-canvas">
        <svg class="sparkline-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(defLabel)} (${escapeHtml(defRange)})">
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${stroke}" stop-opacity="0.22" />
              <stop offset="100%" stop-color="${stroke}" stop-opacity="0" />
            </linearGradient>
          </defs>
          <line x1="${padX}" y1="${padY}" x2="${w - padX}" y2="${padY}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="2 3" opacity="0.7" />
          <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="2 3" opacity="0.7" />
          <polygon fill="url(#${gradId})" points="${areaPts}" />
          <polyline fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${coords.join(" ")}" />
          <circle cx="${lastPt._x.toFixed(1)}" cy="${lastPt._y.toFixed(1)}" r="2.6" fill="${stroke}" />
          <line class="spark-guide" x1="0" y1="${padY}" x2="0" y2="${h - padY}" />
          <circle class="spark-dot" cx="0" cy="0" r="3.6" fill="${stroke}" stroke="var(--bg-card)" stroke-width="1.5" />
        </svg>
        <div class="spark-tooltip" aria-hidden="true"></div>
      </div>
    </div>`;
  }

  function badgeHtml(issuer) {
    const badges = [];
    if (state.coreSet.has(issuer)) badges.push(`<span class="badge badge-core">Core AI</span>`);
    if (state.top10Worst.has(issuer)) badges.push(`<span class="badge badge-worst">Top 10 Worst</span>`);
    if (!badges.length) badges.push(`<span class="badge badge-custom">Custom</span>`);
    return badges.join("");
  }

  function badgeText(issuer) {
    const tags = [];
    if (state.coreSet.has(issuer)) tags.push("Core AI");
    if (state.top10Worst.has(issuer)) tags.push("Top 10 Worst");
    return tags.length ? tags.join(" · ") : "Custom";
  }

  function renderGrid(filteredRows) {
    const gridEl = el("cardsGrid");
    const emptyEl = el("gridEmpty");
    const tableHead = el("summaryTableHead");
    const tableBody = el("summaryTableBody");

    if (filteredRows.length === 0) {
      gridEl.innerHTML = "";
      emptyEl.textContent = "No prints match the current watchlist and filters.";
      emptyEl.classList.remove("hidden");
      tableHead.innerHTML = "";
      tableBody.innerHTML = "";
      state.tableRows = [];
      return;
    }

    const tenorChoice = el("primaryTenor").value;
    const priceMode = el("priceMode").value;
    const sortBy = el("sortGrid").value;
    const colsPerRow = Number(el("cardsPerRow").value) || 3;
    el("cardsPerRowVal").textContent = String(colsPerRow);
    gridEl.style.setProperty("--cols", String(colsPerRow));

    // Build latest print per (issuer, tenor) across all filteredRows for curve strip & summary table
    const latestByIssuerTenor = new Map();
    const issuerMeta = new Map();
    const availTenorSet = new Set();

    for (const r of filteredRows) {
      if (TENOR_ORDER.includes(r.tenor)) availTenorSet.add(r.tenor);

      if (!latestByIssuerTenor.has(r.issuer)) latestByIssuerTenor.set(r.issuer, new Map());
      const tm = latestByIssuerTenor.get(r.issuer);
      const prev = tm.get(r.tenor);
      if (!prev || r.ts >= prev.ts) tm.set(r.tenor, r);

      const m = issuerMeta.get(r.issuer) || { lastTs: -Infinity, count: 0, coupon: null };
      m.count += 1;
      if (r.ts >= m.lastTs) {
        m.lastTs = r.ts;
        m.coupon = r.coupon;
      }
      issuerMeta.set(r.issuer, m);
    }

    const availTenors = TENOR_ORDER.filter((t) => availTenorSet.has(t));
    const viewRows = tenorChoice === "ALL" ? filteredRows : filteredRows.filter((r) => r.tenor === tenorChoice);

    if (viewRows.length === 0) {
      gridEl.innerHTML = "";
      emptyEl.textContent = `No prints found for ${tenorChoice}.`;
      emptyEl.classList.remove("hidden");
    } else {
      emptyEl.classList.add("hidden");

      const byIssuer = new Map();
      for (const r of viewRows) {
        if (!byIssuer.has(r.issuer)) byIssuer.set(r.issuer, []);
        byIssuer.get(r.issuer).push(r);
      }

      const cards = [];
      for (const [issuer, grp] of byIssuer.entries()) {
        grp.sort((a, b) => a.ts - b.ts);
        const dailyMap = new Map();
        for (const r of grp) {
          if (!dailyMap.has(r.date)) dailyMap.set(r.date, []);
          dailyMap.get(r.date).push(r.spread);
        }
        const sortedDays = [...dailyMap.keys()].sort();
        const dailyMedians = sortedDays.map((d) => median(dailyMap.get(d)));

        const lastRow = grp[grp.length - 1];
        const headline = priceMode === "latest" ? lastRow.spread : dailyMedians[dailyMedians.length - 1];
        const prevDay = dailyMedians.length >= 2 ? dailyMedians[dailyMedians.length - 2] : NaN;
        const delta = Number.isFinite(prevDay) ? headline - prevDay : NaN;
        const sparkPoints = sortedDays.slice(-15).map((d) => {
          const vals = dailyMap.get(d);
          return { date: d, value: median(vals), count: vals.length };
        });

        const tm = latestByIssuerTenor.get(issuer) || new Map();
        const stripParts = [];
        for (const t of availTenors) {
          const entry = tm.get(t);
          if (entry) stripParts.push(`${t}: ${fmtNum(entry.spread, 0)}`);
        }

        cards.push({
          issuer,
          headline,
          delta,
          sparkPoints,
          lastTs: lastRow.ts,
          coupon: lastRow.coupon,
          source: lastRow.source,
          tenor: lastRow.tenor,
          trades: grp.length,
          strip: stripParts.join(" · "),
        });
      }

      if (sortBy === "spread_desc") cards.sort((a, b) => b.headline - a.headline);
      else if (sortBy === "spread_asc") cards.sort((a, b) => a.headline - b.headline);
      else if (sortBy === "recent") cards.sort((a, b) => b.lastTs - a.lastTs);
      else cards.sort((a, b) => a.issuer.localeCompare(b.issuer));

      state.sparkCards = cards.map((c) => c.sparkPoints);

      gridEl.innerHTML = cards
        .map((item, idx) => {
          let deltaHtml = "";
          if (Number.isFinite(item.delta)) {
            const cls = item.delta > 0.05 ? "delta-up" : item.delta < -0.05 ? "delta-down" : "delta-flat";
            const sign = item.delta >= 0 ? "+" : "";
            deltaHtml = `<span class="card-delta ${cls}">${sign}${fmtNum(item.delta, 1)} bps</span>`;
          }
          const cpnTxt = item.coupon !== null ? `${item.coupon.toFixed(0)}bp cpn` : "n/a cpn";
          return `<article class="spread-card">
            <div class="card-top">
              <div class="card-title">${escapeHtml(item.issuer)} (${escapeHtml(item.tenor)})</div>
              <div class="badge-group">${badgeHtml(item.issuer)}</div>
            </div>
            <div class="card-metric-row">
              <span class="card-spread">${fmtNum(item.headline, 1)} bps</span>
              ${deltaHtml}
            </div>
            ${renderSparkline(item.sparkPoints, idx)}
            <div class="card-meta">Last: ${fmtUtc(item.lastTs)} · ${cpnTxt} · ${item.trades} prints <span class="nowrap">(${escapeHtml(sourceLabel(item.source))})</span></div>
            ${item.strip ? `<div class="card-strip">Curve (bps): ${escapeHtml(item.strip)}</div>` : ""}
          </article>`;
        })
        .join("");
    }

    // Build summary table rows
    const tableRows = [];
    for (const [issuer, meta] of issuerMeta.entries()) {
      const tm = latestByIssuerTenor.get(issuer) || new Map();
      const row = {
        issuer,
        group: badgeText(issuer),
        coupon_bps: meta.coupon !== null ? Number(meta.coupon.toFixed(1)) : null,
        total_prints: meta.count,
        last_trade_ts: meta.lastTs,
        last_trade: fmtUtc(meta.lastTs, true),
      };
      for (const t of availTenors) {
        const entry = tm.get(t);
        row[t] = entry ? Number(entry.spread.toFixed(1)) : null;
      }
      tableRows.push(row);
    }

    state.tableRows = tableRows;
    state.tableTenors = availTenors;
    if (state.tableSort.col === "5Y" && !availTenors.includes("5Y") && availTenors.length) {
      state.tableSort.col = availTenors[0];
    }
    renderSummaryTable();
  }

  function renderSummaryTable() {
    const { tableRows, tableTenors, tableSort } = state;
    const cols = [
      { key: "issuer", label: "Issuer", num: false, cls: "issuer-col" },
      { key: "group", label: "Group", num: false },
      ...tableTenors.map((t) => ({ key: t, label: t, num: true })),
      { key: "coupon_bps", label: "Coupon (bps)", num: true },
      { key: "total_prints", label: "Prints", num: true },
      { key: "last_trade_ts", label: "Last Trade", num: false },
    ];

    const sorted = [...tableRows].sort((a, b) => {
      const va = a[tableSort.col];
      const vb = b[tableSort.col];
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      if (typeof va === "string" && typeof vb === "string") {
        return tableSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      return tableSort.asc ? va - vb : vb - va;
    });

    el("summaryTableHead").innerHTML = `<tr>${cols
      .map((c) => {
        const arrow = tableSort.col === c.key ? (tableSort.asc ? " ▲" : " ▼") : "";
        const thCls = [c.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
        return `<th class="${thCls}" data-sort="${escapeHtml(c.key)}">${escapeHtml(c.label)}${arrow}</th>`;
      })
      .join("")}</tr>`;

    el("summaryTableBody").innerHTML = sorted
      .map((r) => {
        const cells = cols.map((c) => {
          if (c.key === "issuer") return `<td class="issuer-col">${escapeHtml(r.issuer)}</td>`;
          if (c.key === "last_trade_ts") return `<td>${escapeHtml(r.last_trade)}</td>`;
          if (c.num) {
            const val = r[c.key];
            const dec = c.key === "total_prints" || c.key === "coupon_bps" ? 0 : 1;
            return `<td class="num">${val !== null && val !== undefined ? fmtNum(val, dec) : "—"}</td>`;
          }
          return `<td>${escapeHtml(r[c.key])}</td>`;
        });
        return `<tr>${cells.join("")}</tr>`;
      })
      .join("");
  }

  function exportSummaryCsv() {
    if (!state.tableRows.length) return;
    const headers = ["Issuer", "Group", ...state.tableTenors, "Coupon (bps)", "Prints", "Last Trade"];
    const lines = [headers.join(",")];
    for (const r of state.tableRows) {
      const vals = [
        `"${String(r.issuer).replace(/"/g, '""')}"`,
        `"${String(r.group).replace(/"/g, '""')}"`,
        ...state.tableTenors.map((t) => (r[t] !== null && r[t] !== undefined ? r[t] : "")),
        r.coupon_bps !== null && r.coupon_bps !== undefined ? r.coupon_bps : "",
        r.total_prints,
        `"${r.last_trade}"`,
      ];
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dtcc_cds_summary_${state.raw?.meta?.max_date || "latest"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function classifyTier(spread) {
    if (spread === null || spread === undefined || !Number.isFinite(spread)) {
      return { tier: "N/A", tierCls: "tier-na", tierKey: "na", tierRank: 0 };
    }
    if (spread < 100) return { tier: "IG", tierCls: "tier-ig", tierKey: "ig", tierRank: 1 };
    if (spread < 350) return { tier: "Crossover", tierCls: "tier-xo", tierKey: "xo", tierRank: 2 };
    if (spread < 1000) return { tier: "High Yield", tierCls: "tier-hy", tierKey: "hy", tierRank: 3 };
    return { tier: "Distressed", tierCls: "tier-dist", tierKey: "dist", tierRank: 4 };
  }

  function buildDatabaseRows(cleanRows) {
    const byIssuer = new Map();
    const availTenorSet = new Set();

    for (const r of cleanRows) {
      if (TENOR_ORDER.includes(r.tenor)) availTenorSet.add(r.tenor);
      let acc = byIssuer.get(r.issuer);
      if (!acc) {
        acc = {
          byTenorDate: new Map(),
          lastTs: -Infinity,
          lastSpread: null,
          count: 0,
          volumeM: 0,
          hasCapped: false,
          srcCounts: new Map(),
        };
        byIssuer.set(r.issuer, acc);
      }
      acc.count += 1;
      if (r.notionalM && r.notionalM > 0) acc.volumeM += r.notionalM;
      if (r.isCapped) acc.hasCapped = true;
      acc.srcCounts.set(r.source, (acc.srcCounts.get(r.source) || 0) + 1);
      if (r.ts >= acc.lastTs) {
        acc.lastTs = r.ts;
        acc.lastSpread = r.spread;
      }

      if (TENOR_ORDER.includes(r.tenor)) {
        if (!acc.byTenorDate.has(r.tenor)) acc.byTenorDate.set(r.tenor, new Map());
        const dm = acc.byTenorDate.get(r.tenor);
        if (!dm.has(r.date)) dm.set(r.date, []);
        dm.get(r.date).push(r.spread);
      }
    }

    const availTenors = TENOR_ORDER.filter((t) => availTenorSet.has(t));
    const rows = [];

    for (const [issuer, acc] of byIssuer.entries()) {
      const row = {
        issuer,
        group: badgeText(issuer),
        chg5y: null,
        volumeM: Number(acc.volumeM.toFixed(2)),
        hasCapped: acc.hasCapped,
        total_prints: acc.count,
        primary_source: "",
        last_trade_ts: acc.lastTs,
        last_trade: fmtUtc(acc.lastTs, true),
      };

      let bestSrc = "";
      let bestSrcCnt = -1;
      for (const [sName, cnt] of acc.srcCounts.entries()) {
        if (cnt > bestSrcCnt) {
          bestSrcCnt = cnt;
          bestSrc = sName;
        }
      }
      row.primary_source = sourceLabel(bestSrc);

      for (const t of availTenors) {
        const dm = acc.byTenorDate.get(t);
        if (!dm || dm.size === 0) {
          row[t] = null;
          continue;
        }
        const sortedDays = [...dm.keys()].sort();
        const dailyMedians = sortedDays.map((d) => median(dm.get(d)));
        const latestMed = dailyMedians[dailyMedians.length - 1];
        row[t] = Number.isFinite(latestMed) ? Number(latestMed.toFixed(1)) : null;
        if (t === "5Y" && dailyMedians.length >= 2) {
          const prevMed = dailyMedians[dailyMedians.length - 2];
          if (Number.isFinite(latestMed) && Number.isFinite(prevMed)) {
            row.chg5y = Number((latestMed - prevMed).toFixed(1));
          }
        }
      }

      const refSpread = row["5Y"] !== undefined && row["5Y"] !== null ? row["5Y"] : acc.lastSpread;
      Object.assign(row, classifyTier(refSpread));
      rows.push(row);
    }

    state.dbAllRows = rows;
    state.dbTenors = availTenors;
    if (state.dbSort.col === "5Y" && !availTenors.includes("5Y") && availTenors.length) {
      state.dbSort.col = availTenors[0];
    }
  }

  function renderDatabaseView() {
    const cleanRows = state.cleanRows || [];
    buildDatabaseRows(cleanRows);

    const searchQ = (el("dbSearch")?.value || "").trim().toLowerCase();
    const groupFilter = el("dbGroupFilter")?.value || "all";
    const minPrints = Math.max(1, Number(el("dbMinPrints")?.value) || 1);

    const filtered = state.dbAllRows.filter((r) => {
      if (searchQ && !r.issuer.toLowerCase().includes(searchQ)) return false;
      if (r.total_prints < minPrints) return false;
      if (groupFilter === "watched" && !state.selectedIssuers.has(r.issuer)) return false;
      if (groupFilter === "core" && !state.coreSet.has(r.issuer)) return false;
      if (groupFilter === "top10" && !state.top10Worst.has(r.issuer)) return false;
      if ((groupFilter === "ig" || groupFilter === "xo" || groupFilter === "hy" || groupFilter === "dist") && r.tierKey !== groupFilter) {
        return false;
      }
      return true;
    });

    state.dbFilteredRows = filtered;

    el("dbKpiIssuers").textContent = filtered.length.toLocaleString();
    const filteredPrints = filtered.reduce((acc, r) => acc + r.total_prints, 0);
    el("dbKpiPrints").textContent = filteredPrints.toLocaleString();
    const spreads5y = filtered.map((r) => r["5Y"]).filter((v) => v !== null && v !== undefined && Number.isFinite(v));
    el("dbKpiMedian5y").textContent = spreads5y.length ? `${fmtNum(median(spreads5y), 1)} bps` : "—";
    el("dbKpiWatched").textContent = `${state.selectedIssuers.size.toLocaleString()} selected`;

    renderDatabaseTable();
  }

  function renderDatabaseTable() {
    const { dbFilteredRows, dbTenors, dbSort } = state;
    const cols = [
      { key: "watched", label: "Watchlist", num: false, cls: "watch-col" },
      { key: "issuer", label: "Issuer", num: false, cls: "issuer-col" },
      { key: "tierRank", label: "Group / Tier", num: false },
      ...dbTenors.map((t) => ({ key: t, label: t, num: true })),
      { key: "chg5y", label: "5Y 1D Chg", num: true },
      { key: "volumeM", label: "Volume ($M)", num: true },
      { key: "total_prints", label: "Prints", num: true },
      { key: "primary_source", label: "Primary Source", num: false },
      { key: "last_trade_ts", label: "Last Trade", num: false },
    ];

    const sorted = [...dbFilteredRows].sort((a, b) => {
      let va = dbSort.col === "watched" ? (state.selectedIssuers.has(a.issuer) ? 1 : 0) : a[dbSort.col];
      let vb = dbSort.col === "watched" ? (state.selectedIssuers.has(b.issuer) ? 1 : 0) : b[dbSort.col];
      const aNull = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
      const bNull = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
      if (aNull && bNull) return a.issuer.localeCompare(b.issuer);
      if (aNull) return 1;
      if (bNull) return -1;
      if (typeof va === "string" && typeof vb === "string") {
        return dbSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      if (va === vb) return a.issuer.localeCompare(b.issuer);
      return dbSort.asc ? va - vb : vb - va;
    });

    state.dbFilteredRows = sorted;

    const pageSize = Number(el("dbPageSize")?.value) || 0;
    const totalRows = sorted.length;
    const totalPages = pageSize > 0 ? Math.max(1, Math.ceil(totalRows / pageSize)) : 1;
    state.dbPage = Math.min(Math.max(1, state.dbPage), totalPages);

    const startIdx = pageSize > 0 ? (state.dbPage - 1) * pageSize : 0;
    const endIdx = pageSize > 0 ? Math.min(totalRows, startIdx + pageSize) : totalRows;
    const pageRows = sorted.slice(startIdx, endIdx);

    el("dbResultMeta").textContent =
      totalRows === 0
        ? "All Issuers (0 matching)"
        : `Showing ${startIdx + 1}–${endIdx} of ${totalRows.toLocaleString()} Issuers`;
    el("dbPageInfo").textContent = `Page ${state.dbPage} of ${totalPages}`;
    el("dbPrevPage").disabled = state.dbPage <= 1;
    el("dbNextPage").disabled = state.dbPage >= totalPages;

    const thead = el("dbTableHead");
    const tbody = el("dbTableBody");
    const emptyEl = el("dbEmpty");

    if (totalRows === 0) {
      thead.innerHTML = "";
      tbody.innerHTML = "";
      emptyEl.textContent = "No issuers match the current Database and sidebar filters.";
      emptyEl.classList.remove("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    thead.innerHTML = `<tr>${cols
      .map((c) => {
        const arrow = dbSort.col === c.key ? (dbSort.asc ? " ▲" : " ▼") : "";
        const thCls = [c.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
        const lblHtml =
          c.key === "watched"
            ? `<span class="desktop-inline">Watchlist</span><span class="mobile-inline" title="Watchlist">✓</span>${arrow}`
            : `${escapeHtml(c.label)}${arrow}`;
        return `<th class="${thCls}" data-dbsort="${escapeHtml(c.key)}">${lblHtml}</th>`;
      })
      .join("")}</tr>`;

    tbody.innerHTML = pageRows
      .map((r) => {
        const isWatched = state.selectedIssuers.has(r.issuer);
        const groupBadges = [];
        if (state.coreSet.has(r.issuer)) groupBadges.push(`<span class="badge badge-core">Core AI</span>`);
        if (state.top10Worst.has(r.issuer)) groupBadges.push(`<span class="badge badge-worst">Top 10 Worst</span>`);
        groupBadges.push(`<span class="badge ${r.tierCls}">${escapeHtml(r.tier)}</span>`);

        let chgCell = `<td class="num">—</td>`;
        if (r.chg5y !== null && Number.isFinite(r.chg5y)) {
          const chgCls = r.chg5y > 0.05 ? "delta-up" : r.chg5y < -0.05 ? "delta-down" : "delta-flat";
          const sign = r.chg5y >= 0 ? "+" : "";
          chgCell = `<td class="num"><span class="card-delta ${chgCls}">${sign}${fmtNum(r.chg5y, 1)}</span></td>`;
        }

        const volTxt = r.volumeM > 0 ? `$${fmtNum(r.volumeM, 1)}M${r.hasCapped ? "+" : ""}` : "—";

        const tenorCells = dbTenors
          .map((t) => `<td class="num">${r[t] !== null && r[t] !== undefined ? fmtNum(r[t], 1) : "—"}</td>`)
          .join("");

        const refVal = r["5Y"] !== null && r["5Y"] !== undefined ? `5Y: ${fmtNum(r["5Y"], 1)} bps` : "5Y: —";

        return `<tr class="${isWatched ? "is-watched" : ""}">
          <td class="watch-col"><input type="checkbox" class="db-watch-cb" data-issuer="${escapeHtml(r.issuer)}" ${isWatched ? "checked" : ""} aria-label="Watch ${escapeHtml(r.issuer)}" /></td>
          <td class="issuer-col"><div class="issuer-name">${escapeHtml(r.issuer)}</div><div class="mobile-issuer-sub">${escapeHtml(refVal)} · <span class="sub-tier ${r.tierCls}">${escapeHtml(r.tier)}</span></div></td>
          <td><div class="badge-group" style="justify-content:flex-start">${groupBadges.join("")}</div></td>
          ${tenorCells}
          ${chgCell}
          <td class="num">${escapeHtml(volTxt)}</td>
          <td class="num">${r.total_prints.toLocaleString()}</td>
          <td>${escapeHtml(r.primary_source)}</td>
          <td>${escapeHtml(r.last_trade)}</td>
        </tr>`;
      })
      .join("");
  }

  function exportDatabaseCsv() {
    if (!state.dbFilteredRows.length) return;
    const headers = [
      "Watchlist",
      "Issuer",
      "Group",
      "Credit Tier",
      ...state.dbTenors,
      "5Y 1D Chg",
      "Volume ($M)",
      "Prints",
      "Primary Source",
      "Last Trade",
    ];
    const lines = [headers.join(",")];
    for (const r of state.dbFilteredRows) {
      const vals = [
        state.selectedIssuers.has(r.issuer) ? "Yes" : "No",
        `"${String(r.issuer).replace(/"/g, '""')}"`,
        `"${String(r.group).replace(/"/g, '""')}"`,
        `"${String(r.tier).replace(/"/g, '""')}"`,
        ...state.dbTenors.map((t) => (r[t] !== null && r[t] !== undefined ? r[t] : "")),
        r.chg5y !== null && r.chg5y !== undefined ? r.chg5y : "",
        r.volumeM > 0 ? r.volumeM : "",
        r.total_prints,
        `"${String(r.primary_source).replace(/"/g, '""')}"`,
        `"${r.last_trade}"`,
      ];
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dtcc_cds_database_${state.raw?.meta?.max_date || "latest"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function renderActiveView() {
    if (!state.raw) return;
    const filtered = computeFilteredData();
    if (state.activeTab === "trends") {
      renderTrends(filtered);
      requestAnimationFrame(() => {
        if (window.Plotly) {
          if (!el("chartLine").classList.contains("hidden")) Plotly.Plots.resize(el("chartLine"));
          if (!el("chartScatter").classList.contains("hidden")) Plotly.Plots.resize(el("chartScatter"));
        }
      });
    } else if (state.activeTab === "grid") {
      renderGrid(filtered);
    } else {
      renderDatabaseView();
    }
  }

  function switchTab(tab, updateHash = true) {
    state.activeTab = tab === "grid" ? "grid" : tab === "database" ? "database" : "trends";
    el("tabBtnTrends").classList.toggle("active", state.activeTab === "trends");
    el("tabBtnGrid").classList.toggle("active", state.activeTab === "grid");
    el("tabBtnDatabase").classList.toggle("active", state.activeTab === "database");
    el("viewTrends").classList.toggle("hidden", state.activeTab !== "trends");
    el("viewGrid").classList.toggle("hidden", state.activeTab !== "grid");
    el("viewDatabase").classList.toggle("hidden", state.activeTab !== "database");
    if (updateHash) {
      history.replaceState(null, "", `#${state.activeTab}`);
    }
    renderActiveView();
  }

  function bindEvents() {
    el("tabBtnTrends").addEventListener("click", () => switchTab("trends"));
    el("tabBtnGrid").addEventListener("click", () => switchTab("grid"));
    el("tabBtnDatabase").addEventListener("click", () => switchTab("database"));
    window.addEventListener("hashchange", () => {
      const h = location.hash.replace("#", "");
      if (h === "grid" || h === "trends" || h === "database") switchTab(h, false);
    });

    el("themeToggle").addEventListener("click", () => {
      applyTheme(state.theme === "dark" ? "light" : "dark");
    });

    // Mobile sidebar drawer
    const closeSidebar = () => {
      el("sidebar").classList.remove("open");
      el("sidebarBackdrop").classList.add("hidden");
      document.body.classList.remove("drawer-open");
    };
    el("sidebarToggle").addEventListener("click", () => {
      el("sidebar").classList.add("open");
      el("sidebarBackdrop").classList.remove("hidden");
      document.body.classList.add("drawer-open");
    });
    el("sidebarClose").addEventListener("click", closeSidebar);
    el("sidebarBackdrop").addEventListener("click", closeSidebar);

    let lastMobile = isMobileViewport();
    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        const nowMobile = isMobileViewport();
        if (nowMobile !== lastMobile) {
          lastMobile = nowMobile;
          if (!nowMobile) closeSidebar();
          if (state.raw && state.activeTab === "trends") {
            renderActiveView();
            return;
          }
        }
        if (window.Plotly && state.activeTab === "trends") {
          if (!el("chartLine").classList.contains("hidden")) Plotly.Plots.resize(el("chartLine"));
          if (!el("chartScatter").classList.contains("hidden")) Plotly.Plots.resize(el("chartScatter"));
        }
      }, 150);
    });

    // Filter controls
    for (const id of ["outlierCap", "lookbackSelect", "hideAmbiguous", "hideCappedUfro", "minPrintsTop10"]) {
      el(id).addEventListener("change", renderActiveView);
    }

    document.querySelectorAll('input[name="preset"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        state.manualOverride = false;
        renderActiveView();
      });
    });

    el("resetWatchlistBtn").addEventListener("click", () => {
      state.manualOverride = false;
      renderActiveView();
    });

    el("clearWatchlistBtn").addEventListener("click", () => {
      state.manualOverride = true;
      state.selectedIssuers.clear();
      renderActiveView();
    });

    el("selectedPills").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-remove]");
      if (!btn) return;
      state.manualOverride = true;
      state.selectedIssuers.delete(btn.getAttribute("data-remove"));
      renderActiveView();
    });

    const searchInput = el("issuerSearch");
    searchInput.addEventListener("input", () => renderIssuerDropdown(searchInput.value, true));
    searchInput.addEventListener("focus", () => renderIssuerDropdown(searchInput.value, true));
    searchInput.addEventListener("click", () => renderIssuerDropdown(searchInput.value, true));
    searchInput.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      const q = searchInput.value.trim().toLowerCase();
      if (!q) return;
      const firstMatch = state.allAvailable.find((iss) => iss.toLowerCase().includes(q));
      if (!firstMatch) return;
      state.manualOverride = true;
      if (state.selectedIssuers.has(firstMatch)) state.selectedIssuers.delete(firstMatch);
      else state.selectedIssuers.add(firstMatch);
      renderIssuerDropdown(searchInput.value, true);
      renderActiveView();
    });

    el("issuerDropdown").addEventListener("mousedown", (ev) => ev.preventDefault());
    el("issuerDropdown").addEventListener("click", (ev) => {
      ev.stopPropagation();
      const item = ev.target.closest(".dropdown-item[data-toggle]");
      if (!item) return;
      const iss = item.getAttribute("data-toggle");
      state.manualOverride = true;
      if (state.selectedIssuers.has(iss)) state.selectedIssuers.delete(iss);
      else state.selectedIssuers.add(iss);
      renderIssuerDropdown(searchInput.value, true);
      renderActiveView();
    });

    document.addEventListener("click", (ev) => {
      if (!ev.target.closest(".search-wrap")) {
        el("issuerDropdown").classList.add("hidden");
      }
    });

    for (const id of ["primaryTenor", "priceMode", "sortGrid", "cardsPerRow"]) {
      el(id).addEventListener("input", renderActiveView);
      el(id).addEventListener("change", renderActiveView);
    }

    const cardsGridEl = el("cardsGrid");
    let activeSparkWrap = null;

    function resetSparkWrap(wrap) {
      if (!wrap) return;
      wrap.classList.remove("is-hovering");
      const lbl = wrap.querySelector(".spark-label");
      const rng = wrap.querySelector(".spark-range");
      if (lbl && lbl.dataset.default) lbl.textContent = lbl.dataset.default;
      if (rng && rng.dataset.default) {
        rng.textContent = rng.dataset.default;
        rng.className = "spark-range";
      }
    }

    function updateSparkHover(wrap, clientX) {
      const idx = Number(wrap.getAttribute("data-spark-idx"));
      const pts = state.sparkCards[idx];
      if (!pts || pts.length < 2) return;
      const svg = wrap.querySelector(".sparkline-svg");
      if (!svg) return;
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;

      const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
      const pIdx = Math.round(ratio * (pts.length - 1));
      const pt = pts[pIdx];
      const prevPt = pIdx > 0 ? pts[pIdx - 1] : null;
      const chg = prevPt ? pt.value - prevPt.value : null;

      wrap.classList.add("is-hovering");
      const guide = wrap.querySelector(".spark-guide");
      const dot = wrap.querySelector(".spark-dot");
      if (guide) {
        guide.setAttribute("x1", pt._x.toFixed(1));
        guide.setAttribute("x2", pt._x.toFixed(1));
      }
      if (dot) {
        dot.setAttribute("cx", pt._x.toFixed(1));
        dot.setAttribute("cy", pt._y.toFixed(1));
      }

      const dStr = fmtShortDate(pt.date);
      const printStr = `${pt.count} ${pt.count === 1 ? "print" : "prints"}`;
      const lbl = wrap.querySelector(".spark-label");
      if (lbl) {
        lbl.innerHTML = `<strong>${escapeHtml(dStr)}</strong> · ${fmtNum(pt.value, 1)} bps (${printStr})`;
      }

      const rng = wrap.querySelector(".spark-range");
      let chgTxt = "Start";
      let chgCls = "delta-flat";
      if (chg !== null && Number.isFinite(chg)) {
        const sign = chg >= 0 ? "+" : "";
        chgTxt = `${sign}${fmtNum(chg, 1)} vs prev`;
        chgCls = chg > 0.05 ? "delta-up" : chg < -0.05 ? "delta-down" : "delta-flat";
      }
      if (rng) {
        rng.textContent = chgTxt;
        rng.className = `spark-range ${chgCls}`;
      }

      const tip = wrap.querySelector(".spark-tooltip");
      if (tip) {
        const chgPill =
          chg !== null && Number.isFinite(chg)
            ? ` · <span class="${chgCls}">${chg >= 0 ? "+" : ""}${fmtNum(chg, 1)} bps</span>`
            : "";
        tip.innerHTML = `<strong>${escapeHtml(dStr)}</strong>: ${fmtNum(pt.value, 1)} bps (${printStr})${chgPill}`;
        const canvasW = svg.clientWidth || rect.width;
        const tipW = tip.offsetWidth || 160;
        const rawPx = (pt._x / 240) * canvasW;
        const half = tipW / 2 + 4;
        const clampedPx = canvasW > tipW + 8 ? Math.min(canvasW - half, Math.max(half, rawPx)) : canvasW / 2;
        tip.style.left = `${clampedPx.toFixed(1)}px`;
      }
    }

    cardsGridEl.addEventListener("pointermove", (ev) => {
      const wrap = ev.target.closest(".sparkline-wrap[data-spark-idx]");
      if (activeSparkWrap && activeSparkWrap !== wrap) {
        resetSparkWrap(activeSparkWrap);
      }
      activeSparkWrap = wrap;
      if (wrap) updateSparkHover(wrap, ev.clientX);
    });

    cardsGridEl.addEventListener("pointerdown", (ev) => {
      const wrap = ev.target.closest(".sparkline-wrap[data-spark-idx]");
      if (wrap) {
        activeSparkWrap = wrap;
        updateSparkHover(wrap, ev.clientX);
      }
    });

    cardsGridEl.addEventListener("pointerleave", () => {
      resetSparkWrap(activeSparkWrap);
      activeSparkWrap = null;
    });

    cardsGridEl.addEventListener("pointercancel", () => {
      resetSparkWrap(activeSparkWrap);
      activeSparkWrap = null;
    });

    document.addEventListener("pointerdown", (ev) => {
      if (activeSparkWrap && !ev.target.closest(".sparkline-wrap[data-spark-idx]")) {
        resetSparkWrap(activeSparkWrap);
        activeSparkWrap = null;
      }
    });

    el("summaryTableHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("th[data-sort]");
      if (!th) return;
      const key = th.getAttribute("data-sort");
      if (state.tableSort.col === key) state.tableSort.asc = !state.tableSort.asc;
      else {
        state.tableSort.col = key;
        state.tableSort.asc = key === "issuer" || key === "group";
      }
      renderSummaryTable();
    });

    el("exportCsvBtn").addEventListener("click", exportSummaryCsv);

    // Database page controls
    el("dbSearch").addEventListener("input", () => {
      state.dbPage = 1;
      renderDatabaseView();
    });
    for (const id of ["dbGroupFilter", "dbMinPrints", "dbPageSize"]) {
      el(id).addEventListener("change", () => {
        state.dbPage = 1;
        renderDatabaseView();
      });
    }
    el("dbPrevPage").addEventListener("click", () => {
      if (state.dbPage > 1) {
        state.dbPage -= 1;
        renderDatabaseTable();
      }
    });
    el("dbNextPage").addEventListener("click", () => {
      state.dbPage += 1;
      renderDatabaseTable();
    });
    el("dbTableHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("th[data-dbsort]");
      if (!th) return;
      const key = th.getAttribute("data-dbsort");
      if (state.dbSort.col === key) state.dbSort.asc = !state.dbSort.asc;
      else {
        state.dbSort.col = key;
        state.dbSort.asc = key === "issuer" || key === "primary_source";
      }
      state.dbPage = 1;
      renderDatabaseTable();
    });
    el("dbTableBody").addEventListener("change", (ev) => {
      const cb = ev.target.closest(".db-watch-cb");
      if (!cb) return;
      const iss = cb.getAttribute("data-issuer");
      if (!iss) return;
      state.manualOverride = true;
      if (cb.checked) state.selectedIssuers.add(iss);
      else state.selectedIssuers.delete(iss);
      renderWatchlistControls();
      const tr = cb.closest("tr");
      if (tr) tr.classList.toggle("is-watched", cb.checked);
      if (el("dbGroupFilter").value === "watched" || state.dbSort.col === "watched") {
        renderDatabaseView();
      }
    });
    el("exportDbCsvBtn").addEventListener("click", exportDatabaseCsv);

    el("refreshBtn").addEventListener("click", triggerLiveSliceRefresh);
    el("refreshSettingsBtn").addEventListener("click", () => openRefreshModal(""));
    el("refreshModalClose").addEventListener("click", closeRefreshModal);
    el("refreshModal").addEventListener("click", (ev) => {
      if (ev.target === el("refreshModal")) closeRefreshModal();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      if (!el("refreshModal").classList.contains("hidden")) {
        closeRefreshModal();
      } else if (el("sidebar").classList.contains("open")) {
        closeSidebar();
      }
    });
    el("saveTokenRefreshBtn").addEventListener("click", () => {
      const tok = el("ghTokenInput").value.trim();
      if (!tok) {
        showRefreshModalMsg("Please paste a GitHub token with Actions: Read and write permission.", false);
        return;
      }
      localStorage.setItem(GH_TOKEN_KEY, tok);
      closeRefreshModal();
      triggerLiveSliceRefresh();
    });
    el("clearTokenBtn").addEventListener("click", () => {
      localStorage.removeItem(GH_TOKEN_KEY);
      el("ghTokenInput").value = "";
      showRefreshModalMsg("Saved token cleared from browser storage.", true);
    });
    el("reloadDataNowBtn").addEventListener("click", async () => {
      closeRefreshModal();
      try {
        await reloadDatasetFromServer();
      } catch (err) {
        const banner = el("errorBanner");
        banner.textContent = `Reload failed: ${err.message}`;
        banner.classList.remove("hidden");
      }
    });
  }

  let refreshInFlight = false;

  function showRefreshModalMsg(msg, isInfo = false) {
    const box = el("refreshModalMsg");
    if (!msg) {
      box.classList.add("hidden");
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.classList.toggle("info", isInfo);
    box.classList.remove("hidden");
  }

  function openRefreshModal(msg = "") {
    const saved = localStorage.getItem(GH_TOKEN_KEY) || "";
    el("ghTokenInput").value = saved;
    showRefreshModalMsg(msg, false);
    el("refreshModal").classList.remove("hidden");
    if (!saved) el("ghTokenInput").focus();
  }

  function closeRefreshModal() {
    el("refreshModal").classList.add("hidden");
  }

  function setRefreshBtnState(text, loading) {
    const btn = el("refreshBtn");
    btn.textContent = text;
    btn.disabled = loading;
    btn.classList.toggle("loading", loading);
  }

  async function reloadDatasetFromServer() {
    const resp = await fetch(`data/cds_data.json?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const json = await resp.json();
    unpackDataset(json);
    renderActiveView();
    return json;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function triggerLiveSliceRefresh() {
    if (refreshInFlight) return;
    const token = localStorage.getItem(GH_TOKEN_KEY);
    if (!token) {
      openRefreshModal("");
      return;
    }

    refreshInFlight = true;
    el("errorBanner").classList.add("hidden");
    const prevGen = state.raw?.meta?.generated_at || "";
    const dispatchTime = Date.now();
    const headers = {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    };

    try {
      setRefreshBtnState("⏳ Triggering…", true);
      const dispResp = await fetch(
        `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${GH_WORKFLOW}/dispatches`,
        {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify({ ref: "main", inputs: { mode: "slices" } }),
        }
      );

      if (dispResp.status === 401 || dispResp.status === 403) {
        setRefreshBtnState("↻ Refresh Live", false);
        openRefreshModal("GitHub rejected the token (401/403). Ensure it has 'Actions: Read and write' on kawaskijt/DTCC_CDS.");
        return;
      }
      if (!dispResp.ok) {
        throw new Error(`Dispatch failed with HTTP ${dispResp.status}`);
      }

      let matchedRun = null;
      const deadline = dispatchTime + 240_000;
      while (Date.now() < deadline) {
        await sleep(5000);
        const elapsed = Math.round((Date.now() - dispatchTime) / 1000);
        const runsResp = await fetch(
          `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${GH_WORKFLOW}/runs?event=workflow_dispatch&per_page=5`,
          { headers, cache: "no-store" }
        );
        if (runsResp.ok) {
          const runsJson = await runsResp.json();
          const runs = runsJson.workflow_runs || [];
          matchedRun =
            runs.find((r) => Date.parse(r.created_at) >= dispatchTime - 15_000) ||
            matchedRun;
        }

        if (!matchedRun || matchedRun.status === "queued" || matchedRun.status === "waiting") {
          setRefreshBtnState(`⚙️ Queued (${elapsed}s)…`, true);
          continue;
        }
        if (matchedRun.status === "in_progress") {
          setRefreshBtnState(`⚙️ Pulling Slices (${elapsed}s)…`, true);
          continue;
        }
        if (matchedRun.status === "completed") {
          if (matchedRun.conclusion !== "success") {
            const banner = el("errorBanner");
            banner.innerHTML = `Live slice workflow finished with status "${escapeHtml(matchedRun.conclusion || "failed")}". <a href="${escapeHtml(matchedRun.html_url)}" target="_blank" rel="noopener noreferrer">View run logs ↗</a>`;
            banner.classList.remove("hidden");
            setRefreshBtnState("↻ Refresh Live", false);
            return;
          }
          break;
        }
      }

      if (!matchedRun || matchedRun.status !== "completed") {
        throw new Error("Timed out waiting for GitHub Actions workflow to finish.");
      }

      setRefreshBtnState("🚀 Updating UI…", true);
      let updated = false;
      for (let attempt = 0; attempt < 8; attempt++) {
        try {
          const fresh = await reloadDatasetFromServer();
          if (fresh?.meta?.generated_at && fresh.meta.generated_at !== prevGen) {
            updated = true;
            break;
          }
        } catch (_) {
          // Retry briefly while Pages CDN propagates
        }
        await sleep(4000);
      }

      setRefreshBtnState(updated ? "✅ Live Updated!" : "✅ Deployed (Reloading)", false);
      setTimeout(() => setRefreshBtnState("↻ Refresh Live", false), 4000);
    } catch (err) {
      const banner = el("errorBanner");
      banner.textContent = `Live refresh error: ${err.message}`;
      banner.classList.remove("hidden");
      setRefreshBtnState("↻ Refresh Live", false);
    } finally {
      refreshInFlight = false;
    }
  }

  async function init() {
    applyTheme(state.theme);
    bindEvents();

    const initialHash = location.hash.replace("#", "");
    if (initialHash === "grid" || initialHash === "database") switchTab(initialHash, false);

    try {
      const resp = await fetch("data/cds_data.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const json = await resp.json();
      unpackDataset(json);
      renderActiveView();
    } catch (err) {
      el("freshnessBadge").textContent = "Dataset unavailable";
      const banner = el("errorBanner");
      banner.textContent = `Could not load DTCC CDS dataset (data/cds_data.json): ${err.message}. Run scripts/build_data.py or trigger the GitHub Actions workflow.`;
      banner.classList.remove("hidden");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
