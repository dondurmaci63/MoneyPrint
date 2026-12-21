"use strict";

// ---------- yardımcılar ----------
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https:\/\//i.test(u || "") ? u : "");
const nf = (v, d = 2) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d }));
const money = (v) => `${nf(v)} ₺`;
const pct = (v) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${nf(v)}%`);
const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const smart = (v) => { const a = Math.abs(v); return nf(v, a >= 1000 ? 2 : a >= 1 ? 4 : 6); };
const ts = (t) => { if (!t) return ""; const ms = t > 1e12 ? t : t * 1000; return new Date(ms).toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); };
const ago = (t) => { const s = Date.now() / 1000 - t; if (s < 3600) return `${Math.max(1, Math.round(s / 60))} dk önce`; if (s < 86400) return `${Math.round(s / 3600)} sa önce`; return `${Math.round(s / 86400)} gün önce`; };
const MARKET = { crypto: "Binance TR" };
const KIND = { web: "İnternet", youtube: "YouTube", telegram: "Telegram" };
const STRAT = { regime: "Rejim takibi", trend: "Trend takibi", meanrev: "Dipten dönüş", breakout: "Kırılım" };

let api = null;
let state = null;
let settings = null;
let view = "dashboard";

async function call(name, ...args) {
  const res = await api[name](...args);
  if (!res || !res.ok) throw new Error((res && res.error) || "Bilinmeyen hata");
  return res.data;
}

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), 4200);
}

// ---------- gezinme ----------
const TITLES = { dashboard: "Panel", trades: "İşlemler", history: "Geçmiş test", learning: "Öğrenme", news: "Haberler", brain: "Akıllı ayar", settings: "Ayarlar", logs: "Kayıtlar" };
function show(v) {
  view = v;
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
  $$(".view").forEach((s) => s.classList.toggle("hidden", s.id !== `view-${v}`));
  $("#viewTitle").textContent = TITLES[v];
  if (v === "settings") loadSettings();
  render();
}

// ---------- grafik ----------
function drawLine(canvas, series, opts = {}) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return false;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const g = canvas.getContext("2d");
  g.scale(dpr, dpr);
  g.clearRect(0, 0, w, h);
  if (!series || series.length < 2) return false;
  const pad = opts.pad ?? { l: 8, r: 8, t: opts.axis ? 18 : 10, b: opts.axis ? 8 : 6 };
  const vals = series.map((p) => p[1]);
  const other = opts.compare && opts.compare.length > 1 ? opts.compare.map((p) => p[1]) : [];
  let min = Math.min(...vals, ...other), max = Math.max(...vals, ...other);
  if (min === max) { min -= 1; max += 1; }
  const x = (i) => pad.l + (i / (series.length - 1)) * (w - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - min) / (max - min)) * (h - pad.t - pad.b);
  const up = vals[vals.length - 1] >= vals[0];
  const color = opts.color || (up ? "#22c55e" : "#ef4444");
  if (opts.axis) {
    g.strokeStyle = "rgba(133,146,176,.15)"; g.lineWidth = 1;
    g.fillStyle = "#8592b0"; g.font = "11px Segoe UI, sans-serif";
    for (let k = 0; k <= 3; k++) {
      const v = min + (k / 3) * (max - min), yy = y(v);
      g.beginPath(); g.moveTo(pad.l, yy); g.lineTo(w - pad.r, yy); g.stroke();
      g.fillText(nf(v, 0), pad.l + 2, yy - 3);
    }
  }
  const grad = g.createLinearGradient(0, pad.t, 0, h);
  grad.addColorStop(0, up ? "rgba(34,197,94,.28)" : "rgba(239,68,68,.25)");
  grad.addColorStop(1, "rgba(0,0,0,0)");
  g.beginPath();
  series.forEach((p, i) => (i ? g.lineTo(x(i), y(p[1])) : g.moveTo(x(i), y(p[1]))));
  g.strokeStyle = color; g.lineWidth = opts.width || 2; g.lineJoin = "round"; g.stroke();
  g.lineTo(x(series.length - 1), h - pad.b); g.lineTo(x(0), h - pad.b); g.closePath();
  g.fillStyle = grad; g.fill();
  if (other.length) {
    // iki seri farklı sayıda nokta içerebilir: zamana göre yerleştir
    const t0 = series[0][0], t1 = series[series.length - 1][0];
    g.beginPath();
    opts.compare.forEach((p, i) => { const px = pad.l + ((p[0] - t0) / (t1 - t0)) * (w - pad.l - pad.r); i ? g.lineTo(px, y(p[1])) : g.moveTo(px, y(p[1])); });
    g.strokeStyle = "#60a5fa"; g.lineWidth = 1.5; g.stroke();
  }
  return true;
}

// ---------- çizim ----------
function totals() {
  const ms = Object.values(state.markets || {});
  const sum = (k) => ms.reduce((a, m) => a + (m[k] || 0), 0);
  const eq = sum("equity"), budget = sum("budget");
  return { eq, budget, pnl: eq - budget, pnlPct: budget ? (eq / budget - 1) * 100 : 0, reserved: sum("reserved") };
}

function renderHeader() {
  const on = state.running;
  $("#statusDot").classList.toggle("on", on);
  $("#statusText").textContent = on ? "Çalışıyor" : "Durdu";
  const b = $("#toggleBtn");
  b.textContent = on ? "■ Durdur" : "▶ Başlat";
  b.className = "btn " + (on ? "btn-red" : "btn-green");
  const live = state.mode === "live";
  const mb = $("#modeBadge");
  mb.textContent = live ? "CANLI" : "PAPER";
  mb.classList.toggle("live", live);
  $("#marketBadge").textContent = "Binance TR";
  const w = state.warnings || [];
  $("#warnBox").classList.toggle("hidden", !w.length);
  $("#warnBox").innerHTML = w.map((x) => `<div>⚠ ${esc(x)}</div>`).join("") + (w.length ? `<div>Ayarlar'daki "En iyi ayarları bul" tuşu bunları düzeltir.</div>` : "");
}

function renderDashboard() {
  const t = totals();
  const has = Object.keys(state.markets || {}).length > 0;
  $("#kEquity").textContent = has ? money(t.eq) : "—";
  $("#kBudget").textContent = has ? `bütçe ${money(t.budget)}` : "botu başlat";
  $("#kPnl").textContent = has ? money(t.pnl) : "—";
  $("#kPnl").className = "kpi-value " + cls(t.pnl);
  $("#kPnlPct").textContent = has ? pct(t.pnlPct) : "";
  $("#kReserved").textContent = has ? money(t.reserved) : "—";
  $("#kWin").textContent = state.stats.closed ? `%${nf(state.stats.win_rate, 0)}` : "—";
  $("#kClosed").textContent = `${state.stats.closed} kapanan işlem`;

  // portföy grafiği: pazarların değerlerini zamana göre topla
  const byTs = new Map();
  (state.equity || []).forEach((r) => byTs.set(r.ts, (byTs.get(r.ts) || 0) + r.value));
  const series = Array.from(byTs.entries()).sort((a, b) => a[0] - b[0]);
  $("#equityChart").classList.remove("hidden");
  const drawn = drawLine($("#equityChart"), series, { axis: true });
  $("#equityEmpty").classList.toggle("hidden", drawn);
  $("#equityChart").classList.toggle("hidden", !drawn);

  // izleme listesi
  const wl = $("#watchlist");
  const rows = [];
  for (const m of Object.values(state.markets || {})) {
    for (const [sym, p] of Object.entries(m.prices || {})) {
      const s = state.sentiments[sym] ?? 0;
      const sc = s > 0.1 ? "p" : s < -0.1 ? "n" : "z";
      const label = s > 0.1 ? "olumlu" : s < -0.1 ? "olumsuz" : "nötr";
      rows.push(`<div class="wl-row">
        <div><div class="wl-sym">${esc(sym)}</div><div class="wl-sub">Binance TR</div></div>
        <canvas class="spark" data-sym="${esc(sym)}" data-m="${esc(m.market)}" height="30"></canvas>
        <div class="wl-price">${smart(p.price)}<div class="wl-sub ${cls(p.change24)}">${pct(p.change24)}</div></div>
        <div class="senti ${sc}" title="haber skoru ${nf(s)}">${label}</div></div>`);
    }
  }
  wl.innerHTML = rows.join("") || `<div class="empty">Bot başlayınca fiyatlar burada görünecek.</div>`;
  $$(".spark", wl).forEach((c) => {
    const p = state.markets[c.dataset.m].prices[c.dataset.sym];
    drawLine(c, (p.chart || []).map((v, i) => [i, v]), { pad: { l: 2, r: 2, t: 4, b: 4 }, width: 1.5 });
  });

  // açık pozisyonlar
  const pos = [];
  for (const m of Object.values(state.markets || {})) for (const p of m.positions) pos.push({ ...p, market: m.market });
  $("#posTable tbody").innerHTML = pos.map((p) => `<tr>
    <td><b>${esc(p.symbol)}</b></td>
    <td>${nf(p.qty, 6)}</td><td>${smart(p.entry)}</td><td>${smart(p.price)}</td>
    <td>${smart(p.stop)}</td><td>${smart(p.target)}</td>
    <td class="${cls(p.pnl)}">${money(p.pnl)} <span class="small">(${pct(p.pnl_pct)})</span></td></tr>`).join("");
  $("#posTable").classList.toggle("hidden", !pos.length);
  $("#posEmpty").classList.toggle("hidden", !!pos.length);
  $("#posCount").textContent = pos.length ? `${pos.length} pozisyon` : "";

  const halted = Object.values(state.markets || {}).filter((m) => m.halted);
  const errs = Object.values(state.markets || {}).filter((m) => m.error);
  if (halted.length) $("#posCount").textContent += " · günlük zarar limiti doldu, yarına kadar yeni işlem yok";
  if (errs.length) $("#posCount").textContent += ` · veri hatası: ${errs.map((m) => m.error).join("; ")}`;

  renderGuard();
  $("#miniTrades").innerHTML = state.trades.slice(0, 6).map(tradeLi).join("") || `<div class="empty">Henüz işlem yok.</div>`;
  $("#miniNews").innerHTML = state.news.slice(0, 6).map(newsLi).join("") || `<div class="empty">Henüz haber yok.</div>`;
}

function renderGuard() {
  const fg = state.fear_greed;
  const ring = $("#fngRing");
  if (fg) {
    const v = fg.value;
    const color = v >= 75 ? "#ef4444" : v >= 55 ? "#f6b13a" : v >= 45 ? "#94a3b8" : v >= 25 ? "#60a5fa" : "#22c55e";
    ring.style.setProperty("--v", v);
    ring.style.setProperty("--c", color);
    $("#fngVal").textContent = v;
    $("#fngLabel").textContent = `Korku & Açgözlülük: ${fg.label}`;
  }
  const cm = (state.markets || {}).crypto;
  $("#fngRisk").textContent = cm ? (cm.risk_multiplier < 1 ? `Kripto riski x${nf(cm.risk_multiplier)} (temkinli mod)` : "Kripto riski normal") : "";
  const ms = Object.values(state.markets || {});
  $("#gStrategy").textContent = ms.map((m) => `${STRAT[m.params.strategy_name] || m.params.strategy_name}`).join(" · ") || "—";
  const killed = ms.some((m) => m.protection.killed);
  const paused = ms.filter((m) => m.protection.paused);
  const pt = $("#gProtect");
  if (killed) { pt.textContent = "🛑 Acil kilit açık"; pt.className = "neg"; }
  else if (paused.length) { pt.textContent = `⏸ Mola: ${paused.map((m) => m.protection.pause_reason).join("; ")}`; pt.className = "neg"; }
  else { pt.textContent = ms.length ? "✓ Normal" : "—"; pt.className = ms.length ? "pos" : ""; }
  $("#unlockBtn").classList.toggle("hidden", !(killed || paused.length));
  $("#gRefresh").textContent = state.last_refresh ? ago(state.last_refresh) : "henüz yok";
}

function tradeLi(t) {
  const buy = t.side === "buy";
  return `<div class="li"><div class="li-main"><div class="li-title"><span class="tag ${buy ? "buy" : "sell"}">${buy ? "AL" : "SAT"}</span> <b>${esc(t.symbol)}</b> @ ${smart(t.price)}</div>
    <div class="li-sub">${ts(t.ts)} · ${esc(t.reason)}</div></div>
    <div class="${cls(t.pnl)}">${buy ? "" : money(t.pnl)}</div></div>`;
}

function newsLi(n) {
  const s = n.score, sc = s > 0.1 ? "p" : s < -0.1 ? "n" : "z";
  const url = safeUrl(n.url);
  const title = url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title);
  const assets = (n.assets || "").split(",").filter((a) => a && !a.startsWith("#")).join(", ");
  return `<div class="li"><div class="li-main"><div class="li-title">${title}</div>
    <div class="li-sub">${esc(KIND[n.kind] || n.kind)} · ${esc(n.source)} · ${ago(n.published)}${assets ? " · " + esc(assets) : ""}</div></div>
    <div class="senti ${sc}">${s > 0 ? "+" : ""}${nf(s)}</div></div>`;
}

function renderTrades() {
  const rows = state.trades.map((t) => `<tr><td>${ts(t.ts)}</td>
    <td>${t.mode === "live" ? "CANLI" : "paper"}</td><td><b>${esc(t.symbol)}</b></td>
    <td><span class="tag ${t.side === "buy" ? "buy" : "sell"}">${t.side === "buy" ? "AL" : "SAT"}</span></td>
    <td>${smart(t.price)}</td><td>${nf(t.qty, 6)}</td><td class="${cls(t.pnl)}">${t.side === "sell" ? money(t.pnl) : ""}</td><td>${esc(t.reason)}</td></tr>`);
  $("#tradeTable tbody").innerHTML = rows.join("");
  $("#tradeTable").classList.toggle("hidden", !rows.length);
  $("#tradeEmpty").classList.toggle("hidden", !!rows.length);
}

function renderHistory() {
  const d = state.dataset || {};
  $("#dataBar").style.width = `${d.running ? d.progress : d.last ? 100 : 0}%`;
  $("#dataMsg").textContent = d.running ? `İndiriliyor… ${d.message}` : d.last ? `Son güncelleme ${ago(d.last)} · ${d.message || ""}` : "Henüz indirilmedi.";
  $("#dataBtn").disabled = !!d.running;
  const tst = state.test_status || {};
  $("#testBtn").disabled = !!tst.running || !!d.running;
  const r = state.history_test;
  $("#testMsg").textContent = tst.running ? "Test çalışıyor…" : tst.message || (r ? `Son test ${ago(r.ts)}` : "Henüz test yapılmadı.");
  if (!r) { $("#testEmpty").classList.remove("hidden"); $("#testChart").classList.add("hidden"); $("#yearly").innerHTML = ""; return; }
  $("#tRet").textContent = pct(r.getiri); $("#tRet").className = "kpi-value " + cls(r.getiri);
  $("#tRange").textContent = `${r.baslangic} → ${r.bitis} · ${STRAT[r.strateji] || r.strateji}`;
  $("#tUsd").textContent = r.dolar_getiri == null ? "" : `dolar bazında ${pct(r.dolar_getiri)}`;
  $("#tUsdt").textContent = r.usdt_tut == null ? "pariteleri eşit al, hiç satma" : `sadece USDT tutsaydın ${pct(r.usdt_tut)}`;
  $("#tBh").textContent = pct(r.al_tut); $("#tBh").className = "kpi-value " + cls(r.al_tut);
  $("#tDd").textContent = `%${nf(r.max_dusus, 1)}`;
  $("#tBhDd").textContent = `al ve tutta %${nf(r.al_tut_dusus, 1)}`;
  $("#tTrades").textContent = r.islem;
  $("#tWin").textContent = `kazanma %${nf(r.kazanma, 0)}`;
  $("#testChart").classList.remove("hidden");
  const drawn = drawLine($("#testChart"), r.egri || [], { axis: true, compare: r.al_tut_egri });
  $("#testEmpty").classList.toggle("hidden", drawn);
  $("#testKill").classList.toggle("hidden", !r.kilit);
  $("#testKill").textContent = r.kilit ? `🛑 Acil kilit ${r.kilit} tarihinde devreye girdi. Bot o günden sonra yeni işlem açmadı.` : "";
  const cmp = r.karsilastirma || [];
  const top = Math.max(...cmp.map((c) => c.getiri));
  $("#cmpTable tbody").innerHTML = cmp.map((c) => `<tr><td><b>${STRAT[c.strateji] || esc(c.strateji)}</b></td><td class="${cls(c.getiri)}">${pct(c.getiri)}</td><td>%${nf(c.max_dusus, 1)}</td><td>${c.islem}</td><td>%${nf(c.kazanma, 0)}</td><td>${c.getiri === top ? '<span class="tag buy">en iyi</span>' : ""}${c.kilit ? ` <span class="small neg">kilit: ${esc(c.kilit)}</span>` : ""}</td></tr>`).join("");
  $("#cmpTable").classList.toggle("hidden", !cmp.length);
  $("#cmpEmpty").classList.toggle("hidden", !!cmp.length);
  $("#yearly").innerHTML = Object.entries(r.yillik || {}).map(([y, v]) => `<div class="param"><b class="${cls(v)}">${pct(v)}</b><span>${esc(y)}</span></div>`).join("");
}

function groupRows(d) {
  return Object.entries(d || {}).map(([k, v]) => `<tr><td><b>${esc(k)}</b></td><td>${v.islem}</td><td>%${nf(v.basari, 0)}</td><td class="${cls(v.ortalama)}">${pct(v.ortalama)}</td></tr>`).join("");
}

function renderLearning() {
  const l = state.learning || {};
  const a = l.analysis;
  const sw = $("#learnSwitch");
  sw.classList.toggle("on", !!l.on);
  sw.setAttribute("aria-checked", String(!!l.on));
  $("#learnMsg").textContent = l.on ? `Çalışıyor: ${l.message}` : "Kapalı";
  $("#lRounds").textContent = l.rounds || 0;
  $("#lTrades").textContent = a ? `${a.islem} sahte işlem` : "";
  $("#lWin").textContent = a && a.islem ? `%${nf(a.basari, 0)}` : "—";
  $("#lAvg").textContent = a && a.islem ? `${pct(a.ort_kazanc)} / ${pct(a.ort_kayip)}` : "—";
  $("#lCand").textContent = a ? a.umutlu_aday : 0;
  $("#learnNotes").innerHTML = (a ? a.notlar : ["Öğrenme modunu açınca ilk analiz bir dakika içinde burada görünür."]).map((n) => `<li>${esc(n)}</li>`).join("");
  $("#lCoin tbody").innerHTML = groupRows(a && a.coin);
  $("#lYear tbody").innerHTML = groupRows(a && a.yil);
}

function renderNews() {
  const f = $("#newsFilter").value;
  const items = state.news.filter((n) => f === "all" || n.kind === f);
  $("#newsList").innerHTML = items.map(newsLi).join("");
  $("#newsEmpty").classList.toggle("hidden", !!items.length);
  $("#newsErrors").innerHTML = (state.news_errors || []).map((e) => `<div>⚠ ${esc(e)}</div>`).join("");
}

const PARAM_LABELS = { strategy_name: "Strateji", ema_fast: "Hızlı EMA", ema_slow: "Yavaş EMA", ema_trend: "Trend EMA", rsi_max_entry: "RSI üst sınır", bb_period: "Bollinger periyodu", bb_k: "Bollinger genişliği", rsi_low: "Dip RSI sınırı", donchian: "Kırılım mum sayısı", stop_atr: "Stop (ATR x)", regime_ensemble: "EMA oylaması", regime_lengths: "Oylama EMA'ları", regime_buy_votes: "Almak için oy", regime_sell_votes: "Satmak için en fazla oy", regime_band: "Rejim bandı", take_profit_atr: "Kâr al (ATR x)", trailing_atr: "İz süren stop (ATR x)" };
const PARAM_FOR = { regime: ["regime_ensemble", "regime_lengths", "regime_buy_votes", "regime_sell_votes"], trend: ["ema_fast", "ema_slow", "rsi_max_entry"], meanrev: ["bb_period", "bb_k", "rsi_low"], breakout: ["donchian", "rsi_max_entry"] };
function renderBrain() {
  const box = [];
  for (const m of Object.values(state.markets || {})) {
    box.push(`<div class="param" style="grid-column:1/-1;background:none;padding:2px 0"><span>${esc(m.name)}</span></div>`);
    const sn = m.params.strategy_name;
    const keys = ["strategy_name", ...(PARAM_FOR[sn] || []), "ema_trend", "stop_atr", "take_profit_atr", "trailing_atr"];
    for (const k of keys) {
      const v = m.params[k];
      const shown = k === "strategy_name" ? esc(STRAT[v] || v)
        : k === "regime_ensemble" ? (v ? "açık" : "kapalı")
        : k === "regime_lengths" ? esc(v)
        : k === "regime_band" ? `%${nf(v * 100, 1)}`
        : k === "trailing_atr" && !v ? "kapalı"
        : k === "take_profit_atr" && v >= 50 ? "hedef yok" : nf(v, Number.isInteger(v) ? 0 : 1);
      box.push(`<div class="param"><b>${shown}</b><span>${PARAM_LABELS[k] || esc(k)}</span></div>`);
    }
  }
  $("#paramBox").innerHTML = box.join("") || `<div class="empty">Bot başlayınca görünür.</div>`;
  const o = state.optimizer;
  $("#optBar").style.width = `${o.running ? o.progress : 0}%`;
  $("#optMsg").textContent = o.running ? `Çalışıyor… ${o.message}` : `Son durum: ${o.message}`;
  $("#optBtn").disabled = o.running;
  const rows = state.optimizations.map((r) => `<tr><td>${ts(r.ts)}</td><td>${MARKET[r.market] || esc(r.market)}</td>
    <td>${nf(r.train_score)}</td><td>${nf(r.test_score)}</td><td class="${cls(r.test_return)}">${pct(r.test_return)}</td>
    <td>${r.adopted ? '<span class="tag buy">benimsendi</span>' : '<span class="muted">korundu</span>'} <span class="small muted">${esc(r.note)}</span></td></tr>`);
  $("#optTable tbody").innerHTML = rows.join("");
  $("#optTable").classList.toggle("hidden", !rows.length);
  $("#optEmpty").classList.toggle("hidden", !!rows.length);
}

function renderLogs() {
  $("#logList").innerHTML = state.logs.slice().reverse().map((l) => `<div class="log ${esc(l.level)}"><span class="lv">${esc(l.level)}</span> ${ts(l.ts)} — ${esc(l.msg)}</div>`).join("");
}

function render() {
  if (!state) return;
  renderHeader();
  ({ dashboard: renderDashboard, trades: renderTrades, history: renderHistory, learning: renderLearning, news: renderNews, brain: renderBrain, logs: renderLogs }[view] || (() => {}))();
}

async function poll() {
  try {
    state = await call("state");
    render();
  } catch (e) {
    console.error(e);
  }
}

// ---------- ayarlar ----------
function getPath(o, p) { return p.split(".").reduce((a, k) => (a == null ? a : a[k]), o); }
function setPath(o, p, v) { const ks = p.split("."); let a = o; ks.slice(0, -1).forEach((k) => (a = a[k] = a[k] || {})); a[ks.at(-1)] = v; }

function fillForm(s, secrets) {
  const form = $("#settingsForm");
  $$("[name]", form).forEach((el) => {
    let v = getPath(s, el.name);
    if (el.type === "checkbox") el.checked = !!v;
    else if (Array.isArray(v)) el.value = el.tagName === "TEXTAREA" ? v.join("\n") : v.join(", ");
    else if (el.hasAttribute("data-pct")) el.value = +(v * 100).toFixed(3);
    else el.value = v ?? "";
  });
  $$("[data-secret]", form).forEach((el) => (el.value = secrets[el.dataset.secret] || ""));
  $("#liveWarn").classList.toggle("hidden", s.mode !== "live");
}

async function loadSettings() {
  try {
    settings = await call("get_settings");
    fillForm(settings.settings, settings.secrets);
    $("#folderPath").textContent = settings.folder;
  } catch (e) { toast(e.message, true); }
}

function readForm() {
  const form = $("#settingsForm");
  const s = JSON.parse(JSON.stringify(settings.settings));
  s.market = "crypto";
  $$("[name]", form).forEach((el) => {
    const cur = getPath(s, el.name);
    let v;
    if (el.type === "checkbox") v = el.checked;
    else if (Array.isArray(cur)) v = el.value.split(el.tagName === "TEXTAREA" ? /\n+/ : /[,\n]+/).map((x) => x.trim()).filter(Boolean);
    else if (el.type === "number") v = el.hasAttribute("data-pct") ? Number(el.value) / 100 : Number(el.value);
    else v = el.value;
    setPath(s, el.name, v);
  });
  const secrets = {};
  $$("[data-secret]", form).forEach((el) => (secrets[el.dataset.secret] = el.value));
  return { s, secrets };
}

// ---------- en iyi ayarlar ----------
function bindWizard() {
  const segs = ["#wizGoal", "#wizDd", "#wizRe"];
  segs.forEach((id) => $$("button", $(id)).forEach((b) => b.addEventListener("click", () => $$("button", $(id)).forEach((x) => x.classList.toggle("on", x === b)))));
  const val = (id) => $("button.on", $(id)).dataset.v;
  const close = () => $("#wizModal").classList.add("hidden");
  $("#wizOpen").addEventListener("click", () => {
    if (!settings) return;
    $("#wizBudget").value = settings.settings.crypto.budget;
    $("#wizForm").classList.remove("hidden");
    $("#wizResult").classList.add("hidden");
    $("#wizModal").classList.remove("hidden");
  });
  $("#wizClose").addEventListener("click", close);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  $("#wizRun").addEventListener("click", async (e) => {
    const b = e.currentTarget;
    b.disabled = true; b.textContent = "Adaylar deneniyor…";
    try {
      const r = await call("best_settings", { goal: val("#wizGoal"), max_drawdown: Number(val("#wizDd")), reinvest: Number(val("#wizRe")), budget: Number($("#wizBudget").value) }, true);
      const same = (x) => x.pariteler === r.chosen.pariteler && x.yatirim_orani === r.chosen.yatirim_orani;
      const rows = r.results.map((x) => `<tr class="${same(x) ? "chosen" : ""}"><td>${esc(x.pariteler)}</td><td>%${nf(x.yatirim_orani * 100, 0)}</td><td class="${cls(x.yillik)}">${pct(x.yillik)}</td><td>%${nf(x.max_dusus, 1)}</td><td>${same(x) ? "✓ seçildi" : ""}</td></tr>`).join("");
      $("#wizResult").innerHTML = `<p><b>Ayarlandı ✓ ${esc(r.chosen.pariteler)}, paranın %${nf(r.chosen.yatirim_orani * 100, 0)} kadarı piyasaya girer.</b></p><p class="muted">${esc(r.note)} Geçmiş sonuç gelecek garantisi değildir.</p>` +
        (rows ? `<table class="table"><thead><tr><th>Coinler</th><th>Pay</th><th>Yıllık getiri</th><th>En büyük düşüş</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : "");
      $("#wizForm").classList.add("hidden");
      $("#wizResult").classList.remove("hidden");
      await loadSettings(); poll();
    } catch (err) { toast(err.message, true); }
    finally { b.disabled = false; b.textContent = "Bul ve uygula"; }
  });
}

// ---------- güncelleme ----------
async function checkUpdate(manual = false) {
  try {
    const u = await call("check_update");
    if (u.available) {
      $("#updateBox").classList.remove("hidden");
      $("#updateVer").textContent = `v${u.latest}`;
      $("#updateBtn").dataset.url = u.url;
      $("#updateBtn").dataset.sha = u.sha_url || "";
    } else if (manual) toast(`En güncel sürümü kullanıyorsun (v${u.current}).`);
  } catch (e) { if (manual) toast("Güncelleme denetlenemedi: " + e.message, true); }
}

async function installUpdate() {
  const url = $("#updateBtn").dataset.url;
  if (!url) return;
  $("#updateBtn").disabled = true;
  $("#updateProg").classList.remove("hidden");
  try {
    await call("install_update", url, $("#updateBtn").dataset.sha || "");
    const t = setInterval(async () => {
      const p = await call("update_status");
      if (p.total) $("#updateBar").style.width = `${(p.done / p.total) * 100}%`;
      if (p.error) { clearInterval(t); toast("Güncelleme başarısız: " + p.error, true); $("#updateBtn").disabled = false; }
    }, 500);
  } catch (e) { toast(e.message, true); $("#updateBtn").disabled = false; }
}

// ---------- olaylar ----------
function bind() {
  $$(".nav-item").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
  $("#toggleBtn").addEventListener("click", async () => {
    const b = $("#toggleBtn");
    b.disabled = true;
    try { await call(state && state.running ? "stop" : "start"); await poll(); }
    catch (e) { toast(e.message, true); }
    finally { b.disabled = false; }
  });
  $("#dataBtn").addEventListener("click", async () => { try { await call("sync_dataset"); toast("Veri seti indiriliyor, ilk sefer birkaç dakika sürebilir."); poll(); } catch (e) { toast(e.message, true); } });
  $("#testBtn").addEventListener("click", async () => { try { await call("run_history_test", $("#testYear").value || null); toast("Geçmiş test başladı."); poll(); } catch (e) { toast(e.message, true); } });
  $("[name=mode]").addEventListener("change", (e) => $("#liveWarn").classList.toggle("hidden", e.target.value !== "live"));
  $("#settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const { s, secrets } = readForm();
    try { settings = await call("save_settings", s, secrets); fillForm(settings.settings, settings.secrets); toast("Ayarlar kaydedildi ✓"); poll(); }
    catch (err) { toast(err.message, true); }
  });
  $("#resetBtn").addEventListener("click", () => { if (settings) fillForm({ ...settings.defaults }, settings.secrets); toast("Varsayılanlar yüklendi, kaydetmeyi unutma."); });
  $("#newsFilter").addEventListener("change", renderNews);
  $("#newsRefresh").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try { const n = await call("refresh_news"); toast(`${n} yeni haber toplandı`); await poll(); }
    catch (err) { toast(err.message, true); }
    finally { e.target.disabled = false; }
  });
  $("#optBtn").addEventListener("click", async () => { try { await call("optimize"); toast("Optimizasyon başladı, birkaç dakika sürebilir."); poll(); } catch (e) { toast(e.message, true); } });
  $("#tgTest").addEventListener("click", async () => { try { await call("test_telegram"); toast("Test mesajı gönderildi ✓"); } catch (e) { toast(e.message, true); } });
  $("#openFolder").addEventListener("click", () => call("open_folder").catch((e) => toast(e.message, true)));
  $("#chooseFolder").addEventListener("click", async () => {
    try { const r = await call("choose_folder"); if (r.changed) { toast("Veri klasörü değişti ✓"); loadSettings(); poll(); } }
    catch (e) { toast(e.message, true); }
  });
  const yr = new Date().getFullYear();
  for (let y = yr; y > yr - 4; y--) $("#testYear").insertAdjacentHTML("beforeend", `<option value="${y}">${y} ve sonrası</option>`);
  $("#learnSwitch").addEventListener("click", async (e) => {
    const b = e.currentTarget, on = !(state && state.learning && state.learning.on);
    b.disabled = true;
    try { await call("set_learning", on); toast(on ? "Öğrenme modu açık, arkada çalışıyor." : "Öğrenme modu kapandı."); await poll(); }
    catch (err) { toast(err.message, true); }
    finally { b.disabled = false; }
  });
  $("#openReports").addEventListener("click", () => call("open_folder", "reports").catch((e) => toast(e.message, true)));
  $("#quitBtn").addEventListener("click", () => call("quit").catch((e) => toast(e.message, true)));
  bindWizard();
  $("#checkUpdate").addEventListener("click", () => checkUpdate(true));
  $("#refreshBtn").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try { const r = await call("refresh_data"); toast(`Veriler yenilendi (${r.candles} mum${r.fear_greed != null ? ", endeks " + r.fear_greed : ""})`); await poll(); }
    catch (err) { toast(err.message, true); }
    finally { e.target.disabled = false; }
  });
  $("#unlockBtn").addEventListener("click", async () => { try { await call("unlock"); toast("Kilit kaldırıldı"); poll(); } catch (e) { toast(e.message, true); } });
  // Acil durdur: yanlışlıkla basılmasın diye iki adımlı (ilk tık hazırlar, ikinci tık uygular)
  $("#panicBtn").addEventListener("click", async () => {
    const b = $("#panicBtn");
    if (!b.classList.contains("armed")) {
      b.classList.add("armed");
      b.textContent = "Emin misin? Tüm pozisyonlar kapanır";
      clearTimeout(b._t);
      b._t = setTimeout(() => { b.classList.remove("armed"); b.textContent = "🛑 Acil durdur"; }, 5000);
      return;
    }
    clearTimeout(b._t);
    b.classList.remove("armed");
    b.textContent = "🛑 Acil durdur";
    try { const n = await call("panic"); toast(`Acil durdur: ${n} pozisyon kapatıldı, bot durdu.`); poll(); }
    catch (e) { toast(e.message, true); }
  });
  $("#updateBtn").addEventListener("click", installUpdate);
  window.addEventListener("resize", () => render());
}

async function init() {
  api = window.pywebview.api;
  bind();
  try { const v = await call("version"); $("#version").textContent = `v${v.version}`; } catch (e) { /* yoksay */ }
  await poll();
  setInterval(poll, 3000);
  checkUpdate(false);
  setInterval(() => checkUpdate(false), 6 * 3600 * 1000);
}

if (window.pywebview && window.pywebview.api) init();
else window.addEventListener("pywebviewready", init);
