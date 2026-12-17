(() => {
  "use strict";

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
    coreSet: new Set(),
    allAvailable: [],
    top10Worst: new Set(),
    selectedIssuers: new Set(),
    manualOverride: false,
    activeTab: "trends",
    theme: localStorage.getItem("dtcc_theme") || "dark",
    tableSort: { col: "5Y", asc: false },
    tableRows: [],
    tableTenors: [],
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
    return {
      outlierCap: Math.max(200, Number(el("outlierCap").value) || 5000),
      lookbackDays: Number(el("lookbackSelect").value) || 0,
      hideAmbiguous: el("hideAmbiguous").checked,
      hideCappedUfro: el("hideCappedUfro").checked,
      minPrintsTop10: Math.max(1, Number(el("minPrintsTop10").value) || 2),
      preset: document.querySelector('input[name="preset"]:checked')?.value || "both",
    };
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
    el("freshnessBadge").textContent =
      `Updated ${gen} · ${meta.total_prints.toLocaleString()} prints · ${meta.total_issuers.toLocaleString()} issuers · ${meta.min_date} to ${meta.max_date}`;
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
    state.allAvailable = [...availSet].sort((a, b) => a.localeCompare(b));

    const presetDefaults = getPresetIssuers(f.preset, availSet);
    if (!state.manualOverride) {
      state.selectedIssuers = new Set(presetDefaults);
    } else {
      for (const iss of [...state.selectedIssuers]) {
        if (!availSet.has(iss)) state.selectedIssuers.delete(iss);
      }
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
    el("watchlistCountLabel").textContent = `Issuer Watchlist (${state.allAvailable.length.toLocaleString()} in DB)`;
    const container = el("selectedPills");
    const sortedSel = [...state.selectedIssuers].sort((a, b) => a.localeCompare(b));
    container.innerHTML = sortedSel
      .map((iss) => {
        const cls = state.coreSet.has(iss) ? "issuer-pill core" : "issuer-pill";
        return `<span class="${cls}">${escapeHtml(iss)}<button type="button" data-remove="${escapeHtml(iss)}" aria-label="Remove ${escapeHtml(iss)}">×</button></span>`;
      })
      .join("");
  }

  function renderIssuerDropdown(query) {
    const dropdown = el("issuerDropdown");
    const q = query.trim().toLowerCase();
    if (!q) {
      dropdown.classList.add("hidden");
      dropdown.innerHTML = "";
      return;
    }
    const matches = state.allAvailable.filter((iss) => iss.toLowerCase().includes(q)).slice(0, 60);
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

  function plotlyLayoutBase() {
    const isDark = state.theme === "dark";
    return {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      font: {
        family: "Inter, -apple-system, BlinkMacSystemFont, sans-serif",
        color: isDark ? "#e6edf5" : "#111827",
        size: 12,
      },
      xaxis: {
        gridcolor: isDark ? "#222e3f" : "#e5eaf1",
        linecolor: isDark ? "#2d3b50" : "#cbd5e1",
        zeroline: false,
      },
      yaxis: {
        gridcolor: isDark ? "#222e3f" : "#e5eaf1",
        linecolor: isDark ? "#2d3b50" : "#cbd5e1",
        zeroline: false,
      },
      legend: {
        orientation: "h",
        yanchor: "bottom",
        y: 1.02,
        xanchor: "left",
        x: 0,
      },
      margin: { l: 58, r: 20, t: 36, b: 48 },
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

    const base = plotlyLayoutBase();
    Plotly.react(
      lineBox,
      lineTraces,
      {
        ...base,
        hovermode: "x unified",
        xaxis: { ...base.xaxis, title: "Trade Date" },
        yaxis: { ...base.yaxis, title: "5Y Par Spread (bps)" },
      },
      { responsive: true, displaylogo: false }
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

    const scatTraces = [];
    for (const [srcName, list] of bySource.entries()) {
      scatTraces.push({
        type: "scatter",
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
        xaxis: { ...base.xaxis, title: "Execution Time (UTC)" },
        yaxis: { ...base.yaxis, title: "Par Spread (bps)" },
      },
      { responsive: true, displaylogo: false }
    );
  }

  function renderSparklineSvg(values) {
    if (!values || values.length < 2) {
      return `<svg class="sparkline-svg" viewBox="0 0 180 44" aria-hidden="true"></svg>`;
    }
    const w = 180;
    const h = 44;
    const pad = 4;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;

    const pts = values.map((v, idx) => {
      const x = pad + (idx / (values.length - 1)) * (w - 2 * pad);
      const y = h - pad - ((v - min) / span) * (h - 2 * pad);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

    const isUp = values[values.length - 1] > values[0];
    const stroke = isUp ? "var(--danger)" : values[values.length - 1] < values[0] ? "var(--success)" : "var(--accent)";

    return `<svg class="sparkline-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
      <polyline fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${pts.join(" ")}" />
    </svg>`;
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
        const spark = dailyMedians.slice(-15);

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
          spark,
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

      gridEl.innerHTML = cards
        .map((item) => {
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
            ${renderSparklineSvg(item.spark)}
            <div class="card-meta">Last: ${fmtUtc(item.lastTs)} · ${cpnTxt} · ${item.trades} prints (${escapeHtml(sourceLabel(item.source))})</div>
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
      { key: "issuer", label: "Issuer", num: false },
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
        return `<th class="${c.num ? "num" : ""}" data-sort="${escapeHtml(c.key)}">${escapeHtml(c.label)}${arrow}</th>`;
      })
      .join("")}</tr>`;

    el("summaryTableBody").innerHTML = sorted
      .map((r) => {
        const cells = cols.map((c) => {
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
    } else {
      renderGrid(filtered);
    }
  }

  function switchTab(tab, updateHash = true) {
    state.activeTab = tab === "grid" ? "grid" : "trends";
    el("tabBtnTrends").classList.toggle("active", state.activeTab === "trends");
    el("tabBtnGrid").classList.toggle("active", state.activeTab === "grid");
    el("viewTrends").classList.toggle("hidden", state.activeTab !== "trends");
    el("viewGrid").classList.toggle("hidden", state.activeTab !== "grid");
    if (updateHash) {
      history.replaceState(null, "", `#${state.activeTab}`);
    }
    renderActiveView();
  }

  function bindEvents() {
    el("tabBtnTrends").addEventListener("click", () => switchTab("trends"));
    el("tabBtnGrid").addEventListener("click", () => switchTab("grid"));
    window.addEventListener("hashchange", () => {
      const h = location.hash.replace("#", "");
      if (h === "grid" || h === "trends") switchTab(h, false);
    });

    el("themeToggle").addEventListener("click", () => {
      applyTheme(state.theme === "dark" ? "light" : "dark");
    });

    // Mobile sidebar drawer
    const closeSidebar = () => {
      el("sidebar").classList.remove("open");
      el("sidebarBackdrop").classList.add("hidden");
    };
    el("sidebarToggle").addEventListener("click", () => {
      el("sidebar").classList.add("open");
      el("sidebarBackdrop").classList.remove("hidden");
    });
    el("sidebarClose").addEventListener("click", closeSidebar);
    el("sidebarBackdrop").addEventListener("click", closeSidebar);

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
    searchInput.addEventListener("input", () => renderIssuerDropdown(searchInput.value));
    searchInput.addEventListener("focus", () => renderIssuerDropdown(searchInput.value));

    el("issuerDropdown").addEventListener("click", (ev) => {
      const item = ev.target.closest(".dropdown-item[data-toggle]");
      if (!item) return;
      const iss = item.getAttribute("data-toggle");
      state.manualOverride = true;
      if (state.selectedIssuers.has(iss)) state.selectedIssuers.delete(iss);
      else state.selectedIssuers.add(iss);
      renderIssuerDropdown(searchInput.value);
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
  }

  async function init() {
    applyTheme(state.theme);
    bindEvents();

    const initialHash = location.hash.replace("#", "");
    if (initialHash === "grid") switchTab("grid", false);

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
