"""Interactive local coaching workstation for FearlessCoach (pure Python 3.11+ stdlib)."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import parse_qs, urlparse

from src.fearless_engine import (
    CHAMPION_CATALOG,
    DRAFT_SEQUENCE,
    DraftError,
    FearlessSeriesState,
    analyze_comp_profile,
    analyze_contested_comfort,
    analyze_pool_pinches,
    build_head_to_head_prep,
    build_role_depth_summary,
    evaluate_draft_matchup,
    export_scouting_brief,
    preview_fearless_impact,
    recommend_next_actions,
    simulate_series_drafts,
)
from src.grid_ingest import GridScoutingStore, generate_sample_series_jsonl

MAX_BODY_BYTES = 1_048_576
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
)


class PayloadTooLargeError(ValueError):
    """Raised when an HTTP request body exceeds MAX_BODY_BYTES."""


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>FearlessCoach — LoL Fearless Draft & Macro Scouting</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%232563eb'/%3E%3Ctext x='16' y='22' font-size='18' text-anchor='middle' fill='white' font-family='sans-serif'%3EF%3C/text%3E%3C/svg%3E" />
<style>
  :root {
    --bg: #0b101b;
    --panel: #121a2b;
    --border: #23304d;
    --text: #e6edf7;
    --muted: #93a4c3;
    --blue: #3b82f6;
    --red: #ef4444;
    --gold: #f59e0b;
    --green: #10b981;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.45;
  }
  header {
    padding: 16px 24px; border-bottom: 1px solid var(--border);
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
    background: #0e1524;
  }
  h1 { margin: 0; font-size: 1.2rem; letter-spacing: 0.02em; }
  .badge {
    display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 0.78rem;
    border: 1px solid var(--border); color: var(--muted);
  }
  .badge.live { border-color: var(--green); color: var(--green); }
  main {
    max-width: 1280px; margin: 0 auto; padding: 20px;
    display: grid; grid-template-columns: 1.4fr 1fr; gap: 18px;
  }
  @media (max-width: 960px) { main { grid-template-columns: 1fr; } }
  @media (max-width: 640px) {
    main { padding: 12px; }
    .draft-grid { grid-template-columns: 1fr; }
    .kpi-row { grid-template-columns: repeat(2, 1fr); }
  }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 16px; min-width: 0;
  }
  .table-wrap { overflow-x: auto; max-width: 100%; }
  .card h2 { margin: 0 0 12px; font-size: 1rem; color: #f8fafc; }
  .draft-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .side-box { padding: 10px; border-radius: 8px; border: 1px solid var(--border); background: #0d1422; }
  .side-box.blue { border-top: 3px solid var(--blue); }
  .side-box.red { border-top: 3px solid var(--red); }
  .pill-list { display: flex; flex-wrap: wrap; gap: 6px; min-height: 28px; }
  .pill {
    padding: 3px 8px; border-radius: 6px; font-size: 0.8rem;
    background: #1b2740; border: 1px solid #2b3c60;
  }
  .pill.ban { background: #2b161b; border-color: #6b2634; color: #fca5a5; text-decoration: line-through; }
  .pill.locked { background: #271f0f; border-color: #8a5a12; color: #fcd34d; }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; align-items: center; }
  button, select {
    background: #1a253d; color: var(--text); border: 1px solid #32456b;
    border-radius: 6px; padding: 7px 12px; font-size: 0.85rem; cursor: pointer;
    max-width: 100%; min-width: 0;
  }
  button.primary { background: #2563eb; border-color: #3b82f6; font-weight: 600; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  table { width: 100%; border-collapse: collapse; font-size: 0.84rem; }
  th, td { text-align: left; padding: 7px 6px; border-bottom: 1px solid #1e2940; }
  th { color: var(--muted); font-weight: 600; }
  .kpi-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }
  .kpi { background: #0d1422; border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .kpi .lbl { font-size: 0.72rem; color: var(--muted); }
  .kpi .val { font-size: 1.05rem; font-weight: 700; margin-top: 2px; }
  .alert {
    padding: 8px 10px; border-radius: 7px; margin-bottom: 8px; font-size: 0.82rem;
    background: #2b1d12; border: 1px solid #92400e; color: #fde68a;
  }
  .champ-pool { display: flex; flex-wrap: wrap; gap: 5px; max-height: 185px; overflow-y: auto; margin-top: 10px; }
  .champ-btn { padding: 4px 8px; font-size: 0.78rem; }
  .comp-strip { font-size: 0.76rem; color: var(--muted); margin-top: 8px; border-top: 1px solid #1e2940; padding-top: 6px; }
  .comp-warn { color: #fbbf24; font-size: 0.75rem; margin-top: 3px; }
  .brief-box {
    margin-top: 12px; background: #090f1b; border: 1px solid var(--border); border-radius: 8px;
    padding: 10px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.76rem;
    white-space: pre-wrap; max-height: 220px; overflow-y: auto; color: #cbd5e1;
  }
  textarea {
    width: 100%; background: #090f1b; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 8px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.76rem;
  }
  .status-msg { font-size: 0.78rem; color: var(--green); margin-top: 6px; min-height: 18px; }
  .status-msg.err { color: #f87171; }
  .matchup-wrap {
    margin-top: 10px; padding: 9px 10px; border-radius: 8px;
    background: #0d1422; border: 1px solid var(--border);
  }
  .matchup-head { display: flex; justify-content: space-between; font-size: 0.78rem; margin-bottom: 5px; gap: 8px; }
  .matchup-bar { display: flex; height: 8px; border-radius: 999px; overflow: hidden; background: #1e293b; }
  .matchup-blue { background: var(--blue); transition: width 0.2s ease; }
  .matchup-red { background: var(--red); transition: width 0.2s ease; }
  .filter-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; align-items: center; }
  .filter-row input[type="search"] {
    background: #090f1b; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 5px 9px; font-size: 0.8rem; min-width: 150px; flex: 1;
  }
  .role-tab { padding: 4px 8px; font-size: 0.74rem; }
  .role-tab.active { background: #2563eb; border-color: #3b82f6; font-weight: 600; }
  .depth-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin: 10px 0; }
  @media (max-width: 640px) { .depth-grid { grid-template-columns: repeat(2, 1fr); } }
  .depth-cell {
    background: #0d1422; border: 1px solid var(--border); border-radius: 7px; padding: 6px 7px; font-size: 0.74rem;
  }
  .depth-cell.warning { border-color: #b45309; background: #22190d; }
  .depth-cell.critical { border-color: #b91c1c; background: #2a1215; }
  .target-bans { font-size: 0.78rem; color: var(--muted); margin: 6px 0 8px; }
  .turn-strip { display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 4px; margin: 8px 0 10px; }
  @media (max-width: 640px) { .turn-strip { grid-template-columns: repeat(5, minmax(0, 1fr)); } }
  .turn-slot {
    font-size: 0.68rem; text-align: center; padding: 3px 2px; border-radius: 5px;
    border: 1px solid var(--border); background: #0d1422; color: var(--muted);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .turn-slot.active { border-color: var(--gold); color: #fde68a; background: #261d0e; font-weight: 700; }
  .turn-slot.done-blue { border-color: #1d4ed8; color: #93c5fd; background: #102042; }
  .turn-slot.done-red { border-color: #b91c1c; color: #fca5a5; background: #2d1419; }
  .forecast-strip { font-size: 0.77rem; color: var(--muted); margin-top: 6px; }
  svg { width: 100%; max-width: 240px; height: auto; border: 1px solid var(--border); border-radius: 8px; background: #0a1220; }
</style>
</head>
<body>
<header>
  <div>
    <h1>FearlessCoach <span id="formatBadge" class="badge live">Bo5 Fearless Ready</span> <span id="scoreBadge" class="badge">Score 0 - 0</span> <span class="badge">GRID SQLite v0.9.0</span></h1>
  </div>
  <div class="controls" style="margin:0;">
    <label for="oppSelect" style="font-size:0.82rem;color:var(--muted);">Scout:</label>
    <select id="oppSelect"></select>
    <label for="boSelect" style="font-size:0.82rem;color:var(--muted);">Format:</label>
    <select id="boSelect">
      <option value="5" selected>Bo5</option>
      <option value="3">Bo3</option>
    </select>
    <button id="btnAutoStep" class="primary">Auto-Step Top Rec</button>
    <button id="btnAutoGame">Auto-Finish Map</button>
    <button id="btnUndo" disabled>Undo Step</button>
    <button id="btnSwapSides">Swap Sides</button>
    <select id="winnerSelect" aria-label="Map winner before advancing">
      <option value="">Map Winner: Auto/None</option>
      <option value="blue">Blue Won Map</option>
      <option value="red">Red Won Map</option>
    </select>
    <button id="btnAdvance" disabled>Advance Game</button>
    <button id="btnSeedMap3">Seed Map 3 Locks</button>
    <button id="btnSimSeries">Simulate Bo5</button>
    <button id="btnBrief">Export Brief</button>
    <button id="btnCopyBrief">Copy Brief</button>
    <button id="btnDownloadBrief">Download .md</button>
    <button id="btnDownloadSeries">Download .json</button>
    <button id="btnReset">Reset Series</button>
  </div>
</header>
<main>
  <section class="card">
    <h2 id="draftHeader">Game 1 of 5 — Turn: B1 (BLUE BAN)</h2>
    <div id="turnStrip" class="turn-strip" aria-label="20-step draft sequence"></div>
    <div class="draft-grid">
      <div class="side-box blue">
        <strong id="blueHeader">Blue Side (Vanguard Five)</strong>
        <div style="font-size:0.76rem;color:var(--muted);margin:6px 0 3px;">Bans</div>
        <div id="blueBans" class="pill-list"></div>
        <div style="font-size:0.76rem;color:var(--muted);margin:8px 0 3px;">Picks</div>
        <div id="bluePicks" class="pill-list"></div>
        <div id="blueComp" class="comp-strip">AD 0 / AP 0 / Mixed 0</div>
      </div>
      <div class="side-box red">
        <strong id="redHeader">Red Side (Apex Horizon)</strong>
        <div style="font-size:0.76rem;color:var(--muted);margin:6px 0 3px;">Bans</div>
        <div id="redBans" class="pill-list"></div>
        <div style="font-size:0.76rem;color:var(--muted);margin:8px 0 3px;">Picks</div>
        <div id="redPicks" class="pill-list"></div>
        <div id="redComp" class="comp-strip">AD 0 / AP 0 / Mixed 0</div>
      </div>
    </div>

    <div class="matchup-wrap">
      <div class="matchup-head">
        <span id="matchupBlueLbl">Blue 50.0%</span>
        <strong id="matchupEdgeLbl">Even draft state</strong>
        <span id="matchupRedLbl">Red 50.0%</span>
      </div>
      <div class="matchup-bar">
        <div id="matchupBlueBar" class="matchup-blue" style="width:50%;"></div>
        <div id="matchupRedBar" class="matchup-red" style="width:50%;"></div>
      </div>
      <div id="matchupFactors" style="font-size:0.74rem;color:var(--muted);margin-top:5px;">Base 0.00 vs 0.00 &middot; Syn 0.00 vs 0.00 &middot; Cnt 0.00 vs 0.00 &middot; Struct 0.00 vs 0.00</div>
    </div>

    <div style="margin-top:14px;">
      <strong style="font-size:0.86rem;">Fearless Series Lockout (<span id="lockedCount">0</span> champions permanently unavailable this series)</strong>
      <div id="lockedList" class="pill-list" style="margin-top:6px;"></div>
      <div id="nextGameForecast" class="forecast-strip"></div>
    </div>

    <div id="completedWrap" style="margin-top:12px;display:none;">
      <strong style="font-size:0.84rem;">Completed Maps in Series</strong>
      <div id="completedList" style="font-size:0.78rem;color:var(--muted);margin-top:4px;"></div>
    </div>

    <div id="seriesSimWrap" style="margin-top:12px;display:none;">
      <strong style="font-size:0.84rem;">Remaining Series Fearless Simulation (Read-Only Projection)</strong>
      <div id="seriesSimList" style="font-size:0.78rem;color:var(--muted);margin-top:4px;"></div>
    </div>

    <div style="margin-top:14px;">
      <strong style="font-size:0.86rem;">Top AI/Heuristic Recommendations (Pool Squeeze + Flex + Synergy)</strong>
      <div class="table-wrap">
      <table>
        <thead><tr><th>Champion</th><th>Roles</th><th>Score</th><th>Breakdown</th><th>Action</th></tr></thead>
        <tbody id="recsBody"></tbody>
      </table>
      </div>
    </div>

    <div style="margin-top:12px;">
      <strong style="font-size:0.82rem;color:var(--muted);">Quick Pick / Ban Any Available Champion</strong>
      <div class="filter-row">
        <input id="champSearch" type="search" placeholder="Filter champions..." aria-label="Filter available champions" />
        <button type="button" class="role-tab active" data-role="all">All</button>
        <button type="button" class="role-tab" data-role="top">Top</button>
        <button type="button" class="role-tab" data-role="jungle">Jgl</button>
        <button type="button" class="role-tab" data-role="mid">Mid</button>
        <button type="button" class="role-tab" data-role="bot">Bot</button>
        <button type="button" class="role-tab" data-role="support">Sup</button>
      </div>
      <div id="champPool" class="champ-pool"></div>
    </div>
  </section>

  <section class="card">
    <h2>Opponent Macro Scouting &amp; Pool Pinches</h2>
    <div class="kpi-row">
      <div class="kpi"><div class="lbl">Win Rate</div><div id="kpiWr" class="val">-</div></div>
      <div class="kpi"><div class="lbl">1st Dragon</div><div id="kpiDrg" class="val">-</div></div>
      <div class="kpi"><div class="lbl">1st Voidgrub</div><div id="kpiGrub" class="val">-</div></div>
      <div class="kpi"><div class="lbl">1st Tower</div><div id="kpiTwr" class="val">-</div></div>
    </div>
    <div id="roleDepthGrid" class="depth-grid"></div>
    <div id="targetBansStrip" class="target-bans"></div>
    <div id="contestedStrip" class="target-bans"></div>
    <div id="h2hStrip" class="target-bans"></div>
    <div id="pinchAlerts"></div>
    <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-top:10px;">
      <svg id="riftMap" viewBox="0 0 150 150" aria-label="Summoner's Rift Early Jungle Proximity">
        <line x1="10" y1="140" x2="140" y2="10" stroke="#1e293b" stroke-width="2" stroke-dasharray="3 3" />
        <line x1="15" y1="135" x2="15" y2="15" stroke="#24324f" stroke-width="3" />
        <line x1="15" y1="15" x2="135" y2="15" stroke="#24324f" stroke-width="3" />
        <line x1="135" y1="15" x2="135" y2="135" stroke="#24324f" stroke-width="3" />
        <line x1="15" y1="135" x2="135" y2="135" stroke="#24324f" stroke-width="3" />
        <g id="riftDots"></g>
      </svg>
      <div style="font-size:0.84rem;">
        <div><strong>Early Jungle Proximity (&le;14:00)</strong></div>
        <div id="proxText" style="color:var(--muted);margin-top:4px;">Loading...</div>
      </div>
    </div>

    <div style="margin-top:14px;border-top:1px solid var(--border);padding-top:12px;">
      <strong style="font-size:0.86rem;">Ingest Custom GRID JSONL Events</strong>
      <textarea id="gridJsonlInput" rows="3" placeholder='Paste GRID JSONL envelope lines (e.g. {"seriesId":"s1","sequenceNumber":1,...})' style="margin-top:6px;"></textarea>
      <div class="controls" style="margin:8px 0 0;">
        <button id="btnIngestGrid">Ingest GRID Feed</button>
        <button id="btnLoadSampleGrid" type="button">Load Sample Envelope</button>
      </div>
      <div class="controls" style="margin:8px 0 0;">
        <select id="gridSeriesSelect" aria-label="Ingested GRID series"></select>
        <button id="btnSyncSeries" type="button">Sync Series to Draft</button>
      </div>
      <div id="ingestStatus" class="status-msg"></div>
    </div>

    <div id="briefWrap" style="margin-top:12px;display:none;">
      <strong style="font-size:0.84rem;">Coach Game-Prep Brief (Markdown)</strong>
      <pre id="briefBox" class="brief-box"></pre>
    </div>
  </section>
</main>
<script>
let currentOpp = "apex-horizon";
let currentBestOf = 5;
let latestState = null;
let latestAvailable = [];
let latestChampionRoles = {};
let activeRoleFilter = "all";
let searchQuery = "";

function escHtml(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function api(path, body) {
  const opts = body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opts);
  const data = await r.json();
  if (!r.ok) {
    throw new Error(data.message || data.error || `HTTP ${r.status}`);
  }
  return data;
}

function renderPills(el, items, cls) {
  el.innerHTML = items.length
    ? items.map(c => `<span class="pill ${cls}">${escHtml(c)}</span>`).join("")
    : `<span style="color:var(--muted);font-size:0.78rem;">None yet</span>`;
}

function renderComp(el, comp) {
  if (!comp) return;
  const d = comp.damage || { AD: 0, AP: 0, Mixed: 0 };
  const open = (comp.open_roles || []).length ? comp.open_roles.join(", ") : "Full";
  const assigns = Object.entries(comp.role_assignments || {}).map(([r, c]) => `${r.toUpperCase()}: ${c}`).join(" · ");
  const warns = (comp.warnings || []).map(w => `<div class="comp-warn">&#9888; ${escHtml(w)}</div>`).join("");
  el.innerHTML = `AD ${d.AD} &middot; AP ${d.AP} &middot; Mixed ${d.Mixed} &middot; Frontline ${comp.frontline || 0} &middot; Engage ${comp.engage || 0} &middot; Open: ${escHtml(open)}${assigns ? `<div style="margin-top:2px;color:#cbd5e1;">${escHtml(assigns)}</div>` : ""}${warns}`;
}

function renderTurnStrip(seq, draft) {
  const el = document.getElementById("turnStrip");
  if (!el || !seq) return;
  const hist = draft.history || [];
  const idx = draft.step_index || 0;
  el.innerHTML = seq.map((step, i) => {
    const done = hist[i];
    const cls = done ? `done-${done.side}` : (i === idx ? "active" : "");
    const title = done ? `${step.slot}: ${done.champion}` : `${step.slot} (${step.side} ${step.action})`;
    return `<div class="turn-slot ${cls}" title="${escHtml(title)}">${escHtml(step.slot)}${done ? ` ${escHtml(done.champion.slice(0, 4))}` : ""}</div>`;
  }).join("");
}

function renderChampPool() {
  const poolEl = document.getElementById("champPool");
  const turn = latestState && latestState.current_turn;
  const q = searchQuery.trim().toLowerCase();
  const filtered = latestAvailable.filter(c => {
    const roles = latestChampionRoles[c] || [];
    const roleOk = activeRoleFilter === "all" || roles.includes(activeRoleFilter);
    const queryOk = !q || c.toLowerCase().includes(q);
    return roleOk && queryOk;
  });
  poolEl.innerHTML = filtered.length
    ? filtered.map(c => `<button class="champ-btn" ${turn ? "" : "disabled"} data-champ="${escHtml(c)}">${escHtml(c)}</button>`).join("")
    : `<span style="color:var(--muted);font-size:0.78rem;">No matching champions available.</span>`;
}

async function loadTeams() {
  const teams = await api("/api/teams");
  const sel = document.getElementById("oppSelect");
  sel.innerHTML = teams.teams.map(t => `<option value="${escHtml(t.team_id)}">${escHtml(t.team_name)} (${t.series_played} series)</option>`).join("");
  if (teams.teams.some(t => t.team_id === currentOpp)) sel.value = currentOpp;
  else if (teams.teams.length) {
    currentOpp = teams.teams[0].team_id;
    sel.value = currentOpp;
  }
}

async function loadSeriesList() {
  const res = await api("/api/series");
  const sel = document.getElementById("gridSeriesSelect");
  if (!sel) return;
  const list = res.series || [];
  const prev = sel.value;
  sel.innerHTML = list.map(s => `<option value="${escHtml(s.series_id)}">${escHtml(s.series_id)}: ${escHtml(s.blue_team_name)} vs ${escHtml(s.red_team_name)} (${escHtml(s.format)})</option>`).join("");
  if (prev && list.some(s => s.series_id === prev)) sel.value = prev;
}

async function refreshAll() {
  const [st, scout] = await Promise.all([
    api(`/api/state?opp=${encodeURIComponent(currentOpp)}`),
    api(`/api/scout?team_id=${encodeURIComponent(currentOpp)}`)
  ]);
  latestState = st.draft;
  const d = st.draft;
  const turn = d.current_turn;
  currentBestOf = d.best_of || 5;
  document.getElementById("boSelect").value = String(currentBestOf);
  document.getElementById("formatBadge").textContent = `Bo${currentBestOf} Fearless Ready`;
  const sc = d.series_score || { blue: 0, red: 0 };
  document.getElementById("scoreBadge").textContent = `Score ${sc.blue} - ${sc.red}`;
  document.getElementById("draftHeader").textContent = turn
    ? `Game ${d.current_game} of ${d.max_games} — Turn: ${turn.slot} (${turn.side.toUpperCase()} ${turn.action.toUpperCase()})`
    : `Game ${d.current_game} of ${d.max_games} — Draft Complete (20/20)`;
  renderTurnStrip(st.draft_sequence, d);
  document.getElementById("blueHeader").textContent = `Blue Side (${d.blue_team || "Vanguard Five"})`;
  document.getElementById("redHeader").textContent = `Red Side (${d.red_team || currentOpp})`;
  renderPills(document.getElementById("blueBans"), d.current_bans.blue, "ban");
  renderPills(document.getElementById("bluePicks"), d.current_picks.blue, "");
  renderPills(document.getElementById("redBans"), d.current_bans.red, "ban");
  renderPills(document.getElementById("redPicks"), d.current_picks.red, "");
  renderComp(document.getElementById("blueComp"), st.comp_profiles && st.comp_profiles.blue);
  renderComp(document.getElementById("redComp"), st.comp_profiles && st.comp_profiles.red);

  const mu = st.matchup || { blue_win_prob: 50, red_win_prob: 50, edge_label: "Even draft state" };
  document.getElementById("matchupBlueLbl").textContent = `Blue ${mu.blue_win_prob.toFixed(1)}%`;
  document.getElementById("matchupRedLbl").textContent = `Red ${mu.red_win_prob.toFixed(1)}%`;
  document.getElementById("matchupEdgeLbl").textContent = mu.edge_label;
  document.getElementById("matchupBlueBar").style.width = `${mu.blue_win_prob}%`;
  document.getElementById("matchupRedBar").style.width = `${mu.red_win_prob}%`;
  const bf = mu.blue_factors || { base: 0, synergy: 0, counter: 0, structure: 0 };
  const rf = mu.red_factors || { base: 0, synergy: 0, counter: 0, structure: 0 };
  document.getElementById("matchupFactors").textContent =
    `Base ${bf.base.toFixed(2)}/${rf.base.toFixed(2)} · Syn ${bf.synergy.toFixed(2)}/${rf.synergy.toFixed(2)} · Cnt ${bf.counter.toFixed(2)}/${rf.counter.toFixed(2)} · Struct ${bf.structure.toFixed(2)}/${rf.structure.toFixed(2)}`;

  document.getElementById("lockedCount").textContent = String(d.locked_count);
  renderPills(document.getElementById("lockedList"), d.series_locked_picks, "locked");
  const nextPinch = st.next_game_pinches || [];
  document.getElementById("nextGameForecast").innerHTML = nextPinch.length
    ? `<strong>Next-Map Lockout Forecast:</strong> ${nextPinch.map(p => `${escHtml(p.role.toUpperCase())} -> ${p.remaining_next_game} left${p.newly_pinched ? " (NEW PINCH)" : ""}`).join(" &middot; ")}`
    : "Next-Map Lockout Forecast: Opponent comfort depth remains &ge;3 across tracked roles.";

  const compWrap = document.getElementById("completedWrap");
  if ((d.completed_games || []).length) {
    compWrap.style.display = "block";
    document.getElementById("completedList").innerHTML = d.completed_games.map(g => {
      const winLbl = g.winner_side ? ` [${escHtml(g.winner_side.toUpperCase())} WIN]` : "";
      return `<div><strong>Game ${g.game}${winLbl}:</strong> Blue (${escHtml(g.blue_picks.join(", "))}) vs Red (${escHtml(g.red_picks.join(", "))})</div>`;
    }).join("");
  } else {
    compWrap.style.display = "none";
  }

  document.getElementById("btnAutoStep").disabled = !turn;
  document.getElementById("btnAutoGame").disabled = !turn;
  document.getElementById("btnUndo").disabled = (d.step_index || 0) === 0;
  document.getElementById("btnSwapSides").disabled = (d.step_index || 0) !== 0;
  document.getElementById("btnSeedMap3").disabled = (d.step_index || 0) !== 0 || d.max_games < 3;
  document.getElementById("btnAdvance").disabled = !d.is_game_draft_complete || d.current_game >= d.max_games;

  const tbody = document.getElementById("recsBody");
  tbody.innerHTML = (st.recommendations || []).map(r => {
    const roleTag = r.assigned_role ? ` <span class="badge" style="padding:1px 6px;font-size:0.7rem;">${escHtml(r.assigned_role.toUpperCase())}</span>` : "";
    const dw = typeof r.delta_win_prob === "number" && r.delta_win_prob !== 0
      ? ` <span style="color:${r.delta_win_prob > 0 ? "var(--green)" : "#f87171"};font-size:0.74rem;">(${r.delta_win_prob > 0 ? "+" : ""}${r.delta_win_prob.toFixed(1)}%)</span>`
      : "";
    return `
    <tr>
      <td><strong>${escHtml(r.champion)}</strong>${roleTag}</td>
      <td>${escHtml(r.roles.join("/"))} (${escHtml(r.damage_type)})</td>
      <td>${r.score.toFixed(2)}${dw}</td>
      <td style="color:var(--muted);font-size:0.78rem;">${escHtml(r.reason)}</td>
      <td><button data-champ="${escHtml(r.champion)}">${turn ? escHtml(turn.action) : "done"}</button></td>
    </tr>
  `;
  }).join("");

  const contested = st.contested_comfort || [];
  const contestedEl = document.getElementById("contestedStrip");
  if (contestedEl) {
    contestedEl.innerHTML = contested.length
      ? `<strong>Contested Comfort (Both Pools):</strong> ${contested.slice(0, 4).map(c => `${escHtml(c.champion)} (${c.blue_picks}/${c.red_picks}p)`).join(" &middot; ")}`
      : "";
  }

  latestAvailable = st.available_champions || [];
  latestChampionRoles = st.champion_roles || {};
  renderChampPool();

  const m = scout.macro;
  document.getElementById("kpiWr").textContent = `${Math.round(m.win_rate * 100)}%`;
  document.getElementById("kpiDrg").textContent = `${Math.round(m.first_dragon_rate * 100)}%`;
  document.getElementById("kpiGrub").textContent = `${Math.round(m.first_voidgrub_rate * 100)}%`;
  document.getElementById("kpiTwr").textContent = `${Math.round(m.first_tower_rate * 100)}%`;
  const baronPct = Math.round((m.first_baron_rate || 0) * 100);
  document.getElementById("proxText").textContent =
    `Top ${m.early_jungle_proximity.top_pct}% · Mid ${m.early_jungle_proximity.mid_pct}% · Bot ${m.early_jungle_proximity.bot_pct}% (${m.games_analyzed} games, 1st Baron ${baronPct}%)`;

  const depthEl = document.getElementById("roleDepthGrid");
  depthEl.innerHTML = (scout.role_depth || []).map(rd => {
    const names = (rd.remaining_champions || []).slice(0, 2).map(x => `${x.champion} (${Math.round((x.win_rate || 0) * 100)}%)`).join(", ");
    return `<div class="depth-cell ${escHtml(rd.status)}"><strong>${escHtml(rd.role.toUpperCase())}</strong><div>${rd.remaining_count}/${rd.total_comfort} open</div><div style="color:var(--muted);margin-top:2px;">${escHtml(names || "No data")}</div></div>`;
  }).join("");

  const tb = m.top_target_bans_against || [];
  document.getElementById("targetBansStrip").innerHTML = tb.length
    ? `<strong>Target-Banned Against Opp:</strong> ${tb.slice(0, 5).map(b => `${escHtml(b.champion)} (${b.bans}x)`).join(" &middot; ")}`
    : "";

  const h2hEl = document.getElementById("h2hStrip");
  if (h2hEl) {
    try {
      const h2h = await api(`/api/matchup-prep?red=${encodeURIComponent(currentOpp)}`);
      h2hEl.innerHTML = (h2h.insights || []).length
        ? `<strong>Series Scouting Edge:</strong> ${h2h.insights.slice(0, 3).map(x => escHtml(x)).join(" ")}`
        : "";
    } catch (_) {
      h2hEl.innerHTML = "";
    }
  }

  const alertsEl = document.getElementById("pinchAlerts");
  alertsEl.innerHTML = (scout.pinch_alerts || []).length
    ? scout.pinch_alerts.map(a => `<div class="alert"><strong>Pool Pinch (${escHtml(a.role.toUpperCase())}):</strong> only ${a.remaining_comfort.length} comfort pick(s) left (${escHtml(a.remaining_comfort.join(", ") || "none")})</div>`).join("")
    : `<div style="font-size:0.82rem;color:var(--muted);margin-bottom:8px;">No critical role pinches triggered yet — advance games or lock picks to test Fearless squeeze.</div>`;

  const dots = document.getElementById("riftDots");
  dots.innerHTML = (m.sample_points || []).map(p => {
    const cx = Math.round((p.x / 15000) * 150);
    const cy = Math.round(150 - (p.y / 15000) * 150);
    const fill = p.zone === "top" ? "#f59e0b" : p.zone === "bot" ? "#3b82f6" : "#10b981";
    return `<circle cx="${cx}" cy="${cy}" r="3.4" fill="${fill}" fill-opacity="0.85" />`;
  }).join("");
}

async function doAction(champ) {
  if (!latestState || !latestState.current_turn) return;
  await api("/api/draft/action", {
    side: latestState.current_turn.side,
    action: latestState.current_turn.action,
    champion: champ
  });
  await refreshAll();
}

async function init() {
  await Promise.all([loadTeams(), loadSeriesList()]);
  const sel = document.getElementById("oppSelect");
  const boSel = document.getElementById("boSelect");

  document.addEventListener("click", (ev) => {
    const roleBtn = ev.target.closest("button.role-tab[data-role]");
    if (roleBtn) {
      activeRoleFilter = roleBtn.getAttribute("data-role") || "all";
      document.querySelectorAll("button.role-tab").forEach(b => b.classList.toggle("active", b === roleBtn));
      renderChampPool();
      return;
    }
    const btn = ev.target.closest("button[data-champ]");
    if (btn && !btn.disabled) {
      doAction(btn.getAttribute("data-champ"));
    }
  });
  document.getElementById("champSearch").addEventListener("input", (ev) => {
    searchQuery = ev.target.value || "";
    renderChampPool();
  });

  sel.addEventListener("change", async () => {
    currentOpp = sel.value;
    document.getElementById("seriesSimWrap").style.display = "none";
    await api("/api/draft/reset", { opp: currentOpp, best_of: currentBestOf });
    await refreshAll();
  });
  boSel.addEventListener("change", async () => {
    currentBestOf = parseInt(boSel.value, 10) === 3 ? 3 : 5;
    document.getElementById("seriesSimWrap").style.display = "none";
    await api("/api/draft/reset", { opp: currentOpp, best_of: currentBestOf });
    await refreshAll();
  });
  document.getElementById("btnAutoStep").addEventListener("click", async () => {
    await api("/api/draft/auto-step", { opp: currentOpp });
    await refreshAll();
  });
  document.getElementById("btnAutoGame").addEventListener("click", async () => {
    await api("/api/draft/auto-game", { opp: currentOpp });
    await refreshAll();
  });
  document.getElementById("btnUndo").addEventListener("click", async () => {
    await api("/api/draft/undo", {});
    await refreshAll();
  });
  document.getElementById("btnSwapSides").addEventListener("click", async () => {
    await api("/api/draft/swap-sides", {});
    await refreshAll();
  });
  document.getElementById("btnAdvance").addEventListener("click", async () => {
    const w = document.getElementById("winnerSelect").value || null;
    await api("/api/draft/advance-game", { winner_side: w });
    document.getElementById("winnerSelect").value = "";
    await refreshAll();
  });
  document.getElementById("btnSeedMap3").addEventListener("click", async () => {
    document.getElementById("seriesSimWrap").style.display = "none";
    await api("/api/draft/reset", { opp: currentOpp, best_of: currentBestOf });
    await api("/api/draft/seed-locks", {
      current_game: 3,
      champions: [
        "K'Sante", "Vi", "Azir", "Varus", "Nautilus",
        "Rumble", "Sejuani", "Orianna", "Kai'Sa", "Rell",
        "Aatrox", "Xin Zhao", "Taliyah", "Kalista", "Alistar",
        "Renekton", "Wukong", "Ahri", "Jhin", "Leona"
      ]
    });
    await refreshAll();
  });
  document.getElementById("btnSimSeries").addEventListener("click", async () => {
    const sim = await api("/api/draft/simulate-series", { opp: currentOpp });
    const wrap = document.getElementById("seriesSimWrap");
    const list = document.getElementById("seriesSimList");
    wrap.style.display = "block";
    const sScore = sim.projected_series_score || { blue: 0, red: 0 };
    const clinchTxt = sim.clinch_game ? ` · Clinched Game ${sim.clinch_game}` : "";
    const summaryLine = `<div style="color:#e6edf7;margin-bottom:4px;"><strong>Projected Series:</strong> Blue ${sScore.blue} - ${sScore.red} Red (${escHtml((sim.projected_series_winner || "blue").toUpperCase())} series win${escHtml(clinchTxt)})</div>`;
    list.innerHTML = summaryLine + (sim.projected_games || []).map(g => {
      const pTxt = (g.opponent_pinches || []).map(p => `${escHtml(p.role.toUpperCase())}:${p.remaining}`).join(", ") || "no pinch";
      return `<div><strong>Map ${g.game} [${escHtml(g.projected_winner.toUpperCase())} ${g.blue_win_prob.toFixed(1)}%/${g.red_win_prob.toFixed(1)}%]:</strong> Blue (${escHtml(g.blue_picks.join(", "))}) vs Red (${escHtml(g.red_picks.join(", "))}) &middot; Locked=${g.post_game_locked_count} (${escHtml(pTxt)})</div>`;
    }).join("");
  });
  document.getElementById("btnBrief").addEventListener("click", async () => {
    const res = await api(`/api/export/brief?opp=${encodeURIComponent(currentOpp)}`);
    document.getElementById("briefWrap").style.display = "block";
    document.getElementById("briefBox").textContent = res.markdown || "";
  });
  document.getElementById("btnCopyBrief").addEventListener("click", async () => {
    const stEl = document.getElementById("ingestStatus");
    const res = await api(`/api/export/brief?opp=${encodeURIComponent(currentOpp)}`);
    document.getElementById("briefWrap").style.display = "block";
    document.getElementById("briefBox").textContent = res.markdown || "";
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(res.markdown || "");
        stEl.className = "status-msg";
        stEl.textContent = "Copied Markdown game-prep brief to clipboard.";
        return;
      }
    } catch (_) {}
    stEl.className = "status-msg";
    stEl.textContent = "Rendered Markdown game-prep brief below (copy manually if clipboard blocked).";
  });
  document.getElementById("btnDownloadBrief").addEventListener("click", () => {
    window.location.href = `/api/export/brief?opp=${encodeURIComponent(currentOpp)}&format=md`;
  });
  document.getElementById("btnDownloadSeries").addEventListener("click", () => {
    window.location.href = `/api/export/series?download=1`;
  });
  document.getElementById("btnReset").addEventListener("click", async () => {
    document.getElementById("seriesSimWrap").style.display = "none";
    await api("/api/draft/reset", { opp: currentOpp, best_of: currentBestOf });
    await refreshAll();
  });
  document.getElementById("btnLoadSampleGrid").addEventListener("click", () => {
    document.getElementById("gridJsonlInput").value = JSON.stringify({
      seriesId: "live-qualifier-101",
      sequenceNumber: 1,
      seriesState: {
        includesFullState: true,
        tournament: "LTA Fearless Qualifier",
        format: "Bo5",
        teams: [{ id: "c9-vanguard", name: "Vanguard Five" }, { id: "titan-edge", name: "Titan Edge" }],
        games: [{ number: 1, winnerTeamId: "titan-edge", durationSec: 1840 }]
      },
      events: [{
        type: "team-picked-character",
        gameNumber: 1,
        gameClockSec: 90,
        actor: { teamId: "titan-edge", side: "red", playerId: "te-mid" },
        target: { name: "Azir", role: "mid" }
      }]
    });
  });
  document.getElementById("btnIngestGrid").addEventListener("click", async () => {
    const stEl = document.getElementById("ingestStatus");
    const raw = document.getElementById("gridJsonlInput").value.trim();
    if (!raw) {
      stEl.className = "status-msg err";
      stEl.textContent = "Paste at least one GRID JSONL line first.";
      return;
    }
    try {
      const res = await api("/api/grid/ingest", { jsonl: raw });
      stEl.className = "status-msg";
      stEl.textContent = `Ingested ${res.summary.series_count} series, ${res.summary.games_count} games, ${res.summary.draft_actions_count} draft actions (${res.summary.skipped_duplicates || 0} dupes skipped).`;
      await Promise.all([loadTeams(), loadSeriesList()]);
      await refreshAll();
    } catch (err) {
      stEl.className = "status-msg err";
      stEl.textContent = err.message;
    }
  });
  document.getElementById("btnSyncSeries").addEventListener("click", async () => {
    const stEl = document.getElementById("ingestStatus");
    const seriesId = document.getElementById("gridSeriesSelect").value;
    if (!seriesId) return;
    try {
      const res = await api("/api/grid/sync-series", { series_id: seriesId });
      document.getElementById("seriesSimWrap").style.display = "none";
      if (res.draft && res.draft.red_team_id) {
        currentOpp = res.draft.red_team_id;
        const oppEl = document.getElementById("oppSelect");
        if ([...oppEl.options].some(o => o.value === currentOpp)) oppEl.value = currentOpp;
      }
      stEl.className = "status-msg";
      stEl.textContent = `Synced ${seriesId}: Game ${res.draft.current_game}/${res.draft.max_games}, ${res.draft.locked_count} Fearless locks.`;
      await refreshAll();
    } catch (err) {
      stEl.className = "status-msg err";
      stEl.textContent = err.message;
    }
  });
  await refreshAll();
}
init();
</script>
</body>
</html>
"""


class CoachAppState:
    """Thread-safe container holding the SQLite scouting store and active Fearless series."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.store = GridScoutingStore(":memory:")
        self.store.ingest_jsonl_lines(generate_sample_series_jsonl())
        self.series = FearlessSeriesState(
            best_of=5,
            blue_team="Vanguard Five",
            red_team="Apex Horizon",
            blue_team_id="c9-vanguard",
            red_team_id="apex-horizon",
        )
        self.http_requests = 0
        self.grid_ingests = 1

    def reset(self, opp_id: str = "apex-horizon", best_of: int = 5) -> None:
        with self._lock:
            bo = 3 if int(best_of) == 3 else 5
            red_name = self.team_display_name(opp_id)
            self.series = FearlessSeriesState(
                best_of=bo,
                blue_team="Vanguard Five",
                red_team=red_name,
                blue_team_id="c9-vanguard",
                red_team_id=opp_id,
            )

    def team_display_name(self, team_id: str) -> str:
        for t in self.store.list_teams():
            if t["team_id"] == team_id:
                return str(t["team_name"])
        return team_id

    def pools_for_active_turn(self, opp_hint: str | None = None) -> tuple[dict[str, list[dict[str, object]]], dict[str, list[dict[str, object]]]]:
        """Return (opponent_pool, ally_pool) oriented to the side currently on the clock."""
        with self._lock:
            turn = self.series.current_turn
            blue_id = self.series.blue_team_id
            default_unswapped = blue_id == "c9-vanguard" and self.series.red_team_id == "apex-horizon"
            red_id = opp_hint if (opp_hint and opp_hint != blue_id and default_unswapped) else self.series.red_team_id
            blue_pool = self.store.get_team_champion_pool(blue_id)
            red_pool = self.store.get_team_champion_pool(red_id)
            if turn is not None and turn[1] == "red":
                return blue_pool, red_pool
            return red_pool, blue_pool


def create_server(host: str = "127.0.0.1", port: int = 8789) -> tuple[ThreadingHTTPServer, CoachAppState]:
    app = CoachAppState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_security_headers(self) -> None:
            for k, v in SECURITY_HEADERS:
                self.send_header(k, v)

        def _send_json(self, status: int, payload: dict[str, object], head_only: bool = False) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self._send_security_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if not head_only:
                self.wfile.write(raw)

        def _read_json(self) -> dict[str, object]:
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                self.close_connection = True
                raise ValueError("Chunked Transfer-Encoding is not supported.")
            raw_len = self.headers.get("Content-Length") or "0"
            try:
                length = int(raw_len)
            except ValueError as exc:
                self.close_connection = True
                raise ValueError("Content-Length must be a valid integer.") from exc
            if length < 0:
                self.close_connection = True
                raise ValueError("Content-Length must be non-negative.")
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                # Drain bounded slightly-over-limit bodies so clients receive HTTP 413 cleanly.
                if length <= MAX_BODY_BYTES * 2:
                    remaining = length
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 65536))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                raise PayloadTooLargeError(f"Request body {length} bytes exceeds {MAX_BODY_BYTES}-byte limit.")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON request body must be an object.")
            return parsed

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle_read(head_only=True)

        def do_GET(self) -> None:  # noqa: N802
            self._handle_read(head_only=False)

        def _handle_read(self, head_only: bool = False) -> None:
            with app._lock:
                app.http_requests += 1
                http_requests = app.http_requests
                grid_ingests = app.grid_ingests
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return
            if parsed.path == "/healthz":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "service": "fearless-coach",
                        "version": "0.9.0",
                        "catalog_size": len(CHAMPION_CATALOG),
                    },
                    head_only=head_only,
                )
                return
            if parsed.path == "/metrics":
                opp = qs.get("opp", ["apex-horizon"])[0]
                pool = app.store.get_team_champion_pool(opp)
                with app._lock:
                    unavailable = app.series.unavailable_champions()
                    locked_count = len(app.series.series_locked_picks)
                pinches = analyze_pool_pinches(pool, unavailable)
                teams_count = len(app.store.list_teams())
                counts = app.store.get_counts()
                metrics_body = "\n".join(
                    [
                        "# HELP fearlesscoach_http_requests_total Total HTTP requests served.",
                        "# TYPE fearlesscoach_http_requests_total counter",
                        f"fearlesscoach_http_requests_total {http_requests}",
                        "# HELP fearlesscoach_series_locked_champions Champions locked by Fearless Draft.",
                        "# TYPE fearlesscoach_series_locked_champions gauge",
                        f"fearlesscoach_series_locked_champions {locked_count}",
                        "# HELP fearlesscoach_active_pinch_alerts Active opponent role pinch alerts.",
                        "# TYPE fearlesscoach_active_pinch_alerts gauge",
                        f"fearlesscoach_active_pinch_alerts {len(pinches)}",
                        "# HELP fearlesscoach_ingested_series_total Series stored in GRID SQLite.",
                        "# TYPE fearlesscoach_ingested_series_total gauge",
                        f"fearlesscoach_ingested_series_total {counts['series_count']}",
                        "# HELP fearlesscoach_ingested_games_total Games stored in GRID SQLite.",
                        "# TYPE fearlesscoach_ingested_games_total gauge",
                        f"fearlesscoach_ingested_games_total {counts['games_count']}",
                        "# HELP fearlesscoach_scouted_teams_total Distinct teams in GRID SQLite.",
                        "# TYPE fearlesscoach_scouted_teams_total gauge",
                        f"fearlesscoach_scouted_teams_total {teams_count}",
                        "# HELP fearlesscoach_grid_ingests_total GRID feed ingest runs.",
                        "# TYPE fearlesscoach_grid_ingests_total counter",
                        f"fearlesscoach_grid_ingests_total {grid_ingests}",
                        "",
                    ]
                ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self._send_security_headers()
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.send_header("Content-Length", str(len(metrics_body)))
                self.end_headers()
                if not head_only:
                    self.wfile.write(metrics_body)
                return
            if parsed.path == "/":
                body = INDEX_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self._send_security_headers()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not head_only:
                    self.wfile.write(body)
                return
            if parsed.path == "/api/teams":
                self._send_json(HTTPStatus.OK, {"teams": app.store.list_teams()}, head_only=head_only)
                return
            if parsed.path == "/api/series":
                self._send_json(HTTPStatus.OK, {"series": app.store.list_series()}, head_only=head_only)
                return
            if parsed.path == "/api/state":
                opp = qs.get("opp", ["apex-horizon"])[0]
                scout_pool = app.store.get_team_champion_pool(opp)
                with app._lock:
                    opp_pool, ally_pool = app.pools_for_active_turn(opp)
                    draft_dict = app.series.to_dict()
                    blue_picks = list(app.series.current_picks["blue"])
                    red_picks = list(app.series.current_picks["red"])
                    recs = recommend_next_actions(app.series, opponent_pool=opp_pool, top_k=6, ally_pool=ally_pool)
                    avail = app.series.available_champions()
                    next_pinches = preview_fearless_impact(app.series, scout_pool)
                    contested = analyze_contested_comfort(ally_pool, opp_pool, app.series.unavailable_champions(), top_k=6)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "draft": draft_dict,
                        "draft_sequence": [{"slot": s, "side": sd, "action": act} for s, sd, act in DRAFT_SEQUENCE],
                        "comp_profiles": {
                            "blue": analyze_comp_profile(blue_picks),
                            "red": analyze_comp_profile(red_picks),
                        },
                        "matchup": evaluate_draft_matchup(blue_picks, red_picks),
                        "next_game_pinches": next_pinches,
                        "contested_comfort": contested,
                        "recommendations": recs,
                        "available_champions": avail,
                        "champion_roles": {c: list(m.roles) for c, m in CHAMPION_CATALOG.items()},
                        "catalog_size": len(CHAMPION_CATALOG),
                    },
                    head_only=head_only,
                )
                return
            if parsed.path == "/api/scout":
                team_id = qs.get("team_id", ["apex-horizon"])[0]
                pool = app.store.get_team_champion_pool(team_id)
                macro = app.store.get_team_macro_profile(team_id)
                with app._lock:
                    unavailable = app.series.unavailable_champions()
                pinches = analyze_pool_pinches(pool, unavailable)
                role_depth = build_role_depth_summary(pool, unavailable)
                self._send_json(
                    HTTPStatus.OK,
                    {"macro": macro, "pool": pool, "pinch_alerts": pinches, "role_depth": role_depth},
                    head_only=head_only,
                )
                return
            if parsed.path == "/api/matchup-prep":
                with app._lock:
                    blue_id = qs.get("blue", [app.series.blue_team_id])[0]
                    red_id = qs.get("red", qs.get("opp", [app.series.red_team_id]))[0]
                    unavailable = app.series.unavailable_champions()
                blue_pool = app.store.get_team_champion_pool(blue_id)
                red_pool = app.store.get_team_champion_pool(red_id)
                blue_macro = app.store.get_team_macro_profile(blue_id)
                red_macro = app.store.get_team_macro_profile(red_id)
                prep = build_head_to_head_prep(
                    app.team_display_name(blue_id),
                    app.team_display_name(red_id),
                    blue_macro,
                    red_macro,
                    blue_pool,
                    red_pool,
                    unavailable,
                )
                self._send_json(HTTPStatus.OK, prep, head_only=head_only)
                return
            if parsed.path == "/api/export/series":
                with app._lock:
                    draft_dict = app.series.to_dict()
                    blue_picks = list(app.series.current_picks["blue"])
                    red_picks = list(app.series.current_picks["red"])
                payload = {
                    "version": "0.9.0",
                    "draft": draft_dict,
                    "comp_profiles": {
                        "blue": analyze_comp_profile(blue_picks),
                        "red": analyze_comp_profile(red_picks),
                    },
                    "matchup": evaluate_draft_matchup(blue_picks, red_picks),
                    "catalog_size": len(CHAMPION_CATALOG),
                }
                if qs.get("download", ["0"])[0] == "1":
                    raw = json.dumps(payload, indent=2).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self._send_security_headers()
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Disposition", 'attachment; filename="fearlesscoach-series.json"')
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    if not head_only:
                        self.wfile.write(raw)
                    return
                self._send_json(HTTPStatus.OK, payload, head_only=head_only)
                return
            if parsed.path == "/api/export/brief":
                opp = qs.get("opp", ["apex-horizon"])[0]
                pool = app.store.get_team_champion_pool(opp)
                macro = app.store.get_team_macro_profile(opp)
                opp_name = app.team_display_name(opp)
                with app._lock:
                    unavailable = app.series.unavailable_champions()
                    pinches = analyze_pool_pinches(pool, unavailable)
                    opp_pool, ally_pool = app.pools_for_active_turn(opp)
                    recs = recommend_next_actions(app.series, opponent_pool=opp_pool, top_k=5, ally_pool=ally_pool)
                    contested = analyze_contested_comfort(ally_pool, opp_pool, unavailable, top_k=5)
                    md = export_scouting_brief(app.series, opp_name, macro, pinches, recs, contested_comfort=contested)
                    draft_dict = app.series.to_dict()
                if qs.get("format", ["json"])[0] == "md":
                    raw = md.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self._send_security_headers()
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", 'attachment; filename="fearlesscoach-brief.md"')
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    if not head_only:
                        self.wfile.write(raw)
                    return
                self._send_json(HTTPStatus.OK, {"markdown": md, "draft": draft_dict}, head_only=head_only)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"}, head_only=head_only)

        def do_POST(self) -> None:  # noqa: N802
            with app._lock:
                app.http_requests += 1
            parsed = urlparse(self.path)
            try:
                body = self._read_json()
                if parsed.path == "/api/draft/action":
                    with app._lock:
                        entry = app.series.apply_action(
                            str(body.get("side") or ""),
                            str(body.get("action") or ""),
                            str(body.get("champion") or ""),
                        )
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"entry": entry, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/undo":
                    with app._lock:
                        reverted = app.series.undo_last_action()
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"reverted": reverted, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/swap-sides":
                    with app._lock:
                        swapped = app.series.swap_sides()
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"swapped": swapped, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/auto-step":
                    opp = str(body.get("opp") or "apex-horizon")
                    with app._lock:
                        turn = app.series.current_turn
                        if turn is None:
                            raise DraftError("draft_complete", "Draft is already complete.")
                        opp_pool, ally_pool = app.pools_for_active_turn(opp)
                        recs = recommend_next_actions(app.series, opponent_pool=opp_pool, top_k=1, ally_pool=ally_pool)
                        entry = app.series.apply_action(turn[1], turn[2], recs[0]["champion"])
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"entry": entry, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/auto-game":
                    opp = str(body.get("opp") or "apex-horizon")
                    with app._lock:
                        if app.series.is_game_draft_complete:
                            raise DraftError("draft_complete", "Draft is already complete.")
                        applied = 0
                        while not app.series.is_game_draft_complete:
                            turn = app.series.current_turn
                            assert turn is not None
                            opp_pool, ally_pool = app.pools_for_active_turn(opp)
                            recs = recommend_next_actions(app.series, opponent_pool=opp_pool, top_k=1, ally_pool=ally_pool)
                            app.series.apply_action(turn[1], turn[2], recs[0]["champion"])
                            applied += 1
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"steps_applied": applied, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/advance-game":
                    raw_winner = body.get("winner_side")
                    winner_side = str(raw_winner) if raw_winner not in (None, "") else None
                    with app._lock:
                        next_game = app.series.advance_game(winner_side=winner_side)
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"current_game": next_game, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/simulate-series":
                    opp = str(body.get("opp") or "apex-horizon")
                    with app._lock:
                        blue_id = app.series.blue_team_id
                        default_unswapped = blue_id == "c9-vanguard" and app.series.red_team_id == "apex-horizon"
                        red_id = opp if (opp and opp != blue_id and default_unswapped) else app.series.red_team_id
                        blue_pool = app.store.get_team_champion_pool(blue_id)
                        red_pool = app.store.get_team_champion_pool(red_id)
                        scout_pool = app.store.get_team_champion_pool(opp)
                        sim = simulate_series_drafts(app.series, blue_pool=blue_pool, red_pool=red_pool, scout_pool=scout_pool)
                    self._send_json(HTTPStatus.OK, sim)
                    return
                if parsed.path == "/api/draft/seed-locks":
                    champions = body.get("champions")
                    raw_game = body.get("current_game")
                    if raw_game is not None and (isinstance(raw_game, bool) or not isinstance(raw_game, int)):
                        raise ValueError("Field 'current_game' must be an integer when provided.")
                    with app._lock:
                        added = app.series.seed_series_locks(champions, current_game=raw_game)
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"seeded": added, "draft": draft_dict})
                    return
                if parsed.path == "/api/draft/reset":
                    opp = str(body.get("opp") or "apex-horizon")
                    raw_bo = body.get("best_of", 5)
                    if isinstance(raw_bo, bool) or not isinstance(raw_bo, int) or raw_bo not in (3, 5):
                        raise ValueError("Field 'best_of' must be 3 or 5.")
                    app.reset(opp_id=opp, best_of=raw_bo)
                    with app._lock:
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"draft": draft_dict})
                    return
                if parsed.path == "/api/grid/ingest":
                    raw_jsonl = body.get("jsonl")
                    if not isinstance(raw_jsonl, str) or not raw_jsonl.strip():
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "empty_jsonl", "message": "Field 'jsonl' must be a non-empty string."})
                        return
                    if len(raw_jsonl) > 512_000:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "payload_too_large", "message": "JSONL payload exceeds 512 KB limit."})
                        return
                    lines = [ln for ln in raw_jsonl.splitlines() if ln.strip()]
                    summary = app.store.ingest_jsonl_lines(lines)
                    with app._lock:
                        app.grid_ingests += 1
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "summary": {
                                "series_count": summary.series_count,
                                "games_count": summary.games_count,
                                "draft_actions_count": summary.draft_actions_count,
                                "undo_actions_count": summary.undo_actions_count,
                                "macro_events_count": summary.macro_events_count,
                                "spatial_samples_count": summary.spatial_samples_count,
                                "skipped_duplicates": summary.skipped_duplicates,
                            },
                            "teams": app.store.list_teams(),
                        },
                    )
                    return
                if parsed.path == "/api/grid/sync-series":
                    series_id = body.get("series_id")
                    if not isinstance(series_id, str) or not series_id.strip():
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "missing_series_id", "message": "Field 'series_id' must be a non-empty string."},
                        )
                        return
                    snapshot = app.store.get_series_draft_snapshot(series_id.strip())
                    if snapshot is None:
                        self._send_json(
                            HTTPStatus.NOT_FOUND,
                            {"error": "series_not_found", "message": f"Unknown GRID series: {series_id}"},
                        )
                        return
                    hydrated = FearlessSeriesState.from_grid_snapshot(snapshot)
                    with app._lock:
                        app.series = hydrated
                        draft_dict = app.series.to_dict()
                    self._send_json(HTTPStatus.OK, {"series_id": series_id.strip(), "draft": draft_dict})
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except PayloadTooLargeError as exc:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "payload_too_large", "message": str(exc)})
            except json.JSONDecodeError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json", "message": f"Invalid JSON payload: {exc.msg}"})
            except DraftError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": exc.code, "message": exc.message})
            except (ValueError, TypeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_payload", "message": str(exc)})

    server = ThreadingHTTPServer((host, port), Handler)
    return server, app


def main() -> None:
    parser = argparse.ArgumentParser(description="FearlessCoach local web workstation")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8789)
    args = parser.parse_args()
    server, app = create_server(args.host, args.port)
    print(f"FearlessCoach serving at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.store.close()


if __name__ == "__main__":
    main()
