"use strict";
// 1.4 öğrenme ekranı. Yardımcılar ($, esc, nf, pct, cls, call, toast, show) app.js'te.
const LAB_VIEWS = { train: renderTrain, compare: renderCompare, learn: renderLearn, exam: renderExam, data: renderData };
const SERIES = ["#3987e5", "#d95926", "#199e70", "#c98500"];
let lab = null, selBot = null, cmpSel = [], cmpColor = {}, cmpHover = null;

const E = () => (lab && lab.ekran && lab.ekran.surum === 3 ? lab.ekran : null);  // eski sürümün ekranı gösterilmez
const lbl = (k) => { const e = E().etiketler; return e.ad[k] || k; };
const rule = ([n, op, x]) => `${E().etiketler.bilgi[n] || n} ${nf(x, 2).replace(/,?0+$/, "") || "0"} ${op === ">" ? "üstünde" : "altında"}`;
const val = (k, v) => {
  if (k === "al" || k === "sat") return v.map(rule).join("; ");
  if (k === "uyeler") return v.map(botTitle).join("; ");
  const m = E().etiketler.deger[k] || {};
  let s = String(v);
  if (typeof v === "boolean") s = v ? "True" : "False";
  for (const c of [s, Number.isInteger(v) ? `${v}.0` : s]) if (m[c] !== undefined) return m[c];
  return typeof v === "number" ? String(v).replace(".", ",") : s;
};
const p1 = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${nf(v, 1)}%`);
const signed = (v) => `<span class="${cls(v)}">${p1(v)}</span>`;
const date = (ms) => new Date(ms).toLocaleDateString("tr-TR");
const PARAM_ORDER = ["strategy_name", "interval", "coin_secim", "coin_k", "exposure", "max_pos", "cash_usdt", "market_filter", "stop_atr", "take_profit_atr", "trailing_atr", "vol_target", "max_dd_pct", "cooldown_candles"];
const paramsOf = (p) => [...PARAM_ORDER.filter((k) => k in p), ...Object.keys(p).filter((k) => !PARAM_ORDER.includes(k) && k !== "random_seed")];
const botTitle = (p) => p.uyeler ? `Takım: ${p.uyeler.map((q) => val("strategy_name", q.strategy_name)).join(" + ")}` : `${val("strategy_name", p.strategy_name)}, ${val("interval", p.interval)}, ${val("coin_secim", p.coin_secim)}`;
const nTests = () => Object.keys(E().testler).length;
const champStatus = (r) => (r.kasa ? (r.kasa.gecti ? ["win", "★ Güvenilir"] : ["", "Son sınavda kaldı"]) : r.tam ? ["lead", "▲ Hepsini geçti"] : ["try", "Aday"]);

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

// ---------- eğitim ----------
function renderTrain(e) {
  const s = e.sezon, v = e.veri, w = e.is.is || "", ch = e.sampiyonlar, x = e.sinav;
  const step = /^Sınav/.test(w) ? 2 : /^Tur/.test(w) ? 1 : /eri/.test(w) ? 0 : 1;
  const items = [["Veri", v.coin ? `${nf((v.mum + v.kuresel.mum) / 1e6, 1)} milyon mum hazır` : "iniyor", v.coin > 0],
    ["Eğitim", `tur ${s.no}: ${nf(s.sezonda, 0)} / ${nf(s.hedef, 0)}`, s.sezonda >= s.hedef],
    ["Sınav", x ? `son sınavda ${x.gecen} ayar geçti` : "tur bitince", false],
    ["Son sınav", e.kasa.acilis ? `${e.kasa.acilis} kez açıldı, ${e.kasa.gecen} geçti` : "kapalı, hiç açılmadı", e.kasa.gecen > 0]];
  $("#steps").innerHTML = items.map(([a, b, ok], i) => `<li class="${i === step && lab.acik ? "now-step" : ok ? "ok" : ""}"><i class="n">${ok && i !== step ? "✓" : i + 1}</i><div><b>${a}</b><span>${esc(b)}</span></div></li>`).join("");
  $("#nowText").textContent = lab.acik ? w : `Öğrenme kapalı. Sağ üstteki anahtardan açınca ${nf(s.sezonda, 0)}. ayardan sürer.`;
  $("#nowEta").textContent = lab.acik && step === 1 && s.kalan_sn ? `sınava yaklaşık ${s.kalan_sn > 5400 ? nf(s.kalan_sn / 3600, 1) + " saat" : Math.max(1, Math.round(s.kalan_sn / 60)) + " dk"}` : "";
  $("#nowBar").style.width = `${e.is.yuzde ?? (s.sezonda / s.hedef) * 100}%`;

  $("#kTrials").textContent = nf(s.deneme, 0);
  $("#kTrialsSub").textContent = s.sn_deneme ? `dakikada ${nf(60 / s.sn_deneme, 0)} ayar, ${s.paralel} çekirdek` : "";
  $("#kExams").textContent = nf(e.sinanan, 0);
  $("#kExamsSub").textContent = e.sinav_sayisi ? `${e.sinav_sayisi} sınavda, her ayar bir kez` : "ilk sınav bu turdan sonra";
  const lead = ch[0], good = ch.filter((r) => r.kasa && r.kasa.gecti);
  $("#kLead").textContent = lead ? lead.ad : "—";
  $("#kLeadSub").textContent = lead ? `${lead.not} / ${nTests()} testi geçti` : "";
  $("#kWinner").textContent = good.length ? good[0].ad : "Henüz yok";
  $("#kWinnerSub").textContent = good.length ? "bütün testleri ve son sınavı geçti" : `${nTests()} test ve son sınav gerekir`;
  renderMethods(e);
  $("#champHint").textContent = ch.length ? "Bütün sınavların en başarılıları. Ayrıntı için tıkla." : "";
  $("#champTable tbody").innerHTML = ch.map((r, i) => {
    const [c, n] = champStatus(r);
    return `<tr data-id="${esc(r.id)}" class="${r.id === selBot ? "sel" : ""}"><td class="muted">${i + 1}</td><td><b>${esc(r.ad)}</b></td><td><span class="st ${c}">${n}</span></td><td>${r.not} / ${nTests()}</td><td><span class="${cls(r.fark)}">${r.fark > 0 ? "+" : ""}${nf(r.fark, 1)} puan</span></td><td>${signed(r.zaman.getiri_usd)}</td><td>%${nf(r.zaman.dusus, 1)}</td><td>${r.zaman.islem}</td><td><canvas data-i="${i}"></canvas></td></tr>`;
  }).join("");
  $$("#champTable canvas").forEach((c) => drawLine(c, ch[c.dataset.i].egri || [], { width: 1.5 }));
  $("#champTable").classList.toggle("hidden", !ch.length);
  $("#champEmpty").classList.toggle("hidden", !!ch.length);
  renderBot(ch.find((r) => r.id === selBot), e);
  const rounds = [...e.turlar].reverse();
  $("#roundTable tbody").innerHTML = rounds.map((t) => `<tr><td>${t.no}</td><td>${nf(t.turda, 0)}</td><td>${nf(t.en_iyi ?? 0, 1)}</td><td><span class="${cls(t.fark)}">${t.fark > 0 ? "+" : ""}${nf(t.fark ?? 0, 1)} puan</span></td><td>${t.en_not} / ${nTests()}</td><td>${t.gecen}</td></tr>`).join("");
  $("#roundTable").classList.toggle("hidden", !rounds.length);
  $("#roundEmpty").classList.toggle("hidden", !!rounds.length);
}

let diaryAll = false;
function renderMethods(e) {
  const top = Math.max(...e.yontemler.map((m) => m.pay));
  $("#methodTable tbody").innerHTML = e.yontemler.map((m) => `<tr><td title="${esc(m.aciklama)}"><b>${esc(m.etiket)}</b><div class="muted small">${esc(m.aciklama)}</div></td><td><div class="share"><i style="width:${(m.pay / top) * 100}%"></i></div><span class="small">%${nf(m.pay, 0)}</span></td><td>${nf(m.deneme, 0)}</td><td>${m.en_iyi == null ? "—" : nf(m.en_iyi, 1)}</td><td>${m.en_not == null ? "—" : `${m.en_not} / ${nTests()}`}</td></tr>`).join("");
  const rows = e.gunce.slice(0, diaryAll ? 20 : 3);
  $("#diary").innerHTML = rows.map((g) => `<div class="day"><b>Tur ${g.no}</b> <span class="muted small">${ts(g.ts * 1000)}</span><ul>${g.metin.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`).join("") || `<div class="empty">İlk tur bitince ne denendiği ve ne öğrenildiği burada yazar.</div>`;
  $("#diaryMore").classList.toggle("hidden", e.gunce.length <= 3);
  $("#diaryMore").textContent = diaryAll ? "Kısalt" : "Eski turlar";
}

function renderBot(r, e) {
  const box = $("#botCard");
  box.classList.toggle("hidden", !r);
  if (!r) return;
  const li = (ok, t) => `<li><span class="${ok ? "yes" : "no"}">${ok ? "✓" : "✗"}</span> ${t}</li>`;
  const k = r.kasa;
  box.innerHTML = `<div class="card-head"><h3>${esc(r.ad)} <span class="muted small">${esc(botTitle(r.p))}</span></h3><button class="btn btn-ghost btn-sm" id="botClose">Kapat</button></div>
    <div class="bot-cols"><div><h4>Ayarları</h4><div class="kv">${paramsOf(r.p).map((q) => `<span>${esc(lbl(q))}</span><span>${esc(val(q, r.p[q]))}</span>`).join("")}</div></div>
    <div><h4>Testleri (tur ${r.tur})</h4><ul class="cond">${Object.entries(e.testler).map(([t, n]) => li(r.gecti[t], esc(n))).join("")}<li><span class="${k && k.gecti ? "yes" : "no"}">${k ? (k.gecti ? "✓" : "✗") : "○"}</span> Son sınav${k ? ` (puan ${nf(k.skor, 1)}, sınır ${nf(k.sinir, 1)})` : ", önce hepsini geçmeli"}</li></ul></div>
    <div><h4>Sınav ayrıntısı</h4><div class="kv"><span>Dönem başına getiri ($)</span><span>${signed(r.zaman.getiri_usd)}</span><span>Kriz haftalarında</span><span>${signed(r.kriz.getiri_usd)}</span><span>Yeni coinlerde yıllık</span><span>${signed(r.coin.yillik_usd)}</span><span>Kârlı işlem</span><span>%${nf(r.zaman.kazanma, 0)}</span><span>Şans olma olasılığı</span><span>%${nf(r.sans_p * 100, 0)}</span><span>Dayandığı masraf</span><span>${r.basabas ? `${nf(r.basabas, 1)} kat` : "—"}</span></div></div></div>`;
  $("#botClose").addEventListener("click", () => { selBot = null; renderLab(); });
}

// ---------- karşılaştır ----------
const cmpRows = (e) => [...e.sampiyonlar.filter((r) => r.egri), ...Object.entries(e.kiyaslar).map(([k, v]) => ({ id: k, ad: k, egri: v }))];
const last = (r) => r.egri[r.egri.length - 1][1];
function fall(r) { let peak = 0, out = 0; for (const [, v] of r.egri) { const x = 1 + v / 100; peak = Math.max(peak, x); out = Math.max(out, 1 - x / peak); } return out * 100; }
function renderCompare(e) {
  const t = cmpRows(e);
  cmpSel = cmpSel.filter((id) => t.some((r) => r.id === id));
  if (!cmpSel.length && t.length) for (const r of [t[0], ...t.filter((q) => ["BTC al-bekle", "10 coinlik sepet"].includes(q.id))]) if (!cmpSel.includes(r.id)) pick(r.id);
  $("#cmpChips").innerHTML = t.map((r) => `<button class="chip ${cmpSel.includes(r.id) ? "on" : ""}" data-id="${esc(r.id)}">${esc(r.ad)}</button>`).join("");
  const rows = cmpSel.map((id) => t.find((r) => r.id === id));
  $("#cmpLegend").innerHTML = rows.map((r) => `<span><i style="background:${cmpColor[r.id]}"></i>${esc(r.ad)} <b>${p1(last(r))}</b></span>`).join("");
  const ok = drawMulti($("#cmpChart"), rows);
  $("#cmpChartEmpty").classList.toggle("hidden", ok);
  const line = (n, f) => `<tr><td>${n}</td>${rows.map((r) => `<td>${f(r)}</td>`).join("")}</tr>`;
  let html = `<thead><tr><th></th>${rows.map((r) => `<th>${esc(r.ad)}</th>`).join("")}</tr></thead><tbody>`;
  html += line("Mayıs 2025'ten beri ($)", (r) => signed(last(r))) + line("Bu dönemde en büyük düşüş", (r) => `%${nf(fall(r), 1)}`) + line("Geçtiği test", (r) => (r.p ? `${r.not} / ${nTests()}` : "—")) + line("Yeni coinlerde yıllık ($)", (r) => (r.p ? signed(r.coin.yillik_usd) : "—")) + line("Kriz haftalarında ($)", (r) => (r.p ? signed(r.kriz.getiri_usd) : "—"));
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
  if (cmpSel.length >= 4) { toast("En çok 4 seçim yapabilirsin."); return; }
  cmpColor[id] = SERIES.find((c) => !cmpSel.some((x) => cmpColor[x] === c));  // renk bota bağlı kalır, sıraya değil
  cmpSel.push(id);
}
function drawMulti(cv, rows) {
  const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!w) return true;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, w, h);
  const ser = rows.map((r) => ({ c: cmpColor[r.id], n: r.ad, d: r.egri })).filter((s) => s.d.length > 1);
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
  const hi = Math.max(40, ...d.ayarlar.flatMap((a) => a.degerler.map((v) => v.pay)));
  $("#effects").innerHTML = d.ayarlar.slice(0, 14).map((a) => `<div class="effect"><h4>${esc(a.etiket)}<span>${a.az ? "az deneme" : `fark ${nf(a.etki, 0)} puan`}</span></h4>${(a.degerler.length > 8 ? [...a.degerler.slice(0, 4), ...a.degerler.slice(-4)] : a.degerler).map((v) => `<div class="ev" title="${v.n} deneme"><span>${esc(v.etiket)}</span><div class="dot-track"><u style="left:${(20 / hi) * 100}%"></u><i style="left:${(v.pay / hi) * 100}%"></i></div><b>%${nf(v.pay, 0)}</b></div>`).join("")}</div>`).join("") || `<div class="empty">Yeterli deneme birikince görünür.</div>`;
  $("#gMarket").innerHTML = groupTable([...(g.piyasa || []), ...(g.yil || [])], "Dönem");
  const c = g.coin || [];
  $("#gCoin").innerHTML = groupTable(c.length > 12 ? [...c.slice(0, 6), ...c.slice(-6)] : c, c.length > 12 ? "En iyi 6 ve en zayıf 6" : "Coin");
  $("#gExit").innerHTML = groupTable(g.cikis, "Çıkış nedeni");
  const t = (x) => `<span class="${Math.abs(x) >= 2 ? "yes" : "muted"}">${nf(x, 1)}</span>`;
  $("#gNews").innerHTML = d.haber.length ? `<table class="table"><thead><tr><th>Olay</th><th>Kaç kez</th><th>Ortalama</th><th title="2'nin altı kanıt sayılmaz">Kanıt gücü</th></tr></thead><tbody>${d.haber.map((r) => `<tr><td><b>${esc(r.durum)}</b></td><td>${r.gun}</td><td>${signed(r.ort_7gun)}</td><td>${r.t ? t(r.t) : "—"}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">Haber geçmişi inince dolar.</div>`;
  const w = d.kelimeler || {};
  $("#gWords").innerHTML = w.liste && w.liste.length ? `<p class="muted small">${nf(w.baslik, 0)} başlıkta ${nf(w.kelime, 0)} kelime incelendi. Bu kadar kelimeden bazıları şansla öne çıkar, bu yüzden kanıt gücü en az ${nf(w.sinir, 1)} olmalı: ${w.kesin ? `<b>${w.kesin} kelime geçti.</b>` : "<b>henüz geçen yok.</b>"}</p><table class="table"><thead><tr><th>Kelime</th><th>Kaç kez</th><th>Ortalama</th><th>Kanıt gücü</th></tr></thead><tbody>${w.liste.map((r) => `<tr><td><b>${esc(r.durum)}</b></td><td>${r.gun}</td><td>${signed(r.ort_7gun)}</td><td><span class="${Math.abs(r.t) >= w.sinir ? "yes" : "muted"}">${nf(r.t, 1)}</span></td></tr>`).join("")}</tbody></table>` : `<div class="empty">Geçmiş başlıklar indikçe dolar.</div>`;
}

// ---------- sınav ----------
const TEST_INFO = { zaman: "Yeri ve uzunluğu her sınavda kurayla değişen dört dönemde BTC'yi ve sepeti geçmeli, yükselişten de en az çeyrek pay almalı.", coin: "Hiç görmediği coinlerde de sepetten iyi olmalı.", masraf: "Komisyon ve fiyat kayması iki katına çıksa da kârda kalmalı.", kriz: "Mart 2020 gibi çöküşlerde sepetin yarısından az kaybetmeli.", zar: "Zar atan 30 botun %95'inden iyi olmalı.", komsu: "Ayarı biraz değişince bozulmamalı.", sans: "BTC'nin kendi kazancı çıkarılınca, sınava giren bütün ayarlar hesaba katılınca başarısı şansla açıklanamamalı." };
function renderExam(e) {
  $("#testList").innerHTML = Object.entries(e.testler).map(([k, n]) => `<div><b>${esc(n)}</b>${TEST_INFO[k] || ""}</div>`).join("") + `<div class="vault"><b>🔒 Son sınav</b>2018-2019 dönemi hiç kullanılmadı. Yalnızca hepsini geçen ayar, bir kez girer; her açılışta sınır yükselir.</div>`;
  const x = e.sinav;
  $("#examTitle").textContent = x ? `Sınav ${x.no} sonuçları` : "Sınav sonuçları";
  $("#examHint").textContent = x ? `${x.adaylar.length} aday, toplam ${nf(x.deneme, 0)} deneme arasından` : "";
  $("#examNote").innerHTML = !x ? "İlk sınav bu tur bitince kendiliğinden yapılır." : `Kurayla çıkan dönemler: ${x.pencereler.map(([m, a, b]) => `${date(a)} - ${date(b)}${m === "kuresel" ? " (küresel)" : ""}`).join(", ")}. ` + (x.gecen ? `<b>${x.gecen} ayar bütün testleri geçti, son sınavı geçen ${x.kasadan}.</b>` : "<b>Hiçbir ayar bütün testleri geçemedi.</b> Eğitim yeni turla sürüyor.") + (x.pbo != null ? ` Eğitimde en iyi görünenin aslında ortalamanın altında kalma olasılığı %${nf(x.pbo * 100, 0)}.` : "");
  const tests = Object.keys(e.testler);
  $("#examTable thead").innerHTML = x ? `<tr><th>Ayar</th>${tests.map((k) => `<th>${esc(e.testler[k])}</th>`).join("")}<th title="Dört dönemin ortalaması">Dönem getirisi ($)</th><th>Düşüş</th><th>İşlem</th></tr>` : "";
  $("#examTable tbody").innerHTML = x ? x.adaylar.slice(0, 20).map((r) => `<tr><td title="${esc(botTitle(r.p))}"><b>${esc(r.ad)}</b></td>${tests.map((k) => `<td><span class="${r.gecti[k] ? "yes" : "no"}">${r.gecti[k] ? "✓" : "✗"}</span></td>`).join("")}<td>${signed(r.zaman.getiri_usd)}</td><td>%${nf(r.zaman.dusus, 1)}</td><td>${r.zaman.islem}</td></tr>`).join("") + Object.entries(x.kiyas).map(([k, v]) => `<tr class="muted"><td>${esc(k)}</td><td colspan="${tests.length}">kıyas</td><td>${signed(v.getiri_usd)}</td><td>%${nf(v.dusus, 1)}</td><td>—</td></tr>`).join("") : "";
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
  $("#dataBox").innerHTML = box("TRY coini", nf(v.coin, 0)) + box("küresel coin", nf(v.kuresel.coin, 0)) + box("saatlik mum", nf(v.mum + v.kuresel.mum, 0)) + box("tamlık", `%${nf(v.tamlik, 2)}`) + box("listeden kalkan coin", nf(v.listeden_kalkan, 0)) + box("eksik saat", nf(v.eksik_saat, 0)) + box("ani sıçrama", nf(v.ani_sicrama, 0)) + box("başlangıç", v.kuresel.ilk || v.ilk ? date(Date.parse(v.kuresel.ilk || v.ilk)) : "—") + box("son gün", v.son ? date(Date.parse(v.son)) : "—") + box("diskteki yer", `${nf(v.boyut / 1048576, 0)} MB`);
  $("#newsBox").innerHTML = box("gün haber tonu", nf(h.gecmis_gun, 0)) + box("gün korku endeksi", nf(h.korku_gun, 0)) + box("gün fonlama oranı", nf(h.fonlama_gun, 0)) + box("haber başlığı", nf(h.gecmis_baslik, 0)) + box("başlığı inen hafta", `${nf(h.gecmis_hafta, 0)} / ${nf(h.gecmis_hedef, 0)}`) + (h.ilk ? box("haber başlangıcı", date(Date.parse(h.ilk))) + box("haber son gün", date(Date.parse(h.son))) : "");
  $("#sourceTable tbody").innerHTML = e.kaynaklar.map((k) => `<tr><td><b>${esc(k.baslik)}</b></td><td>${nf(k.gun, 0)}</td><td>${k.ilk ? date(Date.parse(k.ilk)) : "—"}</td><td>${k.son ? date(Date.parse(k.son)) : k.hata ? `<span class="muted">${esc(k.hata)}, yeniden denenecek</span>` : "sırada"}</td></tr>`).join("");
  const wait = Math.max(1, Math.ceil(((h.tekrar || 0) - Date.now() / 1000) / 60));
  $("#newsErr").textContent = h.hata ? `Haber tonu kaynağı (GDELT) şu an ${h.hata === "yoğun" ? "yoğun" : "yanıt vermiyor"}. Yaklaşık ${wait} dakika sonra kendiliğinden yeniden denenecek, öğrenme bu sırada sürüyor.` : h.gecmis_gun ? "" : "Haber tonu geçmişi birazdan inecek.";
  $("#reportList").innerHTML = e.raporlar.map((r) => `<button class="chip ${r === openReport ? "on" : ""}" data-r="${esc(r)}">${esc(r.replace("haftalik/", "Haftalık ").replace("gunluk/", "Günlük ").replace(".md", ""))}</button>`).join("") || `<span class="muted">İlk rapor 200 denemeden sonra yazılır.</span>`;
  const ns = h.liste || [], up = ns.filter((n) => n.score > 0.1).length, down = ns.filter((n) => n.score < -0.1).length;
  $("#newsMood").textContent = ns.length ? `Son ${ns.length} haber: ${up} olumlu, ${down} olumsuz, ${ns.length - up - down} nötr` : "";
  $("#labNews").innerHTML = (h.liste || []).slice(0, 15).map((n) => `<div class="li"><div class="li-main"><div class="li-title">${safeUrl(n.url) ? `<a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)}</div><div class="li-sub">${esc(n.source)}, ${ago(n.published)}</div></div><span class="senti ${n.score > 0.1 ? "p" : n.score < -0.1 ? "n" : "z"}">${n.score > 0.1 ? "olumlu" : n.score < -0.1 ? "olumsuz" : "nötr"}</span></div>`).join("") || `<div class="empty">Haberler toplanıyor.</div>`;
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
  $("#champTable").addEventListener("click", (e) => { const r = e.target.closest("tr[data-id]"); if (r) { selBot = selBot === r.dataset.id ? null : r.dataset.id; renderLab(); if (selBot) $("#botCard").scrollIntoView({ block: "nearest" }); } });
  $("#diaryMore").addEventListener("click", () => { diaryAll = !diaryAll; renderLab(); });
  $("#cmpChips").addEventListener("click", (e) => { if (e.target.dataset.id) { pick(e.target.dataset.id); renderLab(); } });
  $("#cmpChart").addEventListener("mousemove", (e) => { cmpHover = e.offsetX; if (E()) drawMulti($("#cmpChart"), cmpSel.map((id) => cmpRows(E()).find((r) => r.id === id)).filter(Boolean)); });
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
