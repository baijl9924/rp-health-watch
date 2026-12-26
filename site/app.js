(() => {
  "use strict";

  const WEI = 10n ** 18n;
  const BPS_SCALE = 10000n;
  const COHORTS = [10, 15, 20, 30, 50, 100, 150];

  function el(id) {
    return document.getElementById(id);
  }

  function setText(id, value) {
    const node = el(id);
    if (node) node.textContent = value;
  }

  function formatUnitsTrunc(weiStr, decimals = 18, displayDecimals = 4) {
    const raw = BigInt(weiStr);
    const neg = raw < 0n;
    const abs = neg ? -raw : raw;
    const factor = 10n ** BigInt(decimals);
    const whole = abs / factor;
    const rem = abs % factor;
    if (displayDecimals <= 0) {
      return `${neg ? "-" : ""}${whole.toLocaleString("en-US")}`;
    }
    const scaleDown = 10n ** BigInt(decimals - displayDecimals);
    const frac = (rem / scaleDown).toString().padStart(displayDecimals, "0");
    return `${neg ? "-" : ""}${whole.toLocaleString("en-US")}.${frac}`;
  }

  function formatBpsPct(bpsBig) {
    if (bpsBig === null || bpsBig === undefined) return "N/A";
    return formatUnitsTrunc(bpsBig.toString(), 2, 2) + "%";
  }

  function bpsTrunc(num, den) {
    if (den === 0n) return null;
    const neg = (num < 0n) !== (den < 0n);
    const q = (num < 0n ? -num : num) * BPS_SCALE / (den < 0n ? -den : den);
    return neg ? -q : q;
  }

  function clearChildren(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function renderRpcBadge(snap) {
    const badge = el("rpc-badge");
    const agreement = snap.rpc_agreement || "unavailable";
    badge.className = "badge";
    if (agreement === "agreed") {
      badge.classList.add("badge-ok");
      badge.textContent = "✓ Agreed (2 RPCs)";
    } else if (agreement === "single_source") {
      badge.classList.add("badge-warn");
      badge.textContent = "⚠ Single RPC";
    } else if (agreement === "divergent") {
      badge.classList.add("badge-crit");
      badge.textContent = "✕ Divergent";
    } else {
      badge.classList.add("badge-crit");
      badge.textContent = "✕ Unavailable";
    }
    setText("pinned-block", snap.block_number != null ? String(snap.block_number) : "—");
    setText("as-of-utc", snap.as_of_utc || "—");
  }

  function renderAlerts(alerts) {
    const list = el("alerts-list");
    clearChildren(list);
    if (!alerts || alerts.length === 0) {
      const li = document.createElement("li");
      li.className = "alert-card alert-ok";
      const strong = document.createElement("strong");
      strong.textContent = "✓ All monitored checks within normal thresholds";
      const p = document.createElement("p");
      p.textContent = "Deposits, assignments, oracle freshness, queue head, and dual-RPC consensus are nominal.";
      li.append(strong, p);
      list.appendChild(li);
      return;
    }
    const sym = { critical: "✕", warning: "⚠", info: "ℹ" };
    for (const alert of alerts) {
      const li = document.createElement("li");
      li.className = `alert-card alert-${alert.severity || "info"}`;
      const strong = document.createElement("strong");
      strong.textContent = `${sym[alert.severity] || "ℹ"} ${alert.title}`;
      const p = document.createElement("p");
      p.textContent = `${alert.detail} (Current: ${alert.value}, threshold: ${alert.threshold})`;
      li.append(strong, p);
      list.appendChild(li);
    }
  }

  function renderStressTable(metrics, dropPct) {
    const rpl = metrics.rpl;
    const reth = metrics.reth;
    const dropBps = BigInt(Math.round(dropPct * 100));
    const keepBps = BPS_SCALE - dropBps;
    const basePrice = BigInt(rpl.price_eth_wei);
    const totalStaked = BigInt(rpl.total_staked_wei);
    const impliedBacking = BigInt(reth.implied_eth_backing_wei);
    const minLegacyBps = rpl.min_legacy_rpl_stake_bps != null ? BigInt(rpl.min_legacy_rpl_stake_bps) : 1500n;

    const shockedPrice = (basePrice * keepBps) / BPS_SCALE;
    const shockedEthVal = (totalStaked * shockedPrice) / WEI;
    const shockedBackingBps = bpsTrunc(shockedEthVal, impliedBacking);

    setText("drop-slider-label", `-${dropPct}%`);
    setText("sim-price", `${formatUnitsTrunc(shockedPrice.toString(), 18, 8)} ETH`);
    setText("sim-eth-val", `${formatUnitsTrunc(shockedEthVal.toString(), 18, 2)} ETH`);
    setText("sim-backing", formatBpsPct(shockedBackingBps));

    const tbody = el("stress-tbody");
    clearChildren(tbody);
    for (const cohortPct of COHORTS) {
      const startBps = BigInt(cohortPct) * 100n;
      const shockedCollat = (startBps * keepBps) / BPS_SCALE;
      const breakevenBps = startBps <= minLegacyBps ? 0n : ((startBps - minLegacyBps) * BPS_SCALE) / startBps;
      const ok = shockedCollat >= minLegacyBps;

      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.className = "mono";
      th.textContent = `${cohortPct}%`;

      const tdCollat = document.createElement("td");
      tdCollat.className = "mono";
      tdCollat.textContent = formatBpsPct(shockedCollat);

      const tdBreak = document.createElement("td");
      tdBreak.className = "mono";
      tdBreak.textContent = breakevenBps === 0n ? "At/below min" : `-${formatBpsPct(breakevenBps)}`;

      const tdStatus = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = `badge ${ok ? "badge-ok" : "badge-warn"}`;
      badge.textContent = ok ? "✓ Above min" : "⚠ Below min";
      tdStatus.appendChild(badge);

      tr.append(th, tdCollat, tdBreak, tdStatus);
      tbody.appendChild(tr);
    }
  }

  function renderRegistry(contracts) {
    const tbody = el("registry-tbody");
    clearChildren(tbody);
    if (!contracts) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 2;
      td.textContent = "Registry unavailable (divergent or offline snapshot).";
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const [name, addr] of Object.entries(contracts)) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.className = "mono";
      th.textContent = name;
      const td = document.createElement("td");
      td.className = "mono";
      const link = document.createElement("a");
      link.href = `https://etherscan.io/address/${addr}`;
      link.rel = "noopener noreferrer";
      link.textContent = addr;
      td.appendChild(link);
      tr.append(th, td);
      tbody.appendChild(tr);
    }
  }

  function renderHistory(rows) {
    const tbody = el("history-tbody");
    clearChildren(tbody);
    if (!Array.isArray(rows) || rows.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 8;
      td.textContent = "No historical readings recorded yet.";
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    const recent = rows.slice(-24).reverse();
    for (const r of recent) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.className = "mono";
      th.textContent = String(r.block_number ?? "—");

      const vals = [
        r.as_of_utc || "—",
        r.rpc_agreement || "—",
        r.reth_exchange_rate ? `${r.reth_exchange_rate} ETH` : "—",
        r.dp_user_balance_eth ? `${r.dp_user_balance_eth} ETH` : "—",
        r.dp_total_queue_length != null ? String(r.dp_total_queue_length) : "—",
        r.rpl_price_eth || "—",
        r.rpl_total_staked || "—",
      ];
      tr.appendChild(th);
      for (const v of vals) {
        const td = document.createElement("td");
        td.className = "mono";
        td.textContent = v;
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }

    if (rows.length >= 2) {
      const fig = el("history-figure");
      const svg = el("history-chart");
      clearChildren(svg);
      const slice = rows.slice(-48);
      const rates = slice.map((r) => Number(r.reth_exchange_rate || NaN)).filter((n) => Number.isFinite(n));
      if (rates.length >= 2) {
        const min = Math.min(...rates);
        const max = Math.max(...rates);
        const span = max - min || 0.0001;
        const w = 640;
        const h = 160;
        const pad = 20;
        const pts = rates.map((val, idx) => {
          const x = pad + (idx / (rates.length - 1)) * (w - pad * 2);
          const y = h - pad - ((val - min) / span) * (h - pad * 2);
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        });
        const NS = "http://www.w3.org/2000/svg";
        const poly = document.createElementNS(NS, "polyline");
        poly.setAttribute("fill", "none");
        poly.setAttribute("stroke", "currentColor");
        poly.setAttribute("stroke-width", "2.5");
        poly.setAttribute("points", pts.join(" "));
        svg.style.color = "var(--brand)";
        const title = document.createElementNS(NS, "title");
        title.textContent = `rETH exchange rate across ${rates.length} readings (${min.toFixed(6)} to ${max.toFixed(6)} ETH)`;
        svg.append(title, poly);
        setText("history-figcaption", `rETH exchange rate across last ${rates.length} snapshots (min ${min.toFixed(6)}, max ${max.toFixed(6)} ETH).`);
        fig.hidden = false;
      }
    }
  }

  function renderMetrics(snap) {
    const m = snap.metrics;
    const err = el("error-banner");
    if (!m) {
      err.hidden = false;
      const fields = (snap.rpc_divergent_fields || []).join(", ");
      err.textContent = fields
        ? `✕ Dual-RPC divergence detected on: ${fields}. Top-level metrics are withheld until RPCs agree.`
        : "✕ Snapshot metrics unavailable. Check feed.json for RPC errors.";
      renderRegistry(null);
      return;
    }
    err.hidden = true;

    const { reth, deposit_pool: dp, rpl, queues_and_validators: qv, oracles_and_rewards: ora } = m;

    setText("kpi-reth-rate", `${reth.exchange_rate} ETH`);
    setText("kpi-reth-supply", `Supply: ${formatUnitsTrunc(reth.total_supply_wei, 18, 2)} rETH`);
    setText("kpi-burn-buffer", `${reth.burn_buffer_pct ?? "—"}%`);

    setText("kpi-reth-backing", `${formatUnitsTrunc(reth.implied_eth_backing_wei, 18, 2)} ETH`);
    setText("kpi-oracle-util", `Oracle ETH util: ${reth.oracle_eth_utilization_pct}%`);
    setText("kpi-bal-lag", `${ora.balances_lag_blocks} blk`);

    setText("kpi-dp-balance", `${formatUnitsTrunc(dp.balance_wei, 18, 2)} ETH`);
    setText("kpi-dp-split", `Node: ${formatUnitsTrunc(dp.node_balance_wei, 18, 0)} / User: ${formatUnitsTrunc(dp.user_balance_wei, 18, 2)} ETH`);
    el("prog-dp").value = dp.utilization_bps ?? 0;
    setText("kpi-dp-util", `Cap util: ${dp.utilization_pct ?? "—"}% of ${formatUnitsTrunc(dp.max_deposit_pool_size_wei, 18, 0)} ETH`);

    setText("kpi-rpl-staked", `${formatUnitsTrunc(rpl.total_staked_wei, 18, 0)} RPL`);
    setText("kpi-rpl-price", `RPL/ETH: ${rpl.price_eth}`);
    el("prog-rpl-supply").value = rpl.staked_pct_of_supply_bps ?? 0;
    setText("kpi-rpl-supply-pct", `${rpl.staked_pct_of_supply ?? "—"}% of total supply`);

    setText("kpi-rpl-backing", `${rpl.protocol_rpl_to_reth_backing_pct ?? "—"}%`);
    setText("kpi-rpl-eth-val", `ETH value: ${formatUnitsTrunc(rpl.total_staked_eth_value_wei, 18, 2)} ETH`);
    setText("kpi-min-legacy", `${rpl.min_legacy_rpl_stake_pct ?? "—"}%`);

    setText("kpi-queue-total", `${qv.dp_total_queue_length} validators`);
    setText("kpi-queue-split", `Express: ${qv.dp_express_queue_length} / Std: ${qv.dp_standard_queue_length} / Legacy: ${qv.dp_minipool_queue_length}`);
    setText("kpi-head-age", `${qv.queue_head_age_blocks} blk`);

    setText("mega-rpl-val", `${formatUnitsTrunc(rpl.megapool_staked_wei, 18, 0)} RPL (${rpl.megapool_share_pct ?? "—"}%)`);
    setText("legacy-rpl-val", `${formatUnitsTrunc(rpl.legacy_staked_wei, 18, 0)} RPL (${rpl.legacy_share_pct ?? "—"}%)`);
    el("prog-mega-share").value = rpl.megapool_share_bps ?? 0;
    el("prog-legacy-share").value = rpl.legacy_share_bps ?? 0;

    setText("stat-prices-lag", `${ora.prices_lag_blocks} blocks`);
    setText("stat-reward-idx", `#${ora.reward_index}`);
    setText("stat-pending-rpl", `${formatUnitsTrunc(ora.pending_rpl_rewards_wei, 18, 2)} RPL`);
    setText("stat-smoothing-eth", `${ora.smoothing_pool_balance_eth} ETH`);

    setText("stat-nodes", qv.node_count.toLocaleString("en-US"));
    setText("stat-mega-vals", qv.megapool_validator_count.toLocaleString("en-US"));
    setText("stat-mp-active", qv.minipool_active_count.toLocaleString("en-US"));
    setText("stat-mp-staking", qv.minipool_staking_count.toLocaleString("en-US"));
    setText("stat-mp-finalised", qv.minipool_finalised_count.toLocaleString("en-US"));
    setText("stat-dp-excess", `${dp.excess_balance_eth} ETH`);
    setText("stat-user-deficit", `${dp.user_deficit_eth} ETH`);
    setText("stat-head-assign", qv.queue_top_assignment_possible ? "Yes" : "No");
    setText("stat-base-bonds", (qv.base_bond_array_eth || []).join(" / ") || "—");
    setText("stat-flags", `${dp.deposit_enabled ? "Yes" : "No"} / ${dp.assign_deposits_enabled ? "Yes" : "No"}`);

    renderRegistry(snap.contracts);

    const slider = el("drop-slider");
    renderStressTable(m, Number(slider.value));
    slider.addEventListener("input", () => {
      renderStressTable(m, Number(slider.value));
    });
  }

  async function init() {
    try {
      const [feedResp, histResp] = await Promise.all([
        fetch("./feed.json", { cache: "no-store" }),
        fetch("./readings.json", { cache: "no-store" }),
      ]);
      if (!feedResp.ok) throw new Error(`feed.json HTTP ${feedResp.status}`);
      const snap = await feedResp.json();
      renderRpcBadge(snap);
      renderAlerts(snap.alerts || []);
      renderMetrics(snap);
      if (histResp.ok) {
        const rows = await histResp.json();
        renderHistory(rows);
      }
    } catch (err) {
      const banner = el("error-banner");
      banner.hidden = false;
      banner.textContent = `✕ Failed to load live snapshot data: ${err.message}`;
    }
  }

  init();
})();
