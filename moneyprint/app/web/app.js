"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https:\/\//i.test(u || "") ? u : "");
const bad = (v) => v == null || v === "" || isNaN(v);
const nf = (v, d = 2) => (bad(v) ? "—" : Number(v).toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d }));
const money = (v) => (bad(v) ? "—" : `${nf(v)} ₺`);
const pct = (v) => (bad(v) ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}%${nf(Math.abs(v))}`);
const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const price = (v) => { const a = Math.abs(v); return nf(v, a >= 1000 ? 2 : a >= 1 ? 4 : 6); };  // USDT
const when = (t) => (t ? new Date(t * 1000).toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const dir = (v) => (v == null ? '<span class="muted">—</span>' : v ? '<span class="pos">▲ yukarı</span>' : '<span class="neg">▼ aşağı</span>');
// ağ hataları uzun teknik metin: yalnız baş kısmı gösterilir
const short = (e) => String(e).split(": HTTP")[0].slice(0, 90);
const LEVEL = { cikis: ["Ciddi", "n"], uyari: ["Tek kaynak", "w"], bilgi: ["Bilgi", "z"] };
const TITLES = { piyasa: "Piyasa", cuzdan: "Sahte cüzdan", haber: "Haberler", karne: "Test karnesi", ayar: "Ayarlar" };

let api = null;
let state = null;
let settings = null;
let view = "piyasa";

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
const fail = (e) => toast(e.message, true);

// içerik değişmediyse dokunma: seçili metin ve klavye odağı kaybolmasın
function html(el, content) {
  if (el._html !== content) { el.innerHTML = content; el._html = content; }
}
function rows(id, list, make, emptyText) {
  const body = $(`#${id}`);
  const cols = body.closest("table").tHead.rows[0].cells.length;
  html(body, (list || []).map(make).join("") || `<tr><td colspan="${cols}" class="empty">${esc(emptyText)}</td></tr>`);
}
const facts = (el, list) => html(el, list.map(([k, v, c]) => `<div><dt>${esc(k)}</dt><dd class="${c || ""}">${v}</dd></div>`).join(""));

// ---------- ekranlar ----------
const RENDER = {
  piyasa(d) {
    const p = d.piyasa || {}, ready = d.ts > 0;
    const gate = $("#gateState");
    gate.textContent = !ready ? (state.running ? "Fiyatlar okunuyor…" : "Bot duruyor") : p.acik ? "Alım yapılabilir" : "Alım yok";
    gate.className = "gate-state " + (ready && p.acik ? "pos" : "");
    $("#gateWhy").textContent = ready ? p.neden || "" : state.running ? "İlk tur birkaç dakika sürebilir." : "Sağ üstteki Başlat ile çalıştır.";
    facts($("#gateFacts"), ready && p.toplam > 0 ? [["BTC, 1 saatlik yön", dir(p.btc_1s)], ["BTC, 4 saatlik yön", dir(p.btc_4s)],
      ["Yükselen coin", `${esc(p.yukselen ?? "—")} / ${esc(p.toplam ?? "—")}`]] : []);

    const c = d.cuzdan || {};
    $("#heldSum").textContent = c.toplam == null ? "" : `Sahte cüzdan: ${money(c.toplam)} (${pct(c.getiri)})`;
    rows("heldBody", c.acik, (x) => `<tr><td><b>${esc(x.coin)}</b></td><td class="${cls(x.getiri)}">${pct(x.getiri)}</td><td>${price(x.giris)}</td><td>${price(x.fiyat)}</td><td>${price(x.stop)}</td></tr>`, "Elde coin yok.");

    $("#updated").textContent = d.ts ? `Son güncelleme ${when(d.ts)}` : "";
    rows("candBody", d.adaylar, (a) => `<tr><td><b>${esc(a.coin)}</b><div class="muted small">${esc(a.ad)}</div></td><td>${price(a.fiyat)}</td><td class="${cls(a.degisim_6s)}">${pct(a.degisim_6s)}</td><td class="nowrap">${["5", "15", "30", "60"].map((k) => { const up = (a.yesil || {})[k]; return `<span class="arrow ${up ? "pos" : "neg"}" title="${k} dk: ${up ? "yukarı" : "aşağı"}" aria-label="${k} dk ${up ? "yukarı" : "aşağı"}">${up ? "▲" : "▼"}</span>`; }).join("")}</td><td>${bad(a.hacim_kat) ? "—" : `${nf(a.hacim_kat, 1)} kat`}</td><td>${a.uygun ? '<span class="tag p">Uygun</span>' : esc(a.neden)}</td></tr>`, "Henüz aday yok.");
    const out = d.elenen || [];
    $("#outCount").textContent = `(${out.length})`;
    html($("#outList"), out.map((e) => `<li><b>${esc(e.coin)}</b> <span class="muted">${esc(e.neden)}</span></li>`).join(""));
  },

  cuzdan(d) {
    const c = d.cuzdan || {};
    $("#haltBox").classList.toggle("hidden", !c.alim_durdu);
    facts($("#walletFacts"), [["Toplam", money(c.toplam)], ["Boştaki para", money(c.nakit)], ["Başlangıç", money(c.butce)],
      ["Getiri", pct(c.getiri), cls(c.getiri)], ["Bugün", pct(c.gun_getiri), cls(c.gun_getiri)]]);
    rows("openBody", c.acik, (x) => `<tr><td><b>${esc(x.coin)}</b></td><td>${money(x.tutar)}</td><td class="${cls(x.getiri)}">${pct(x.getiri)}</td><td>${price(x.giris)}</td><td>${price(x.fiyat)}</td><td>${price(x.stop)}</td><td>${price(x.tepe)}</td><td>${when(x.alis_ts)}</td><td>${when(x.son_ts)}</td><td>${esc([x.yari_satildi ? "yarısı satıldı" : "", x.bekleyen || ""].filter(Boolean).join(", ") || "—")}</td></tr>`, "Açık alım yok.");
    html($("#pendingList"), (c.bekleyen_alis || []).map((b) => `<li>Alış bekliyor: <b>${esc(b.coin)}</b>, fiyat ${price(b.fiyat)}, ${when(b.ts)}</li>`).join(""));
    rows("tradeBody", d.islemler, (t) => `<tr><td><b>${esc(t.coin)}</b></td><td class="${cls(t.net_tl)}">${money(t.net_tl)}</td><td class="${cls(t.getiri)}">${pct(t.getiri)}</td><td>${price(t.giris)}<div class="muted small">${when(t.alis_ts)}</div></td><td>${price(t.cikis)}<div class="muted small">${when(t.satis_ts)}</div></td><td>${esc(t.neden)}</td></tr>`, "Henüz kapanan işlem yok.");
  },

  haber() {
    html($("#newsList"), (state.haberler || []).map((n) => {
      const [label, c] = LEVEL[n.seviye] || LEVEL.bilgi, url = safeUrl(n.url);
      return `<li><span class="tag ${c}">${label}</span><div><div>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(n.baslik)}</a>` : esc(n.baslik)}</div><div class="muted small">${esc([(n.coinler || []).join(", "), n.kaynak, n.resmi ? "resmi kaynak" : "", when(n.ts), n.neden].filter(Boolean).join(" · "))}</div></div></li>`;
    }).join("") || `<li class="empty">${state.running ? "Henüz haber yok." : "Henüz haber yok. Kaynaklar uygulama açıkken okunur."}</li>`);
    rows("srcBody", state.kaynaklar, (k) => `<tr><td>${esc(k.ad)}</td><td>${when(k.son)}</td><td>${bad(k.gecikme_dk) ? "—" : `${nf(k.gecikme_dk, 0)} dk`}</td><td class="${k.hata ? "neg" : "muted"}">${k.hata ? esc(short(k.hata)) : "yok"}</td></tr>`, "Kaynaklar henüz okunmadı.");
  },

  karne(d) {
    const k = d.karne || {}, r = k.rastgele || {};
    $("#verdict").textContent = k.sonuc || "Henüz sonuç yok";
    $("#since").textContent = k.baslangic ? `Sayım başlangıcı: ${typeof k.baslangic === "number" ? when(k.baslangic) : k.baslangic}` : "";
    facts($("#cardFacts"), d.karne ? [["Gün", nf(k.gun, 0)], ["Kapanan işlem", nf(k.islem, 0)], ["Botun getirisi", pct(k.getiri), cls(k.getiri)],
      ["Rastgele alımın getirisi", pct(r.getiri), cls(r.getiri)], ["Kazanan işlem", bad(k.kazanma) ? "—" : `%${nf(k.kazanma, 0)}`],
      ["En büyük düşüş", bad(k.dusus) ? "—" : `%${nf(Math.abs(k.dusus))}`], ["Şans payı puanı (2'den büyük olmalı)", nf(k.t)]] : []);
    const show = (v) => (typeof v === "number" ? nf(v, Number.isInteger(v) ? 0 : 2) : esc(v ?? "—"));
    rows("condBody", k.sartlar, (s) => `<tr><td>${esc(s.ad)}</td><td>${show(s.deger)}</td><td>${show(s.hedef)}</td><td>${s.tamam ? '<span class="tag p">✓ Tamam</span>' : '<span class="tag z">Henüz değil</span>'}</td></tr>`, "Henüz kayıt yok.");
    $("#ruleNo").textContent = d.kurallar_no ? `Kural numarası: ${d.kurallar_no}` : "";
    drawCurve(d.egri || []);
  },

  ayar() {
    const logs = state.logs || [];
    html($("#logList"), [...logs].reverse().map((l) => `<div class="log ${esc(l.level)}"><span class="muted">${when(l.ts)}</span> ${esc(l.msg)}</div>`).join("") || '<div class="empty">Kayıt yok.</div>');
  },
};

function drawCurve(points) {
  const canvas = $("#curve"), enough = points.length > 1;
  canvas.classList.toggle("hidden", !enough);
  $("#curveEmpty").classList.toggle("hidden", enough);
  const w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!enough || !w) return;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const g = canvas.getContext("2d");
  g.scale(dpr, dpr);
  const all = points.flatMap((p) => [p[1], p[2]]).filter((v) => !bad(v));
  let min = Math.min(...all), max = Math.max(...all);
  if (min === max) { min -= 1; max += 1; }
  const t0 = points[0][0], span = points[points.length - 1][0] - t0 || 1;
  const x = (t) => 6 + ((t - t0) / span) * (w - 12);
  const y = (v) => 16 + (1 - (v - min) / (max - min)) * (h - 24);
  g.font = "11px Segoe UI, sans-serif"; g.fillStyle = "#8592b0"; g.strokeStyle = "rgba(133,146,176,.2)";
  for (const v of [min, (min + max) / 2, max]) {
    g.beginPath(); g.moveTo(6, y(v)); g.lineTo(w - 6, y(v)); g.stroke();
    g.fillText(nf(v, Math.abs(max) >= 1000 ? 0 : 2), 8, y(v) - 3);
  }
  for (const [i, color, dash] of [[2, "#60a5fa", [5, 4]], [1, "#22c55e", []]]) {
    g.beginPath(); g.strokeStyle = color; g.lineWidth = 2; g.setLineDash(dash);
    points.forEach((p, n) => (n ? g.lineTo(x(p[0]), y(p[i])) : g.moveTo(x(p[0]), y(p[i]))));
    g.stroke();
  }
}

function render() {
  if (!state) return;
  const on = state.running, d = state.durum || {};
  $("#statusDot").classList.toggle("on", on);
  $("#statusText").textContent = on ? "Çalışıyor" : "Duruyor";
  const b = $("#toggleBtn");
  b.textContent = on ? "Durdur" : "Başlat";
  b.className = "btn " + (on ? "btn-ghost" : "btn-green");
  const err = state.hata || d.hata;
  $("#errBox").classList.toggle("hidden", !err);
  $("#errBox").textContent = err ? `Sorun: ${short(err)} (bot kendiliğinden yeniden dener)` : "";
  RENDER[view](d);
}

async function poll() {
  try { state = await call("state"); $("#toggleBtn").disabled = false; render(); }
  catch (e) { console.error(e); $("#statusText").textContent = "Durum okunamadı"; }
}

function show(v) {
  view = v;
  $$(".nav-item").forEach((b) => { b.classList.toggle("active", b.dataset.view === v); b.setAttribute("aria-current", b.dataset.view === v ? "page" : "false"); });
  $$(".view").forEach((s) => s.classList.toggle("hidden", s.id !== `view-${v}`));
  $("#viewTitle").textContent = TITLES[v];
  if (v === "ayar") loadSettings().catch(fail);
  render();
}

// ---------- ayarlar ----------
async function loadSettings() {
  fillForm(await call("get_settings"));
}
function fillForm(data) {
  settings = data;
  const f = $("#settingsForm").elements, s = data.settings;
  f.saat_bas.value = s.saat_bas; f.saat_son.value = s.saat_son;
  f.telegram.checked = !!s.notify.telegram;
  f.autostart.checked = !!s.autostart;
  f.telegram_token.value = data.secrets.telegram_token;
  f.telegram_chat_id.value = data.secrets.telegram_chat_id;
  $("#folder").textContent = data.folder;
}
function askReset() {
  const box = $("#confirmBox");
  box.returnValue = "";
  box.showModal();
  return new Promise((done) => box.addEventListener("close", () => done(box.returnValue === "evet"), { once: true }));
}
async function save(e) {
  e.preventDefault();
  if (!settings) return;
  const f = $("#settingsForm").elements;
  const s = { saat_bas: Number(f.saat_bas.value), saat_son: Number(f.saat_son.value), notify: { telegram: f.telegram.checked }, autostart: f.autostart.checked };
  if (s.saat_bas >= s.saat_son) return toast("Başlangıç saati bitişten önce olmalı.", true);
  const changed = s.saat_bas !== settings.settings.saat_bas || s.saat_son !== settings.settings.saat_son;
  if (changed && !(await askReset())) return;
  try {
    fillForm(await call("save_settings", s, { telegram_token: f.telegram_token.value, telegram_chat_id: f.telegram_chat_id.value }));
    toast("Ayarlar kaydedildi ✓");
    poll();
  } catch (err) { fail(err); }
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
  } catch (e) { fail(e); $("#updateBtn").disabled = false; }
}

// ---------- olaylar ----------
function bind() {
  $$(".nav-item").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
  $("#toggleBtn").addEventListener("click", async () => {
    const b = $("#toggleBtn");
    b.disabled = true;
    try { await call(state && state.running ? "stop" : "start"); await poll(); }
    catch (e) { fail(e); }
    finally { b.disabled = false; }
  });
  const f = $("#settingsForm").elements;
  for (let h = 0; h <= 24; h++) {
    const o = `<option value="${h}">${String(h).padStart(2, "0")}.00</option>`;
    if (h < 24) f.saat_bas.insertAdjacentHTML("beforeend", o);
    if (h > 0) f.saat_son.insertAdjacentHTML("beforeend", o);
  }
  $("#settingsForm").addEventListener("submit", save);
  $("#tgTest").addEventListener("click", () => call("test_telegram").then(() => toast("Deneme mesajı gönderildi. Gelmediyse Kayıtlar'a bak."), fail));
  $("#openFolder").addEventListener("click", () => call("open_folder").catch(fail));
  $("#chooseFolder").addEventListener("click", async () => {
    try { const r = await call("choose_folder"); if (r.changed) { toast("Klasör değişti ✓"); await loadSettings(); poll(); } }
    catch (e) { fail(e); }
  });
  $("#quitBtn").addEventListener("click", () => call("quit").catch(fail));
  $("#checkUpdate").addEventListener("click", () => checkUpdate(true));
  $("#updateBtn").addEventListener("click", installUpdate);
  window.addEventListener("resize", render);
}

async function init() {
  api = window.pywebview.api;
  bind();
  try { const v = await call("version"); $("#version").textContent = `v${v.version}`; } catch (e) { /* yoksay */ }
  await poll();
  window.appReady = true;
  setInterval(poll, 3000);
  checkUpdate(false);
  setInterval(() => checkUpdate(false), 6 * 3600 * 1000);
}

if (window.pywebview && window.pywebview.api) init();
else window.addEventListener("pywebviewready", init);
