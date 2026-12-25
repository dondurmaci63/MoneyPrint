"use strict";
// 1.4.7 ekranı. Yardımcılar ($, esc, nf, cls, call, toast, show, ts, TITLES) app.js'te.
const LAB_VIEWS = { train: renderToday, compare: renderGrowth, learn: renderMistakes, exam: renderExam, data: renderData };
const LAB_TITLES = { train: "Bugün", compare: "Gelişim", learn: "Hata defteri", exam: "Sınav", data: "Veri ve raporlar" };
const SERIES = { sistem: ["Sistem", "#f6b13a"], btc: ["BTC al-bekle", "#3987e5"], sepet: ["Sepet", "#199e70"] };
let lab = null, curveHover = null, diaryAll = false, bookAll = false;

const E = () => (lab && lab.ekran && lab.ekran.surum === 6 ? lab.ekran : {});  // eski sürümün ekranı gösterilmez
const p1 = (v, d = 1) => (v == null ? "—" : `${v > 0 ? "+" : ""}${nf(v, d)}%`);
const signed = (v, d) => `<span class="${cls(v)}">${p1(v, d)}</span>`;
const share = (v) => (v == null ? "—" : `%${nf(v, 0)}`);
const date = (ms) => (ms == null || isNaN(ms) ? "—" : new Date(ms).toLocaleDateString("tr-TR", { timeZone: "UTC" }));
const width = (v) => Math.min(100, Math.max(0, v || 0));
const bar = (v, max = 100) => `<div class="share"><i style="width:${width((v / max) * 100)}%"></i></div>`;
const range = (a, b) => (a == null || b == null ? "—" : `${p1(a)} ile ${p1(b)} arası`);
const verdict = (ok, yes = "✓ Geçti", no = "✗ Kaldı") => (ok == null ? '<span class="muted">henüz yok</span>' : `<span class="${ok ? "pos" : "neg"}">${ok ? yes : no}</span>`);
const none = (text = "Henüz yok.") => `<div class="empty">${text}</div>`;
const kpi = (id, value, sub = "") => { $(`#${id}`).textContent = value; $(`#${id}Sub`).textContent = sub; };

/** Tabloyu doldurur; satır yoksa tablo yerine "henüz yok" yazısı kalır. */
function fill(id, rows, row) {
  const list = rows || [];
  $(`#${id} tbody`).innerHTML = list.map(row).join("");
  $(`#${id}`).classList.toggle("hidden", !list.length);
  $(`#${id}Empty`).classList.toggle("hidden", !!list.length);
}
const items = (id, list, empty = "Henüz yok.") => { $(`#${id}`).innerHTML = list && list.length ? list.map((t) => `<li>${esc(t)}</li>`).join("") : `<li class="muted">${empty}</li>`; };

async function labPoll() {
  try { lab = await call("lab"); renderLab(); } catch (e) { console.error(e); }
  window.labReady = true;
}

function renderLab() {
  if (!lab) return;
  const on = lab.acik, sw = $("#labSwitch");
  sw.classList.toggle("on", on); sw.setAttribute("aria-checked", String(on));
  $("#labDot").classList.toggle("on", lab.calisiyor);
  $("#labText").textContent = !on ? "Öğrenme kapalı" : lab.yanit_yok ? "Yanıt bekleniyor" : lab.calisiyor ? "Öğreniyor" : "Başlıyor";
  $$("#power button").forEach((b) => b.classList.toggle("on", b.dataset.v === lab.guc));
  if (view in LAB_VIEWS) LAB_VIEWS[view](E());
}

// ---------- bugün ----------
const waitText = (b) => (b.dolar == null ? "Emin olmadığında dolarda bekler." : `Emin değilse dolarda bekler: şu an paranın %${nf(b.dolar, 0)} kadarı dolarda.`);
function renderToday(e) {
  const b = e.bugun || {}, w = e.is || {}, x = e.sinav || {}, k = e.karne || {};
  $("#nowText").textContent = !lab.acik ? "Öğrenme kapalı. Sağ üstteki anahtardan açabilirsin." : w.is || "Öğrenme süreci başlıyor…";
  $("#nowBar").style.width = `${width(w.yuzde)}%`;
  $("#nowBar").classList.toggle("endless", !!(lab.acik && w.is && w.yuzde == null));

  kpi("kState", b.durum ? b.durum.ad : "Henüz yok", b.durum ? b.durum.anlat : "");
  kpi("kDollar", share(b.dolar), "emin değilse dolarda bekler");
  kpi("kLevel", x.seviye == null ? "Henüz yok" : `${x.seviye} / 5`, x.en_iyi == null ? "" : `şimdiye kadarki en iyi: ${x.en_iyi} / 5`);
  kpi("kCrash", b.cokus == null ? "Henüz yok" : share(b.cokus), b.cokus == null ? "" : "BTC'nin 7 günde %10'dan çok düşmesi");

  $("#todayDate").textContent = b.gun ? `${date(b.gun)} kapanışına göre` : "";
  fill("shareTable", b.paylar, (r) => `<tr><td><b>${esc(String(r.coin || "").replace("_TRY", ""))}</b></td><td>${bar(r.pay)}<span class="small">${share(r.pay)}</span></td><td>${range(r.alt, r.ust)}</td></tr>`);
  if (!(b.paylar || []).length && b.dolar === 100) $("#shareTableEmpty").textContent = "Şu an hiç coin yok, tamamı dolarda bekliyor.";
  else $("#shareTableEmpty").textContent = "Henüz yok.";
  items("why", b.neden);
  $("#wait").textContent = waitText(b) + (b.fren == null ? "" : ` Hata freni sisteme yetkisinin %${nf(b.fren * 100, 0)} kadarını veriyor.`);
  const experts = b.uzmanlar || [];
  const top = Math.max(1, ...experts.map((u) => u.pay || 0));
  $("#experts").innerHTML = experts.map((u) => `<div class="ev" title="${esc(u.ad)}"><span>${esc(u.ad)}</span>${bar(u.pay, top)}<b>${share(u.pay)}</b></div>`).join("") || none();

  const need = k.gerek || 60, n = k.n || 0;
  $("#cardHint").textContent = `${nf(n, 0)} / ${nf(need, 0)} gün${n < need ? ", karar için henüz erken" : ""}`;
  $("#cardBar").style.width = `${width((n / need) * 100)}%`;
  $("#cardBox").innerHTML = box("tahmin tuttu", share(k.isabet)) + box("hedef", share(k.hedef ?? 80)) + box("basit tahmine göre fark", p1(k.beceri)) + box("sistemin getirisi", p1(k.getiri)) + box("aynı günlerde BTC", p1(k.btc));
  fill("cardTable", k.son, (r) => `<tr><td>${date(r.gun)}</td><td><b>${esc(String(r.coin || "").replace("_TRY", ""))}</b></td><td>${range(r.alt, r.ust)}</td><td>${signed(r.oldu)}</td><td>${verdict(r.tuttu, "✓ Tuttu", "✗ Tutmadı")}</td></tr>`);
}

// ---------- gelişim ----------
const DATA_STATE = { "yarıyor": "pos", "yaramıyor": "neg", "kararsız": "muted" };
function renderShadow(g) {
  const live = g && g.gun > 0;
  $("#raceHint").textContent = !g ? "" : `${nf(g.gun, 0)} yeni günün sonucu belli, söz hakkına ${nf(g.kalan, 0)} gün sonra bakılacak`;
  $("#raceTableEmpty").textContent = g === null ? "Gölge günlüğü okunamadı (golge.json). Dosyaya dokunulmadı; o düzelene kadar yalnızca ana karar geçerli." : "İlk karar yazılınca burada görünür.";
  fill("raceTable", g && g.satirlar, (r) => `<tr><td><b>${esc(r.ad)}</b><div class="muted small">${r.kod === "btc" ? "kıyas için" : r.soz ? "kararı veriyor" : "gölgede"}</div></td><td>${live ? signed(r.getiri) : "—"}</td><td>${live ? share(r.dusus) : "—"}</td><td>${signed(r.artan, 2)}</td><td>${signed(r.azalan, 2)}</td><td>${signed(r.fark)}</td><td>${r.guc == null ? "—" : nf(r.guc, 2)}</td></tr>`);
  $("#raceNote").textContent = `Herkes payını sonuç belli olmadan yazar, sonra değiştiremez. Gölgedeki yarışmacı ana kararı açık farkla geçerse (kanıt gücü en az ${nf(g?.sinir ?? 2.64, 2)}) karara ortak olur, sonra zarar verirse sözünü kaybeder. Kural bilerek sıkı: küçük bir üstünlüğün kanıtlanması yıllar sürebilir.`;
}
const count = (v) => (v == null ? "—" : nf(Array.isArray(v) ? v.length : v, 0));
function renderGrowth(e) {
  const g = e.nesil || {};
  kpi("gNo", g.no == null ? "Henüz yok" : nf(g.no, 0));
  kpi("gTried", count(g.denenen), g.sn_deneme ? `saniyede ${nf(1 / g.sn_deneme, g.sn_deneme < 0.1 ? 0 : 1)} aday` : "");
  kpi("gIn", count(g.eklenen));
  kpi("gOut", count(g.cikan));
  renderShadow(e.golge);
  const o = e.ogrenen || {};
  $("#learnHint").textContent = o.yeni_gun != null && (e.golge?.satirlar || []).some((r) => r.soz && (r.kod === "ogrenen" || r.kod === "uclu")) ? "Yeni günlerde söz hakkı kazandılar" : o.okul ? "Gölgede öğreniyorlar, kararlara karışmıyorlar" : "";
  $("#learnBox").innerHTML = box("okul", o.okul == null ? "—" : `${o.okul} / ${o.en_cok}`) + box("öğrenen bot", count(o.bot)) + box("yenilenen bot", count(o.evrim)) + box("bu sürümde yaşanan yeni gün", count(o.yeni_gun));
  fill("yearTable", o.yillar, (r) => `<tr><td><b>${r.yil}</b><div class="muted small">${r.sinav >= 100 ? "sınav" : r.sinav > 0 ? "kısmen sınav" : ""}${r.gun < 360 ? ` ${nf(r.gun, 0)} gün` : ""}</div></td><td><b>${signed(r.sistem)}</b></td><td>${signed(r.ogrenen)}</td><td>${signed(r.trend)}</td><td>${signed(r.uclu)}</td><td>${signed(r.btc)}</td><td>${signed(r.sepet)}</td><td>${share(r.dusus)}</td></tr>`);
  drawCurves();
  fill("teamTable", g.kadro, (r) => `<tr><td><b>${esc(r.ad)}</b></td><td>${esc(r.tur)}</td><td>${r.nesil == null ? "—" : nf(r.nesil, 0)}</td><td>${share(r.pay)}</td><td>${signed(r.katki)}</td></tr>`);
  fill("dataTable", e.veri_karnesi, (r) => `<tr><td><b>${esc(r.ad)}</b><div class="muted small">${esc(r.anlat)}</div></td><td>${count(r.uzman)}</td><td>${signed(r.katki)}</td><td>${signed(r.olmasa)}</td><td>${signed(r.sinav)}</td><td><span class="${DATA_STATE[r.durum] || "muted"}">${esc(r.durum || "henüz yok")}</span></td></tr>`);
  const points = (g.egri || []).filter((p) => p[1] != null);
  const ok = drawChart($("#genChart"), [{ ad: "Puan", c: "#f6b13a", d: points }], (v) => `nesil ${nf(v, 0)}`, (v) => nf(v, 1));
  $("#genChart").classList.toggle("hidden", !ok);
  $("#genEmpty").classList.toggle("hidden", ok);
  const days = [...(g.gunluk || [])].sort((a, b) => b.no - a.no);
  const names = (t, list) => (list && list.length ? `<li>${t}: ${list.map(esc).join(", ")}</li>` : "");
  $("#diary").innerHTML = days.slice(0, diaryAll ? 20 : 3).map((d) => `<div class="day"><b>Nesil ${nf(d.no, 0)}</b> <span class="muted small">${d.ts ? ts(d.ts) : ""}</span><ul><li>${count(d.denenen)} uzman denendi. Puan: ${nf(d.once, 1)} → ${nf(d.sonra, 1)}</li>${names("Ekibe giren", d.eklenen)}${names("Ekipten çıkan", d.cikan)}</ul></div>`).join("") || none("İlk nesil bitince burada görünür.");
  $("#diaryMore").classList.toggle("hidden", days.length <= 3);
  $("#diaryMore").textContent = diaryAll ? "Kısalt" : "Eski nesiller";
}

function drawCurves() {
  const c = E().egriler || {};
  const ser = Object.entries(SERIES).map(([k, [ad, color]]) => ({ ad, c: color, d: c[k] || [] })).filter((s) => s.d.length > 1);
  $("#curveLegend").innerHTML = ser.map((s) => `<span><i style="background:${s.c}"></i>${s.ad} <b>${p1(s.d[s.d.length - 1][1])}</b></span>`).join("");
  const ok = drawChart($("#curveChart"), ser, date, p1, $("#curveTip"), curveHover);
  $("#curveChart").classList.toggle("hidden", !ok);
  $("#curveEmpty").classList.toggle("hidden", ok);
}

/** Çizgi grafik. Çizecek veri yoksa false döner; gizli sayfada çizmez. */
function drawChart(cv, ser, fx, fy, tip, hover) {
  if (tip) tip.classList.add("hidden");
  ser = ser.filter((s) => s.d.length > 1);
  if (!ser.length) return false;
  cv.classList.remove("hidden");
  const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!w) return true;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, w, h);
  let t0 = Infinity, t1 = -Infinity, lo = Infinity, hi = -Infinity;
  for (const s of ser) for (const [t, v] of s.d) { t0 = Math.min(t0, t); t1 = Math.max(t1, t); lo = Math.min(lo, v); hi = Math.max(hi, v); }
  const m = Math.max((hi - lo) * 0.08, 0.1); lo -= m; hi += m; t1 = Math.max(t1, t0 + 1);
  const X = (t) => 56 + ((t - t0) / (t1 - t0)) * (w - 68), Y = (v) => 10 + (1 - (v - lo) / (hi - lo)) * (h - 36);
  g.font = "11px Segoe UI, sans-serif"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = lo + (i / 4) * (hi - lo);
    g.strokeStyle = "rgba(133,146,176,.13)"; g.beginPath(); g.moveTo(56, Y(v)); g.lineTo(w - 12, Y(v)); g.stroke();
    g.fillStyle = "#8592b0"; g.textAlign = "right"; g.fillText(fy(v), 50, Y(v) + 4);
  }
  g.textAlign = "left"; g.fillText(fx(t0), 56, h - 6); g.textAlign = "right"; g.fillText(fx(t1), w - 12, h - 6);
  for (const s of ser) {
    g.strokeStyle = s.c; g.lineWidth = 2; g.lineJoin = "round"; g.beginPath();
    s.d.forEach(([t, v], i) => (i ? g.lineTo(X(t), Y(v)) : g.moveTo(X(t), Y(v)))); g.stroke();
  }
  if (!tip || hover == null || hover < 56 || hover > w - 12) return true;
  const raw = t0 + ((hover - 56) / (w - 68)) * (t1 - t0);
  const th = ser[0].d.reduce((a, d) => (Math.abs(d[0] - raw) < Math.abs(a - raw) ? d[0] : a), ser[0].d[0][0]);  // en yakın ölçüme otur
  const hx = X(th);
  g.strokeStyle = "rgba(232,237,247,.35)"; g.lineWidth = 1; g.beginPath(); g.moveTo(hx, 10); g.lineTo(hx, h - 26); g.stroke();
  tip.innerHTML = `<div class="muted">${fx(th)}</div>` + ser.map((s) => {
    const d = s.d.findLast((p) => p[0] <= th);
    return d ? `<div><i style="background:${s.c}"></i>${s.ad} <b>${fy(d[1])}</b></div>` : "";
  }).join("");
  tip.classList.remove("hidden");
  tip.style.left = hx > w / 2 ? "auto" : `${hx + 14}px`; tip.style.right = hx > w / 2 ? `${w - hx + 14}px` : "auto";
  return true;
}

// ---------- hata defteri ----------
function renderMistakes(e) {
  $("#waitNote").textContent = waitText(e.bugun || {});
  fill("errorTable", e.hatalar, (r) => `<tr><td><b>${esc(r.ad)}</b><div class="muted small">${esc(r.anlat)}</div></td><td>${r.gun == null ? "—" : nf(r.gun, 0)}</td><td>${signed(r.ilk, 2)}</td><td>${signed(r.sonra, 2)}</td><td>${r.fren == null ? "—" : share(r.fren * 100)}</td><td class="wide">${esc(r.ders || "henüz yok")}</td></tr>`);
  renderBook(e.ogrenen || {});
  items("lessons", e.dersler);
}

// ---------- sınav ----------
function renderExam(e) {
  const x = e.sinav || {}, steps = x.basamaklar || [], k = e.kasa;
  $("#examHint").textContent = [x.seviye == null ? "" : `seviye ${x.seviye} / 5`, x.sayi ? `${nf(x.sayi, 0)} kez sınandı` : "", x.ts ? `son sınav ${ts(x.ts)}` : ""].filter(Boolean).join(" · ");
  $("#levels").innerHTML = [1, 2, 3, 4, 5].map((no) => {
    const s = steps.find((q) => q.no === no) || {};
    return `<li class="${s.gecti ? "ok" : s.gecti === false ? "fail" : ""}"><i>${s.gecti ? "✓" : no}</i><div><b>${esc(s.ad || `${no}. basamak`)}</b><span>${verdict(s.gecti)}</span></div></li>`;
  }).join("");
  $("#vault").innerHTML = `<b>Saklı son sınav:</b> ${!k ? "henüz yok" : `${k.acildi ? verdict(k.gecti, "✓ açıldı, geçti", "✗ açıldı, kaldı") : "kapalı, henüz açılmadı"}. ${esc(k.metin)}`}`;
  $("#steps").innerHTML = steps.map((s) => `<div class="card"><div class="card-head"><h3>${s.no}. ${esc(s.ad)}</h3>${verdict(s.gecti)}</div><div class="tests">${(s.testler || []).map((t) => `<div class="${t.gecti ? "ok" : t.gecti === false ? "fail" : ""}"><b>${t.gecti ? "✓" : t.gecti === false ? "✗" : "○"} ${esc(t.ad)}</b>${esc(t.anlat)}<span class="small">Sonuç: <b>${esc(t.deger ?? "—")}</b> · Gereken: ${esc(t.esik ?? "—")}</span></div>`).join("") || none()}</div></div>`).join("") || `<div class="card">${none("İlk sınav yapılınca testler burada görünür.")}</div>`;
  renderCrashes(e.cokusler || {});
  fill("areaTable", e.alanlar, (r) => `<tr><td><b>${esc(r.ad)}</b><div class="muted small">${esc(r.anlat)}</div></td><td>${signed(r.sistem)}</td><td>${signed(r.btc)}</td><td>${signed(r.sepet)}</td><td>${verdict(r.gecti)}</td></tr>`);
}

const BOOK_STATE = { "uygulanıyor": "pos", "bırakıldı": "muted" };
function renderBook(o) {
  const all = o.defter || [], on = all.filter((r) => r.durum === "uygulanıyor").length;
  $("#bookHint").textContent = all.length ? `${all.length} ders, ${on} tanesi uygulanıyor` : "";
  fill("bookTable", bookAll ? all : all.slice(0, 8), (r) => `<tr><td class="wide">${esc(r.ders)}${r.bugun ? ' <b class="pos small">bugün geçerli</b>' : ""}</td><td>${date(r.ogrenildi * 864e5)}</td><td>${nf(r.gun, 0)}</td><td>${`<span class="${cls(r.fayda)}">${r.fayda > 0 ? "+" : ""}${nf(r.fayda, 1)}</span>`}</td><td>${share(r.guc)}</td><td><span class="${BOOK_STATE[r.durum] || ""}">${esc(r.durum)}</span></td></tr>`);
  $("#bookMore").classList.toggle("hidden", all.length <= 8);
  $("#bookMore").textContent = bookAll ? "Kısalt" : "Hepsini göster";
}

const back = (v, hid) => (v == null ? (hid ? "devamı saklı" : "henüz dönmedi") : v === 0 ? "hiç eksiye düşmedi" : `${nf(v, 0)} günde`);
function renderCrashes(c) {
  fill("crashTable", c.liste && [...c.liste].reverse(), (r) => `<tr><td><b>${date(r.bas * 864e5)} / ${date(r.dip * 864e5)}</b><div class="muted small">${r.sinav ? "sınav" : "eğitim"}, ${nf(r.gun, 0)} gün</div></td><td>${signed(r.btc)}</td><td>${signed(r.sepet)}</td><td><b>${signed(r.sistem)}</b><div class="muted small">öğrenen botlar: ${p1(r.ogrenen)}</div></td><td>${share(r.dusus)}</td><td>${share(r.dolar)}</td><td>${back(r.donus, r.sakli)}<div class="muted small">BTC: ${back(r.donus_btc, r.sakli)}</div></td></tr>`);
  $("#crashNight").textContent = c.gece == null ? "" : `Bu gece bütün coinler %30 düşse bugünkü dağılımla kayıp yaklaşık %${nf(c.gece, 1)} olurdu. Ayrıntısı "Çöküş raporu"nda.`;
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
const day = (s) => (s ? date(Date.parse(s)) : "—");
function renderData(e) {
  const v = e.veri || {}, w = v.kuresel || {}, h = e.haber || {};
  const sum = (a, b) => (a == null && b == null ? null : (a || 0) + (b || 0));
  $("#dataBox").innerHTML = box("TRY coini", nf(v.coin, 0)) + box("küresel coin", nf(w.coin, 0)) + box("saatlik mum", nf(sum(v.mum, w.mum), 0)) + box("tamlık", v.tamlik == null ? "—" : `%${nf(v.tamlik, 2)}`) + box("listeden kalkan coin", nf(v.listeden_kalkan, 0)) + box("eksik saat", nf(v.eksik_saat, 0)) + box("ani sıçrama", nf(v.ani_sicrama, 0)) + box("başlangıç", day(w.ilk || v.ilk)) + box("son gün", day(v.son)) + box("diskteki yer", v.boyut == null ? "—" : `${nf(v.boyut / 1048576, 0)} MB`);
  $("#newsBox").innerHTML = box("gün haber tonu", nf(h.gecmis_gun, 0)) + box("gün korku endeksi", nf(h.korku_gun, 0)) + box("gün fonlama oranı", nf(h.fonlama_gun, 0)) + box("haber başlığı", nf(h.gecmis_baslik, 0)) + box("başlığı inen hafta", `${nf(h.gecmis_hafta, 0)} / ${nf(h.gecmis_hedef, 0)}`) + (h.ilk ? box("haber başlangıcı", day(h.ilk)) + box("haber son gün", day(h.son)) : "");
  fill("sourceTable", e.kaynaklar, (k) => `<tr><td><b>${esc(k.baslik)}</b></td><td>${nf(k.gun, 0)}</td><td>${day(k.ilk)}</td><td>${k.son ? day(k.son) : k.hata ? `<span class="muted">${esc(k.hata)}, yeniden denenecek</span>` : "sırada"}</td></tr>`);
  const wait = Math.max(1, Math.ceil(((h.tekrar || 0) - Date.now() / 1000) / 60));
  $("#newsErr").textContent = h.hata ? `Haber tonu kaynağı (GDELT) şu an ${h.hata === "yoğun" ? "yoğun" : "yanıt vermiyor"}. Yaklaşık ${wait} dakika sonra kendiliğinden yeniden denenecek, öğrenme bu sırada sürüyor.` : h.gecmis_gun || !e.haber ? "" : "Haber tonu geçmişi birazdan inecek.";
  $("#reportList").innerHTML = (e.raporlar || []).map((r) => `<button class="chip ${r === openReport ? "on" : ""}" data-r="${esc(r)}">${esc(r.replace("COKUS_RAPORU", "Çöküş raporu").replace("haftalik/", "Haftalık ").replace("gunluk/", "Günlük ").replace(".md", ""))}</button>`).join("") || `<span class="muted">Henüz rapor yok.</span>`;
  const ns = h.liste || [], up = ns.filter((n) => n.score > 0.1).length, down = ns.filter((n) => n.score < -0.1).length;
  $("#newsMood").textContent = ns.length ? `Son ${ns.length} haber: ${up} olumlu, ${down} olumsuz, ${ns.length - up - down} nötr` : "";
  $("#labNews").innerHTML = ns.slice(0, 15).map((n) => `<div class="li"><div class="li-main"><div class="li-title">${safeUrl(n.url) ? `<a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)}</div><div class="li-sub">${esc(n.source)}, ${ago(n.published)}</div></div><span class="senti ${n.score > 0.1 ? "p" : n.score < -0.1 ? "n" : "z"}">${n.score > 0.1 ? "olumlu" : n.score < -0.1 ? "olumsuz" : "nötr"}</span></div>`).join("") || `<div class="empty">Haberler toplanıyor.</div>`;
  if (settings) { $("#labFolder").textContent = settings.folder; $("#labAuto").checked = !!settings.settings.autostart; }
}

function initLab() {
  Object.assign(TITLES, LAB_TITLES);  // başlıklar app.js'teki eski adların yerine geçer
  $("#viewTitle").textContent = TITLES[view];
  const act = (fn) => async (ev) => { try { await fn(ev); } catch (e) { toast(e.message, true); } };
  $("#labSwitch").addEventListener("click", act(async () => {
    const b = $("#labSwitch"), on = !(lab && lab.acik);
    b.disabled = true;
    try { await call("lab_on", on); toast(on ? "Öğrenme açıldı." : "Öğrenme durdu, kaldığı yerden devam eder."); await labPoll(); } finally { b.disabled = false; }
  }));
  $("#power").addEventListener("click", act(async (e) => { const v = e.target.dataset.v; if (v) { await call("lab_power", v); await labPoll(); } }));
  $("#diaryMore").addEventListener("click", () => { diaryAll = !diaryAll; renderLab(); });
  $("#bookMore").addEventListener("click", () => { bookAll = !bookAll; renderLab(); });
  $("#curveChart").addEventListener("mousemove", (e) => { curveHover = e.offsetX; drawCurves(); });
  $("#curveChart").addEventListener("mouseleave", () => { curveHover = null; drawCurves(); });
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
