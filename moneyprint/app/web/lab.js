"use strict";
// 1.4 öğrenme ekranı. Yardımcılar ($, esc, nf, pct, cls, call, toast, show) app.js'te.
const LAB_VIEWS = { league: renderLeague, compare: renderCompare, learn: renderLearn, exam: renderExam, data: renderData };
const SERIES = ["#3987e5", "#d95926", "#199e70", "#c98500"];
let lab = null, selBot = null, cmpSel = [], cmpColor = {}, cmpHover = null;

const E = () => (lab && lab.ekran) || null;
const lbl = (k) => { const e = E().etiketler; return e.ad[k] || k; };
const val = (k, v) => {
  const m = E().etiketler.deger[k] || {};
  let s = String(v);
  if (typeof v === "boolean") s = v ? "True" : "False";
  for (const c of [s, Number.isInteger(v) ? `${v}.0` : s]) if (m[c] !== undefined) return m[c];
  return typeof v === "number" ? String(v).replace(".", ",") : s;
};
const p1 = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${nf(v, 1)}%`);
const signed = (v) => `<span class="${cls(v)}">${p1(v)}</span>`;
const dayText = (d) => (d < 1 ? `${Math.max(0, Math.round(d * 24))} saat` : `${nf(d, 0)} gün`);
const date = (ms) => new Date(ms).toLocaleDateString("tr-TR");
const PARAM_ORDER = ["strategy_name", "interval", "coin_secim", "coin_k", "exposure", "max_pos", "cash_usdt", "market_filter", "stop_atr", "take_profit_atr", "trailing_atr", "vol_target", "max_dd_pct", "cooldown_candles"];
const paramsOf = (p) => [...PARAM_ORDER.filter((k) => k in p), ...Object.keys(p).filter((k) => !PARAM_ORDER.includes(k) && k !== "random_seed")];
const botTitle = (p) => `${val("strategy_name", p.strategy_name)}, ${val("interval", p.interval)}, ${val("coin_secim", p.coin_secim)}`;
const STATUS = { "kazandı": ["win", "★ Kazandı"], "önde": ["lead", "▲ Önde"], deneniyor: ["try", "Deneniyor"], "kıyas": ["", "Kıyas"], zar: ["", "Zar atan"] };

async function labPoll() {
  try { lab = await call("lab"); renderLab(); } catch (e) { console.error(e); }
  window.labReady = true;
}

function renderLab() {
  if (!lab) return;
  const on = lab.acik, e = E();
  const sw = $("#labSwitch");
  sw.classList.toggle("on", on); sw.setAttribute("aria-checked", String(on));
  $("#labDot").classList.toggle("on", lab.calisiyor);
  $("#labText").textContent = !on ? "Öğrenme kapalı" : lab.yanit_yok ? "Yanıt bekleniyor" : lab.calisiyor ? "Öğreniyor" : "Başlıyor";
  $$("#power button").forEach((b) => b.classList.toggle("on", b.dataset.v === lab.guc));
  if (e && view in LAB_VIEWS) LAB_VIEWS[view](e);
  else if (!e) $("#nowText").textContent = on ? "Öğrenme süreci başlıyor…" : "Öğrenme kapalı. Sağ üstteki anahtardan açabilirsin.";
}

// ---------- canlı lig ----------
function renderLeague(e) {
  const s = e.sezon, v = e.veri, t = e.lig.tablo, x = e.sinav;
  const w = e.is.is || "";
  const step = /Sınav/.test(w) && !/izleniyor/.test(w) ? 2 : /yarışıyor/.test(w) ? 1 : /izleniyor/.test(w) ? 3 : /eri/.test(w) ? 0 : 1;
  const items = [["Veri", v.coin ? `${v.coin} coin hazır` : "iniyor", v.coin > 0],
    ["Eleme", `${nf(s.sezonda, 0)} / ${nf(s.hedef, 0)} ayar`, s.sezonda >= s.hedef],
    ["Sınav", x ? `sınav ${x.no}: ${x.gecen} geçti` : "eleme bitince", !!x],
    ["Canlı lig", t.length ? `${t.filter((r) => r.no).length} bot yarışta` : "bekliyor", t.length > 0]];
  $("#steps").innerHTML = items.map(([a, b, ok], i) => `<li class="${i === step && lab.acik ? "now-step" : ok ? "ok" : ""}"><i class="n">${ok && i !== step ? "✓" : i + 1}</i><div><b>${a}</b><span>${esc(b)}</span></div></li>`).join("");
  $("#nowText").textContent = lab.acik ? w : "Öğrenme kapalı. Sağ üstteki anahtardan açabilirsin.";
  $("#nowEta").textContent = lab.acik && step === 1 && s.kalan_sn ? `sınava yaklaşık ${s.kalan_sn > 5400 ? nf(s.kalan_sn / 3600, 1) + " saat" : Math.max(1, Math.round(s.kalan_sn / 60)) + " dk"}` : step === 3 && s.sinava_gun ? `yeni sınava ${nf(s.sinava_gun, 0)} gün` : "";
  $("#nowBar").style.width = `${e.is.yuzde ?? 0}%`;
  $("#liveErr").textContent = e.canli.hata ? "Canlı fiyat alınamıyor. İnternet bağlantını kontrol et, uygulama kendiliğinden yeniden deneyecek." : "";

  $("#kTrials").textContent = nf(s.deneme, 0);
  $("#kTrialsSub").textContent = s.sn_deneme ? `ayar başına ${nf(s.sn_deneme, 1)} sn` : "";
  $("#kPassed").textContent = x ? `${x.gecen} / ${x.adaylar.length}` : "—";
  $("#kPassedSub").textContent = x ? "ayar 6 testin hepsini geçti" : "ilk sınav elemeden sonra";
  const bots = t.filter((r) => r.no && r.kaynak !== "zar"), lead = bots[0];
  $("#kLead").textContent = lead ? lead.ad : "—";
  $("#kLeadSub").textContent = lead ? `${p1(lead.getiri)}, ${dayText(lead.gun)}` : "";
  const win = bots.find((r) => r.durum === "kazandı");
  $("#kWinner").textContent = win ? win.ad : "Henüz yok";
  $("#kWinnerSub").textContent = win ? "bütün koşulları sağladı" : `en az ${e.lig.sart_gun} gün ve ${e.lig.sart_islem} işlem gerekir`;
  $("#leagueHint").textContent = t.length ? `Her bot 10.000 sahte TL ile başladı. Ayrıntı için bota tıkla. Son fiyat: ${e.canli.son ? ts(e.canli.son) : "bekleniyor"}` : "";

  $("#leagueTable tbody").innerHTML = t.map((r, i) => {
    const [c, n] = STATUS[r.durum] || ["", r.durum];
    return `<tr ${r.no ? `data-no="${r.no}"` : ""} class="${r.no ? "" : "ref"} ${r.no === selBot ? "sel" : ""}"><td class="muted">${r.sira}</td><td><b>${esc(r.ad)}</b></td><td><span class="st ${c}">${n}</span></td><td>${signed(r.getiri)}</td><td>${signed(r.getiri_usd)}</td><td>%${nf(r.dusus, 1)}</td><td>${r.no ? r.islem : "—"}</td><td>${dayText(r.gun)}</td><td><canvas data-i="${i}"></canvas></td></tr>`;
  }).join("");
  $$("#leagueTable canvas").forEach((c) => drawLine(c, t[c.dataset.i].egri, { width: 1.5 }));
  $("#leagueTable").classList.toggle("hidden", !t.length);
  $("#leagueEmpty").classList.toggle("hidden", !!t.length);
  renderBot(t.find((r) => r.no === selBot), e);

  const rows = e.lig.gunluk.slice(0, 40);
  $("#journal tbody").innerHTML = rows.map(journalRow).join("");
  $("#journal").classList.toggle("hidden", !rows.length);
  $("#journalEmpty").classList.toggle("hidden", !!rows.length);
}

const journalRow = (j) => `<tr><td>${ts(j.ts)}${j.gec ? ' <span class="muted small" title="Uygulama o saatte kapalıydı ya da bağlantı yoktu">sonradan</span>' : ""}</td><td>${esc(j.bot)}</td><td><span class="tag ${j.yon === "AL" ? "buy" : "sell"}">${j.yon}</span></td><td>${esc(j.coin.replace("_TRY", ""))}</td><td>${smart(j.fiyat)}</td><td>${j.kz_yuzde == null ? "" : signed(j.kz_yuzde)}</td><td class="muted">${esc(j.neden)}</td></tr>`;

function renderBot(r, e) {
  const box = $("#botCard");
  box.classList.toggle("hidden", !r);
  if (!r) return;
  const k = r.kosullar;
  const li = (ok, t) => `<li><span class="${ok ? "yes" : "no"}">${ok ? "✓" : "○"}</span> ${t}</li>`;
  const cond = !k ? '<p class="muted">Bu bot yalnızca kıyas için: hiçbir şey bilmeden rastgele alıp satar.</p>' : `<ul class="cond">${li(k.sinav, "6 testin hepsini geçti" + (r.sinav ? ` (şu an ${r.sinav.not}/6)` : " (sınava girmedi)"))}${li(k.gun, `${e.lig.sart_gun} gün canlı (${nf(r.gun, 0)})`)}${li(k.islem, `${e.lig.sart_islem} kapanmış işlem (${r.islem})`)}${li(k.kiyas, "Al-bekle, sepet, USDT ve zar atanın önünde")}${li(k.tutarli, "Canlı sonuç sınavla uyumlu")}</ul>`;
  const open = r.acik.length ? `<div class="kv">${r.acik.map((a) => `<span>${esc(a.coin.split("~")[0].replace("_TRY", ""))}</span><span>${signed(a.kz)}</span>`).join("")}</div>` : `<p class="muted">Açık işlemi yok, ${r.usdt > 0 ? "parası USDT'de" : "nakitte"} bekliyor.</p>`;
  box.innerHTML = `<div class="card-head"><h3>${esc(r.ad)} <span class="muted small">${esc(botTitle(r.p))}${r.haber ? ", olumsuz haberde almaz" : ""}</span></h3><button class="btn btn-ghost btn-sm" id="botClose">Kapat</button></div>
    <div class="bot-cols"><div><h4>Ayarları</h4><div class="kv">${paramsOf(r.p).map((q) => `<span>${esc(lbl(q))}</span><span>${esc(val(q, r.p[q]))}</span>`).join("")}</div></div>
    <div><h4>Kazanan sayılması için</h4>${cond}</div><div><h4>Açık işlemleri</h4>${open}</div></div>`;
  $("#botClose").addEventListener("click", () => { selBot = null; renderLab(); });
}

// ---------- karşılaştır ----------
const idOf = (r) => (r.no ? `b${r.no}` : r.id);
function renderCompare(e) {
  const t = e.lig.tablo;
  cmpSel = cmpSel.filter((id) => t.some((r) => idOf(r) === id));
  if (!cmpSel.length && t.length) for (const r of [t.find((q) => q.no && q.kaynak !== "zar"), t.find((q) => q.id === "BTC al-bekle"), t.find((q) => q.kaynak === "zar")]) if (r) pick(idOf(r));
  $("#cmpChips").innerHTML = t.map((r) => `<button class="chip ${cmpSel.includes(idOf(r)) ? "on" : ""}" data-id="${esc(idOf(r))}">${esc(r.ad)}</button>`).join("");
  const rows = cmpSel.map((id) => t.find((r) => idOf(r) === id));
  $("#cmpLegend").innerHTML = rows.map((r) => `<span><i style="background:${cmpColor[idOf(r)]}"></i>${esc(r.ad)} <b>${p1(r.getiri)}</b></span>`).join("");
  const ok = drawMulti($("#cmpChart"), rows);
  $("#cmpChartEmpty").classList.toggle("hidden", ok);
  const line = (n, f) => `<tr><td>${n}</td>${rows.map((r) => `<td>${f(r)}</td>`).join("")}</tr>`;
  let html = `<thead><tr><th></th>${rows.map((r) => `<th>${esc(r.ad)}</th>`).join("")}</tr></thead><tbody>`;
  html += line("Getiri (TL)", (r) => signed(r.getiri)) + line("Getiri ($)", (r) => signed(r.getiri_usd)) + line("Ortak dönem getirisi", (r) => signed(r.ortak)) + line("En büyük düşüş", (r) => `%${nf(r.dusus, 1)}`) + line("Kapanan işlem", (r) => (r.no ? r.islem : "—")) + line("Kârlı işlem oranı", (r) => (r.kazanma == null ? "—" : `%${nf(r.kazanma, 0)}`)) + line("Sınav", (r) => (r.sinav ? `${r.sinav.not}/6 test` : "—"));
  const keys = [...new Set(rows.flatMap((r) => (r.p ? paramsOf(r.p) : [])))];
  for (const k of keys) {
    const vs = rows.filter((r) => r.p).map((r) => (k in r.p ? val(k, r.p[k]) : "—"));
    const diff = new Set(vs).size > 1;
    html += `<tr><td>${esc(lbl(k))}</td>${rows.map((r) => `<td class="${diff && r.p ? "diff" : ""}">${r.p && k in r.p ? esc(val(k, r.p[k])) : "—"}</td>`).join("")}</tr>`;
  }
  $("#cmpGrid").innerHTML = html + "</tbody>";
}
function pick(id) {
  if (cmpSel.includes(id)) { cmpSel = cmpSel.filter((x) => x !== id); delete cmpColor[id]; return; }
  if (cmpSel.length >= 4) { toast("En çok 4 bot seçebilirsin."); return; }
  cmpColor[id] = SERIES.find((c) => !cmpSel.some((x) => cmpColor[x] === c));  // renk bota bağlı kalır, sıraya değil
  cmpSel.push(id);
}
function drawMulti(cv, rows) {
  const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!w) return true;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, w, h);
  const ser = rows.map((r) => ({ c: cmpColor[idOf(r)], n: r.ad, d: r.egri.map(([t, v]) => [t, (v / 10000 - 1) * 100]) })).filter((s) => s.d.length > 1);
  if (!ser.length) return false;
  const all = ser.flatMap((s) => s.d);
  const t0 = Math.min(...all.map((d) => d[0])), t1 = Math.max(...all.map((d) => d[0]), t0 + 1);
  let lo = Math.min(0, ...all.map((d) => d[1])), hi = Math.max(0, ...all.map((d) => d[1]));
  const m = Math.max((hi - lo) * 0.08, 0.1); lo -= m; hi += m;
  const X = (t) => 52 + ((t - t0) / (t1 - t0)) * (w - 64), Y = (v) => 10 + (1 - (v - lo) / (hi - lo)) * (h - 36);
  g.font = "11px Segoe UI, sans-serif"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = lo + (i / 4) * (hi - lo);
    g.strokeStyle = "rgba(133,146,176,.13)"; g.beginPath(); g.moveTo(52, Y(v)); g.lineTo(w - 12, Y(v)); g.stroke();
    g.fillStyle = "#8592b0"; g.textAlign = "right"; g.fillText(`${nf(v, 1)}%`, 46, Y(v) + 4);
  }
  g.strokeStyle = "rgba(133,146,176,.5)"; g.beginPath(); g.moveTo(52, Y(0)); g.lineTo(w - 12, Y(0)); g.stroke();
  const f = (t) => (t1 - t0 < 3 * 864e5 ? ts(t) : date(t));
  g.textAlign = "left"; g.fillText(f(t0), 52, h - 6); g.textAlign = "right"; g.fillText(f(t1), w - 12, h - 6);
  for (const s of ser) {
    g.strokeStyle = s.c; g.lineWidth = 2; g.lineJoin = "round"; g.beginPath();
    s.d.forEach(([t, v], i) => (i ? g.lineTo(X(t), Y(v)) : g.moveTo(X(t), Y(v)))); g.stroke();
  }
  const tip = $("#cmpTip");
  if (cmpHover == null || cmpHover < 52 || cmpHover > w - 12) { tip.classList.add("hidden"); return true; }
  const raw = t0 + ((cmpHover - 52) / (w - 64)) * (t1 - t0);
  const th = all.reduce((a, d) => (Math.abs(d[0] - raw) < Math.abs(a - raw) ? d[0] : a), all[0][0]);  // en yakın ölçüme otur
  const hx = X(th);
  g.strokeStyle = "rgba(232,237,247,.35)"; g.lineWidth = 1; g.beginPath(); g.moveTo(hx, 10); g.lineTo(hx, h - 26); g.stroke();
  const lines = ser.map((s) => {
    const past = s.d.filter((d) => d[0] <= th), d = past[past.length - 1];
    if (!d) return "";
    g.fillStyle = "#0e1629"; g.beginPath(); g.arc(hx, Y(d[1]), 6, 0, 7); g.fill();
    g.fillStyle = s.c; g.beginPath(); g.arc(hx, Y(d[1]), 4, 0, 7); g.fill();
    return `<div><i style="display:inline-block;width:10px;height:3px;background:${s.c};margin-right:6px;vertical-align:middle"></i>${esc(s.n)} <b>${p1(d[1])}</b></div>`;
  });
  tip.innerHTML = `<div class="muted">${ts(th)}</div>${lines.join("")}`;
  tip.classList.remove("hidden");
  tip.style.left = hx > w / 2 ? "auto" : `${hx + 14}px`; tip.style.right = hx > w / 2 ? `${w - hx + 14}px` : "auto";
  return true;
}

// ---------- ne öğrendik ----------
function groupTable(rows, title) {
  if (!rows || !rows.length) return `<div class="empty">İlk sınavdan sonra dolar.</div>`;
  return `<table class="table"><thead><tr><th>${title}</th><th>İşlem</th><th>Kârlı</th><th>Ortalama</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.ad.replace("_TRY", ""))}</b></td><td>${nf(r.islem, 0)}</td><td>%${nf(r.basari, 0)}</td><td>${signed(r.ortalama)}</td></tr>`).join("")}</tbody></table>`;
}
function renderLearn(e) {
  const d = e.dersler, g = d.gruplar;
  $("#lessonNotes").innerHTML = d.notlar.map((n) => `<li>${esc(n)}</li>`).join("");
  const all = d.ayarlar.flatMap((a) => a.degerler.map((v) => v.ortanca));
  const lo = Math.min(...all), hi = Math.max(...all);
  $("#effects").innerHTML = d.ayarlar.slice(0, 14).map((a) => `<div class="effect"><h4>${esc(a.etiket)}<span>fark ${nf(a.etki, 1)} puan</span></h4>${a.degerler.map((v) => `<div class="ev" title="${v.n} deneme"><span>${esc(v.etiket)}</span><div class="dot-track"><i style="left:${hi > lo ? ((v.ortanca - lo) / (hi - lo)) * 100 : 50}%"></i></div><b>${nf(v.ortanca, 1)}</b></div>`).join("")}</div>`).join("") || `<div class="empty">Yeterli deneme birikince görünür.</div>`;
  $("#gMarket").innerHTML = groupTable([...(g.piyasa || []), ...(g.yil || [])], "Dönem");
  const c = g.coin || [];
  $("#gCoin").innerHTML = groupTable(c.length > 12 ? [...c.slice(0, 6), ...c.slice(-6)] : c, c.length > 12 ? "En iyi 6 ve en zayıf 6" : "Coin");
  $("#gExit").innerHTML = groupTable(g.cikis, "Çıkış nedeni");
  $("#gNews").innerHTML = d.haber.length ? `<table class="table"><thead><tr><th>Durum</th><th>Gün</th><th>BTC artan</th><th>Ortalama</th></tr></thead><tbody>${d.haber.map((r) => `<tr><td><b>${esc(r.durum)}</b></td><td>${r.gun}</td><td>%${nf(r.artan, 0)}</td><td>${signed(r.ort_7gun)}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">Haber geçmişi inince dolar.</div>`;
}

// ---------- sınav ----------
const TEST_INFO = { zaman: "Elemede hiç görmediği son dönemde BTC'yi, sepeti ve doları geçmeli.", coin: "Hiç görmediği coinlerde de sepetten iyi olmalı.", masraf: "Komisyon ve fiyat kayması iki katına çıksa da ayakta kalmalı.", zar: "Zar atan 30 botun %95'inden iyi olmalı.", komsu: "Ayarı biraz değişince bozulmamalı.", sans: "Çok deneme yapıldığı için şansla öne çıkmış olmamalı." };
function renderExam(e) {
  $("#testList").innerHTML = Object.entries(e.testler).map(([k, n]) => `<div><b>${esc(n)}</b>${TEST_INFO[k] || ""}</div>`).join("");
  const x = e.sinav;
  $("#examTitle").textContent = x ? `Sınav ${x.no} sonuçları` : "Sınav sonuçları";
  $("#examHint").textContent = x ? `${date(x.bas)} - ${date(x.bit)}, ${nf(x.deneme, 0)} ayar arasından` : "";
  $("#examNote").innerHTML = !x ? "İlk sınav eleme bitince kendiliğinden yapılır." : (x.gecen ? `<b>${x.gecen} ayar bütün testleri geçti.</b> Canlı ligde de kendilerini göstermeleri gerekiyor.` : "<b>Hiçbir ayar bütün testleri geçemedi.</b> En yakınları canlı ligde denenmeye devam ediyor.") + (x.pbo != null ? ` Elemede en iyi görünenin aslında ortalamanın altında kalma olasılığı %${nf(x.pbo * 100, 0)}.` : "") + (x.tekrar ? " Sınav dönemi önceki sınavla kısmen aynı, bu yüzden asıl kanıt canlı lig." : "");
  const tests = Object.keys(e.testler);
  $("#examTable thead").innerHTML = x ? `<tr><th>Ayar</th>${tests.map((k) => `<th>${esc(e.testler[k])}</th>`).join("")}<th>Yıllık ($)</th><th>Düşüş</th><th>İşlem</th></tr>` : "";
  $("#examTable tbody").innerHTML = x ? x.adaylar.slice(0, 20).map((r) => `<tr><td><b>${esc(botTitle(r.p))}</b></td>${tests.map((k) => `<td><span class="${r.gecti[k] ? "yes" : "no"}">${r.gecti[k] ? "✓" : "✗"}</span></td>`).join("")}<td>${signed(r.zaman.yillik_usd)}</td><td>%${nf(r.zaman.dusus, 1)}</td><td>${r.zaman.islem}</td></tr>`).join("") + Object.entries(x.kiyas).map(([k, v]) => `<tr class="muted"><td>${esc(k)}</td><td colspan="${tests.length}">kıyas</td><td>${signed(v.yillik_usd)}</td><td>%${nf(v.dusus, 1)}</td><td>—</td></tr>`).join("") : "";
  $("#topTable tbody").innerHTML = e.sezon.en_iyi.map((r) => `<tr><td><b>${esc(botTitle(r.p))}</b></td><td>${nf(r.skor, 1)}</td><td>${signed(r.yillik_usd)}</td><td>%${nf(r.dusus, 1)}</td><td>${signed(r.dusen_piyasa)}</td><td>${r.islem}</td></tr>`).join("");
}

// ---------- veri ve raporlar ----------
let openReport = null;
// Raporların kullandığı kadar Markdown: başlık, liste, tablo, kalın. Metin önce kaçırılır.
function md(text) {
  const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  let out = "", table = 0, list = false;
  for (const l of text.split("\n")) {
    const row = l.startsWith("|");
    if (!row && table) { out += "</tbody></table></div>"; table = 0; }
    if (!l.startsWith("- ") && list) { out += "</ul>"; list = false; }
    if (row) {
      if (/^\|(-+\|)+$/.test(l)) continue;
      const cells = l.slice(1, -1).split(" | ").map((c) => c.trim());
      out += table++ ? `<tr>${cells.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>` : `<div class="scroll"><table class="table"><thead><tr>${cells.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>`;
    } else if (/^#+ /.test(l)) out += `<h4>${inline(l.replace(/^#+ /, ""))}</h4>`;
    else if (l.startsWith("- ")) { if (!list) { out += '<ul class="notes">'; list = true; } out += `<li>${inline(l.slice(2))}</li>`; }
    else if (l.trim()) out += `<p>${inline(l)}</p>`;
  }
  return out + (table ? "</tbody></table></div>" : "") + (list ? "</ul>" : "");
}
const box = (n, v) => `<div class="param"><b>${v}</b><span>${n}</span></div>`;
function renderData(e) {
  const v = e.veri, h = e.haber;
  $("#dataBox").innerHTML = box("coin", nf(v.coin, 0)) + box("saatlik mum", nf(v.mum, 0)) + box("tamlık", `%${nf(v.tamlik, 2)}`) + box("listeden kalkan coin", nf(v.listeden_kalkan, 0)) + box("eksik saat", nf(v.eksik_saat, 0)) + box("ani sıçrama", nf(v.ani_sicrama, 0)) + box("başlangıç", v.ilk ? date(Date.parse(v.ilk)) : "—") + box("son gün", v.son ? date(Date.parse(v.son)) : "—") + box("bozuk mum", nf(v.bozuk, 0));
  $("#newsBox").innerHTML = box("gün haber tonu", nf(h.gecmis_gun, 0)) + box("gün korku endeksi", nf(h.korku_gun, 0)) + box("arşivlenen haber", nf(h.arsiv, 0)) + (h.ilk ? box("haber başlangıcı", date(Date.parse(h.ilk))) + box("haber son gün", date(Date.parse(h.son))) : "");
  const wait = Math.max(1, Math.ceil(((h.tekrar || 0) - Date.now() / 1000) / 60));
  $("#newsErr").textContent = h.hata ? `Haber tonu kaynağı (GDELT) şu an ${h.hata === "yoğun" ? "yoğun" : "yanıt vermiyor"}. Yaklaşık ${wait} dakika sonra kendiliğinden yeniden denenecek, öğrenme bu sırada sürüyor.` : h.gecmis_gun ? "" : "Haber tonu geçmişi birazdan inecek.";
  $("#reportList").innerHTML = e.raporlar.map((r) => `<button class="chip ${r === openReport ? "on" : ""}" data-r="${esc(r)}">${esc(r.replace("haftalik/", "Haftalık ").replace("gunluk/", "Günlük ").replace(".md", ""))}</button>`).join("") || `<span class="muted">İlk rapor lig başlayınca yazılır.</span>`;
  const ns = h.liste || [], up = ns.filter((n) => n.score > 0.1).length, down = ns.filter((n) => n.score < -0.1).length;
  $("#newsMood").textContent = ns.length ? `Son ${ns.length} haber: ${up} olumlu, ${down} olumsuz, ${ns.length - up - down} nötr` : "";
  $("#labNews").innerHTML = (h.liste || []).slice(0, 15).map((n) => `<div class="li"><div class="li-main"><div class="li-title">${safeUrl(n.url) ? `<a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)}</div><div class="li-sub">${esc(n.source)}, ${ago(n.published)}</div></div><span class="senti ${n.score > 0.1 ? "p" : n.score < -0.1 ? "n" : "z"}">${n.score > 0.1 ? "olumlu" : n.score < -0.1 ? "olumsuz" : "nötr"}</span></div>`).join("") || `<div class="empty">Haberler toplanıyor.</div>`;
  $("#retired").innerHTML = e.lig.dusenler.length ? `<table class="table"><thead><tr><th>Bot</th><th>Neden</th><th>Son getiri</th><th>Süre</th></tr></thead><tbody>${e.lig.dusenler.map((b) => `<tr><td><b>${esc(b.ad)}</b></td><td class="muted">${esc(b.neden)}</td><td>${b.son ? signed(b.son.getiri) : "—"}</td><td>${b.son ? dayText(b.son.gun) : "—"}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">Henüz ayrılan yok.</div>`;
  if (settings) { $("#labFolder").textContent = settings.folder; $("#labAuto").checked = !!settings.settings.autostart; }
}

function initLab() {
  const act = (fn) => async (ev) => { try { await fn(ev); } catch (e) { toast(e.message, true); } };
  $("#labSwitch").addEventListener("click", act(async () => {
    const b = $("#labSwitch"), on = !(lab && lab.acik);
    b.disabled = true;
    try { await call("lab_on", on); toast(on ? "Öğrenme açıldı." : "Öğrenme durdu, kaldığı yerden devam eder."); await labPoll(); } finally { b.disabled = false; }
  }));
  $("#power").addEventListener("click", act(async (e) => { const v = e.target.dataset.v; if (v) { await call("lab_power", v); await labPoll(); } }));
  $("#leagueTable").addEventListener("click", (e) => { const r = e.target.closest("tr[data-no]"); if (r) { selBot = selBot === +r.dataset.no ? null : +r.dataset.no; renderLab(); if (selBot) $("#botCard").scrollIntoView({ block: "nearest" }); } });
  $("#cmpChips").addEventListener("click", (e) => { if (e.target.dataset.id) { pick(e.target.dataset.id); renderLab(); } });
  $("#cmpChart").addEventListener("mousemove", (e) => { cmpHover = e.offsetX; if (E()) drawMulti($("#cmpChart"), cmpSel.map((id) => E().lig.tablo.find((r) => idOf(r) === id)).filter(Boolean)); });
  $("#cmpChart").addEventListener("mouseleave", () => { cmpHover = null; $("#cmpTip").classList.add("hidden"); renderLab(); });
  $("#openLab").addEventListener("click", act(() => call("open_folder", "reports")));
  $("#reportList").addEventListener("click", act(async (e) => {
    const r = e.target.dataset.r;
    if (!r) return;
    openReport = openReport === r ? null : r;
    $("#reportView").classList.toggle("hidden", !openReport);
    if (openReport) $("#reportView").innerHTML = md(await call("lab_report", r));
    renderLab();
  }));
  $("#labZip").addEventListener("click", act(async (e) => {
    e.target.disabled = true;
    try { const p = await call("lab_package"); toast(`Paket hazır: ${p.split(/[\\/]/).pop()}`); } finally { e.target.disabled = false; }
  }));
  $("#openData").addEventListener("click", act(() => call("open_folder", "data")));
  $("#labChoose").addEventListener("click", act(async () => { const r = await call("choose_folder"); if (r.changed) { toast("Klasör değişti ✓"); await loadSettings(); lab = null; labPoll(); } }));
  $("#labAuto").addEventListener("change", act(async (e) => { await call("set_autostart", e.target.checked); await loadSettings(); toast("Kaydedildi ✓"); }));
  labPoll();
  setInterval(labPoll, 3000);
}
