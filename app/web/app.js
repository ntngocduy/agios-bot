"use strict";
const $ = (id) => document.getElementById(id), q = (s) => document.querySelector(s), qa = (s) => [...document.querySelectorAll(s)];
const TOKEN = new URLSearchParams(location.search).get("t") || sessionStorage.getItem("t") || "";
sessionStorage.setItem("t", TOKEN); if (location.search) history.replaceState(null, "", "/");
async function api(p, b) {
  try {
    const r = await fetch(p, b === undefined ? { headers: { "X-Token": TOKEN } } : { method: "POST", headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(b) });
    return await r.json();
  } catch (e) { return { error: "App đã tắt. Mở lại từ biểu tượng Agios Bot.", off: 1 }; }
}
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) { if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (["value", "checked", "disabled"].includes(k)) e[k] = v; else e.setAttribute(k, v); }
  for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : String(kid));
  return e;
}
let tt; function toast(m, err) { const t = $("toast"); t.textContent = m; t.className = "toast" + (err ? " err" : ""); clearTimeout(tt); tt = setTimeout(() => t.classList.add("hidden"), err ? 7000 : 3500); }
const num = (n) => (n == null ? "—" : Number(n).toLocaleString("vi-VN"));
const short = (n) => (n == null ? "—" : n >= 1e9 ? (n / 1e9).toLocaleString("vi-VN", { maximumFractionDigits: 3 }) + "B" : n >= 1e6 ? (n / 1e6).toLocaleString("vi-VN", { maximumFractionDigits: 1 }) + "M" : num(n));
const chip = (s) => h("span", { class: "chip " + (/^xong/.test(s) ? "ok" : /lỗi|cần/.test(s) ? "bad" : /thiếu|đã dừng/.test(s) ? "warn" : /^(chờ|chưa)/.test(s) ? "" : "run") }, s);
async function dl(p, n) { const r = await fetch(p, { headers: { "X-Token": TOKEN } }); h("a", { href: URL.createObjectURL(await r.blob()), download: n }).click(); }

let S = null, last = "", mode = "full"; const TICK = new Set();
const st = (a) => { const v = S.live[a.name]; if (v && (S.running || v.status !== "chưa chạy")) return v; if (a.gone) return { status: "cần đăng nhập lại", note: "" }; return S.today[a.name] || { status: "chưa chạy", note: "" }; };
// Chọn nhóm / bot / acc đã tick là chạy hết phần đó; cột Bật chỉ dùng cho "Tất cả acc đang bật".
function inGroup() { const g = $("groupSel").value; return S.accounts.filter((a) => g === "" || (g === "tick" ? TICK.has(a.name) : g[0] === "b" ? a.bot === +g.slice(1) : a.group === g.slice(1))); }
const chosen = () => inGroup().filter((a) => !a.gone && ($("groupSel").value !== "" || a.enabled));
const shown = () => { const g = $("trkGroup").value; return S.accounts.filter((a) => g === "" || a.group === g.slice(1)); };
function fill(sel, head) { const G = [...new Set([...S.accounts, ...S.creds].map((a) => a.group))].sort((a, b) => a.localeCompare(b, "vi", { numeric: true })), v = sel.value, k = JSON.stringify([head, G]); if (sel.dataset.k === k) return; sel.dataset.k = k; sel.replaceChildren(...head.map(([x, t]) => h("option", { value: x }, t)), ...G.map((g) => h("option", { value: "g" + g }, g ? "Nhóm " + g : "Chưa có nhóm"))); sel.value = v; if (sel.selectedIndex < 0) sel.value = ""; $("groups").replaceChildren(...G.filter(Boolean).map((g) => h("option", { value: g }))); }
function showTab(n) { qa("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === n)); qa(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + n)); if (n === "results") results(); if (S) draw(); }
qa("#nav button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

function drawRun() {
  const n = chosen().length, V = Object.values(S.live), done = V.filter((v) => !/^(chờ|chưa)/.test(v.status) && /^(xong|lỗi|cần|thiếu|đã dừng)/.test(v.status)).length;
  $("startBtn").classList.toggle("hidden", S.running); $("stopBtn").classList.toggle("hidden", !S.running); $("startBtn").disabled = !n;
  $("runHint").textContent = `${n} acc sẽ chạy. Mỗi acc: quay sự kiện${mode === "full" ? ", đá GLXH, quay lần nữa" : ""}, mở BP và Star Point, ghi tài nguyên.`;
  const all = inGroup(), gone = all.filter((a) => a.gone).length, off = $("groupSel").value === "" ? all.filter((a) => !a.gone && !a.enabled).length : 0, why = [];
  if (gone) why.push(`${gone} acc cần lấy lại key nên chưa chạy.`); if (off) why.push(`${off} acc đang tắt.`); if (!all.length) why.push($("groupSel").value === "tick" ? "Chưa tick acc nào ở Theo dõi." : "Chưa có acc nào.");
  $("runWhy").textContent = why.join(" "); $("runWhy").classList.toggle("hidden", !why.length); $("allOn").classList.toggle("hidden", !off);
  $("bar").style.width = (V.length ? Math.round((done / V.length) * 100) : 0) + "%";
  $("progText").textContent = S.running ? (S.job === "scan" ? "Đang quét acc đã lưu" : `Đã xong ${done}/${V.length} acc`) : V.length ? `Lần chạy gần nhất: ${done}/${V.length} acc` : "Chưa chạy";
  const run = Object.entries(S.live).filter(([, v]) => !/^(chờ|chưa|xong|lỗi|cần|thiếu|đã)/.test(v.status)).map(([k]) => k); $("curText").textContent = S.running && run.length ? "Đang chạy: " + run.join(", ") : "";
  if (!(document.activeElement && document.activeElement.matches("#liveTbl input"))) q("#liveTbl tbody").replaceChildren(...all.map((a) => { const s = st(a);
    return h("tr", {}, h("td", {}, a.name), h("td", { class: "small" }, a.group || "—"), h("td", {}, a.bot + 1), h("td", {}, h("input", { class: "cell sm", type: "number", min: 1, max: 99, value: a.matches || "", placeholder: S.def || "", "aria-label": "Số trận của " + a.name, onchange: (e) => edit({ name: a.name, matches: e.target.value }) })), h("td", {}, chip(s.status)), h("td", { class: "small" }, s.note, s.status === "cần đăng nhập lại" ? h("div", {}, h("button", { class: "btn sm", onclick: () => relog(a) }, "Lấy key")) : null)); }));
  const L = $("log"), stick = L.scrollHeight - L.scrollTop - L.clientHeight < 40; L.textContent = S.log.join("\n"); if (stick) L.scrollTop = L.scrollHeight;
}
function drawTrack() {
  const A = S.accounts, sum = (k) => A.reduce((t, a) => t + (a.res[k] || 0), 0), done = A.filter((a) => /^xong/.test((S.today[a.name] || {}).status || "")).length;
  $("stDone").textContent = done; $("stLeft").textContent = A.length - done; $("stFc").textContent = num(sum("fc")); $("stMc").textContent = num(sum("mc")); $("stBp").textContent = short(sum("bp")); $("stSvip").textContent = A.filter((a) => a.res.svip).length;
  $("selN").textContent = TICK.size; $("tickRun").disabled = S.running || !TICK.size; const Vw = shown(); $("selAll").checked = Vw.length > 0 && Vw.every((a) => TICK.has(a.name)); $("bulkN").textContent = TICK.size; $("bulk").classList.toggle("hidden", !TICK.size);
  if (document.activeElement && document.activeElement.matches("#trkTbl .grp")) return;
  q("#trkTbl tbody").replaceChildren(...Vw.map((a) => { const r = a.res, n = (k) => h("td", { class: "num" }, num(r[k]));
    return h("tr", {}, h("td", {}, h("input", { type: "checkbox", checked: TICK.has(a.name), "aria-label": "Tick " + a.name, onchange: (e) => { e.target.checked ? TICK.add(a.name) : TICK.delete(a.name); draw(); } })), h("td", {}, a.name), h("td", {}, h("input", { class: "cell grp", list: "groups", value: a.group, "aria-label": "Nhóm của " + a.name, onchange: (e) => { e.target.blur(); edit({ name: a.name, group: e.target.value }); } })), h("td", {}, a.bot + 1), h("td", { class: "num" }, num(r.level ?? a.level)),
      h("td", { class: r.svip ? "svip-y" : "svip-n", title: r.svip_until ? "Đến " + r.svip_until : "" }, r.svip == null ? "—" : r.svip ? "Có" : "không"), h("td", { class: "num", title: num(r.bp) }, short(r.bp)), ["fc", "mc", "cup", "sp", "evo", "icon", "phieu"].map(n), h("td", { class: "num" }, r.ncl == null ? "—" : r.ncl + " / " + r.tbv), h("td", {}, chip(st(a).status)), h("td", { class: "small" }, r.updated || "—")); }));
}
// ------------------------------------------------ tài khoản + lấy key
let cur = null; const skip = new Set(); const have = (c) => c.key && !c.gone;
function drawAcc() {
  const AC = S.creds, G = $("accGroup").value, inG = (x) => G === "" || x.group === G.slice(1), C = AC.filter(inG), extra = S.accounts.filter((a) => !a.new && inG(a) && !AC.some((c) => c.name === a.name)), acc = (c) => S.accounts.find((a) => a.name === c.name || a.new === c.user);
  $("keyCount").textContent = C.length ? `${C.filter(have).length}/${C.length} acc đã có key` : ""; $("accNone").classList.toggle("hidden", C.length + extra.length > 0);
  const tick = (a) => h("input", { type: "checkbox", checked: !!(a && a.enabled), disabled: !a, "aria-label": "Bật acc", onchange: (e) => edit({ name: a.name, enabled: e.target.checked }) });
  const grp = (v, who, fn) => h("input", { class: "cell grp", list: "groups", value: v, "aria-label": "Nhóm của " + who, onchange: (e) => { const g = e.target.value; e.target.blur(); fn(g); } });
  if (!(document.activeElement && document.activeElement.matches("#accTbl .grp"))) { q("#accTbl tbody").replaceChildren(...C.map((c) => h("tr", { class: cur === c.user ? "sel" : "" }, h("td", {}, tick(acc(c))), h("td", {}, c.user), h("td", {}, c.name || "có sau lần chạy đầu"), h("td", {}, grp(c.group, c.user, (g) => api("/api/cred/edit", { user: c.user, group: g }).then(poll))), h("td", {}, h("span", { class: "chip " + (have(c) ? "ok" : c.gone ? "bad" : "") }, have(c) ? "đã có" : c.gone ? "cần lấy lại" : "chưa có")),
    h("td", {}, h("select", { "aria-label": "Bot của " + c.user, onchange: (e) => api("/api/cred/edit", { user: c.user, bot: +e.target.value }).then(poll) }, h("option", { value: "0" }, "Bot 1"), h("option", { value: "1" }, "Bot 2"))),
    h("td", { class: "act" }, h("button", { class: "btn sm", disabled: S.running, onclick: () => pick(c) }, c.key ? "Lấy lại" : "Lấy key"), " ", h("button", { class: "btn ghost sm", onclick: () => { if (confirm("Xóa " + c.user + " khỏi app?")) api("/api/cred/edit", { user: c.user, remove: true }).then(poll); } }, "Xóa")))),
    ...extra.map((a) => h("tr", {}, h("td", {}, tick(a)), h("td", { class: "small" }, "agios đang nhớ"), h("td", {}, a.name), h("td", {}, grp(a.group, a.name, (g) => edit({ name: a.name, group: g }))), h("td", {}, h("span", { class: "chip " + (a.gone ? "bad" : "ok") }, a.gone ? "đã mất" : "agios giữ")), h("td", {}, "Bot " + (a.bot + 1)), h("td", { class: "act" }, h("button", { class: "btn ghost sm", onclick: () => { if (confirm("Xóa " + a.name + " khỏi app?")) edit({ name: a.name, remove: true }); } }, "Xóa")))));
  qa("#accTbl select").forEach((s, i) => (s.value = String(C[i].bot))); }
  const cc = AC.find((c) => c.user === cur), b = cc ? cc.bot : S.ext[0] ? 1 : 0, need = !S.ext[b] && (b === 0 || AC.some((c) => c.bot === 1));
  $("extMsg").classList.toggle("hidden", !need); $("extT").textContent = `Làm một lần cho Bot ${b + 1}: cài tiện ích Tự điền sso_key và đăng nhập agios.top trong trình duyệt này.`; $("extB").dataset.b = b;
  $("cStart").classList.toggle("hidden", !!cur); $("cStart").disabled = S.running || !C.some((c) => !have(c)); $("cKey").disabled = S.running;
}
async function copy(what, btn) { const r = await api("/api/cred/copy", { user: cur, what }); if (!r.ok) return toast(r.error, true); try { await navigator.clipboard.writeText(r.value); } catch (e) { return toast("Trình duyệt chặn chép. Bấm vào trang này rồi thử lại.", true); } if (btn) { const o = btn.textContent; btn.textContent = "Đã chép"; setTimeout(() => (btn.textContent = o), 1200); } }
async function pick(c) {
  if (!S.win[c.bot]) { const r = await api("/api/cred/open", { bot: c.bot }); if (!r.ok) return toast(r.error, true); }
  cur = c.user; $("curT").textContent = c.user; $("curP").textContent = `Dùng cửa sổ trình duyệt của Bot ${c.bot + 1}. Nếu bot đang giữ acc khác, bấm Đăng xuất ở góc phải agios một lần.`; $("curE").textContent = ""; $("curB").classList.remove("hidden"); copy("user"); await poll(); draw();
}
const inAcc = (c) => { const G = $("accGroup").value; return G === "" || c.group === G.slice(1); };
function next() { const c = S.creds.find((c) => inAcc(c) && !have(c) && !skip.has(c.user)); if (c) return pick(c); cur = null; $("curB").classList.add("hidden"); $("curT").textContent = skip.size ? "Đã hết lượt" : ($("accGroup").value ? "Nhóm này đã đủ key" : "Đã đủ key"); $("curP").textContent = skip.size ? skip.size + " acc bị bỏ qua, bấm Bắt đầu lấy key để làm lại." : "Sang mục Chạy rồi bấm Bắt đầu. App tự đăng nhập từng acc."; skip.clear(); draw(); }
function relog(a) { showTab("accounts"); const c = S.creds.find((c) => c.name === a.name || c.user === a.new); c ? pick(c) : toast("Acc này do agios nhớ. Nhập tài khoản của nó ở Nhập hàng loạt để lấy key mới.", true); }
$("accGroup").onchange = () => draw(); $("cStart").onclick = next; $("cSkip").onclick = () => { skip.add(cur); next(); }; qa("[data-c]").forEach((b) => (b.onclick = () => copy(b.dataset.c, b)));
$("extB").onclick = async (e) => { const r = await api("/api/cred/open", { bot: +e.target.dataset.b }); if (!r.ok) toast(r.error, true); };
$("cKey").onclick = async () => { $("curE").textContent = ""; let key = ""; try { key = await navigator.clipboard.readText(); } catch (e) { key = prompt("Dán sso_key vào đây") || ""; } const r = await api("/api/cred/key", { user: cur, key }); if (!r.ok) return ($("curE").textContent = r.error); await poll(); next(); };
$("importBtn").onclick = () => { $("importText").value = ""; $("importDlg").showModal(); }; $("importCancel").onclick = () => $("importDlg").close();
$("importOk").onclick = async () => { const r = await api("/api/cred/import", { text: $("importText").value, group: $("importG").value, bot: $("u2").value.trim() ? -1 : 0 }); if (!r.ok) return toast(r.error, true); $("importDlg").close(); toast(`Đã nhập ${r.added} acc${r.bad ? ", bỏ qua " + r.bad + " dòng sai" : ""}.`); poll(); };
// ------------------------------------------------ sự kiện, kết quả
function drawJp() {
  const j = S.jp || {}, W = j.wins || []; $("jpPool").textContent = j.pool ? num(j.pool) + " FC" : "—"; $("jpRate").textContent = j.rate ? "+" + num(j.rate) + " FC/phút" : ""; $("jpCnt").textContent = num(j.total || 0) + " lần"; $("jpMed").textContent = j.median ? num(j.median) + " FC" : "—"; $("jpRange").textContent = j.range || "—"; $("jpGap").textContent = j.every || "—"; $("jpNext").textContent = j.next || "—";
  $("jpRead").textContent = j.read ? `Đọc từ agios lúc ${j.read}, cập nhật mỗi khi app chạy một acc. Chỉ để tham khảo, không chắc chắn.` : "Số sẽ có sau khi app chạy acc đầu tiên.";
  q("#jpTbl tbody").replaceChildren(...W.map((w) => h("tr", {}, h("td", {}, w.time.slice(5)), h("td", { class: "num", style: "color:#fbbf24" }, num(w.level) + " FC"), h("td", {}, w.winner), h("td", { class: "small" }, w.gap))));
  const cv = $("jpHist"), w = (cv.width = cv.clientWidth || 500), H = cv.height, g = cv.getContext("2d"); g.clearRect(0, 0, w, H); if (!W.length) return; const lv = W.map((x) => Math.floor(x.level / 1000)), lo = Math.min(...lv), hi = Math.max(...lv), B = Array.from({ length: hi - lo + 1 }, (_, i) => lv.filter((x) => x === lo + i).length), mx = Math.max(...B), bw = w / B.length;
  g.font = "11px Segoe UI,sans-serif"; g.textAlign = "center"; B.forEach((c, i) => { const y = (c / mx) * (H - 40); g.fillStyle = "#fbbf24"; g.fillRect(i * bw + 2, H - 18 - y, Math.max(1, bw - 4), y); g.fillStyle = "#8da0bf"; g.fillText(lo + i + "k", i * bw + bw / 2, H - 4); if (c) g.fillText(c, i * bw + bw / 2, H - 23 - y); });
}
async function results() { const R = await api("/api/results"); if (!Array.isArray(R)) return; const gof = (n) => (S.accounts.find((a) => a.name === n) || S.creds.find((c) => c.user === n) || {}).group || ""; q("#resTbl tbody").replaceChildren(...R.filter((r) => (!$("onlyBad").checked || r.status !== "xong") && ($("resGroup").value === "" || gof(r.acc) === $("resGroup").value.slice(1))).map((r) => h("tr", {}, h("td", {}, r.date), h("td", {}, r.time), h("td", {}, r.acc), h("td", { class: "small" }, gof(r.acc) || "—"), h("td", {}, r.mode === "full" ? "Đầy đủ" : "Chỉ quay"), h("td", {}, +r.matches_target ? `${r.matches_played || 0}/${r.matches_target}` : "—"), h("td", { class: "small" }, r.event), h("td", {}, chip(r.status)), h("td", { class: "small" }, r.note)))); }
$("refreshRes").onclick = $("onlyBad").onchange = $("resGroup").onchange = results; $("resCsv").onclick = () => dl("/api/results.csv", "ket-qua.csv"); $("jpCsv").onclick = () => dl("/api/jp.csv", "lich-su-no-jp.csv"); $("accCsv").onclick = () => dl("/api/accounts.csv", "acc.csv"); $("gala").onclick = () => api("/api/open", { what: "gala" }); $("openData").onclick = () => api("/api/open", { what: "data" });
// ------------------------------------------------ vòng cập nhật
function draw() { $("verText").textContent = "Phiên bản " + S.version; $("accCount").textContent = Math.max(S.creds.length, S.accounts.length); $("scanBtn").disabled = S.running; fill($("groupSel"), [["", "Tất cả acc đang bật"], ["tick", "Acc đã tick ở Theo dõi"], ["b0", "Acc của Bot 1"], ["b1", "Acc của Bot 2"]]); for (const i of ["trkGroup", "accGroup", "resGroup"]) fill($(i), [["", "Tất cả nhóm"]]); drawRun(); drawTrack(); drawAcc(); drawJp(); const u = S.update, on = !!(u && u.available); $("updateBanner").classList.toggle("hidden", !on); $("applyUpd").classList.toggle("hidden", !on); if (on) $("updateBanner").textContent = `Có bản mới ${u.latest}, bấm để cập nhật`; }
async function poll() { const r = await api("/api/state"); if (r.error) { if (r.off) $("verText").textContent = r.error; return; } r.def = S && S.def; const k = JSON.stringify(r); S = r; for (const n of TICK) if (!S.accounts.some((a) => a.name === n)) TICK.delete(n); if (k !== last) { last = k; draw(); } }
async function edit(b) { await api("/api/account", b); poll(); }
async function start(job, names) { const r = await api("/api/start", { job, names }); if (!r.ok) return toast(r.error, true); showTab("run"); poll(); }
qa("#modeSeg button").forEach((b) => (b.onclick = () => { mode = b.dataset.mode; qa("#modeSeg button").forEach((x) => x.classList.toggle("active", x === b)); $("matchesField").classList.toggle("hidden", mode !== "full"); draw(); }));
$("groupSel").onchange = () => draw(); $("allOn").onclick = () => edit({ name: "*", enabled: true }); $("matchesInp").onchange = async (e) => { const n = +e.target.value; if (n > 0) { await api("/api/settings", { matches: n }); load(); } };
$("startBtn").onclick = () => start(mode, chosen().map((a) => a.name)); $("stopBtn").onclick = async () => { await api("/api/stop", {}); toast("Đang dừng. Trận đang đá trên agios vẫn đá cho xong."); }; $("scanBtn").onclick = () => start("scan");
$("tickRun").onclick = () => start("quick", [...TICK]); $("selAll").onchange = (e) => { shown().forEach((a) => (e.target.checked ? TICK.add(a.name) : TICK.delete(a.name))); draw(); };
$("trkGroup").onchange = () => { TICK.clear(); draw(); };
$("bulkSet").onclick = async () => { const g = $("bulkG").value.trim(), n = TICK.size; await api("/api/account", { names: [...TICK], group: g }); toast(g ? `Đã đưa ${n} acc vào nhóm ${g}.` : `Đã bỏ nhóm của ${n} acc.`); $("bulkG").value = ""; TICK.clear(); poll(); draw(); };
qa("[data-bot]").forEach((b) => (b.onclick = async () => { const n = TICK.size, r = await api("/api/account", { names: [...TICK], bot: +b.dataset.bot }); if (!r.ok) return toast(r.error, true); toast(r.n < n ? `Đã chuyển ${r.n}/${n} acc. Acc chưa có key trong app thì không chuyển được.` : `Đã chuyển ${n} acc.`, r.n < n); TICK.clear(); poll(); draw(); }));
// ------------------------------------------------ cài đặt
const F = ["switch_minutes", "minutes_per_match", "browser", "discord_mode", "update_repo", "codes"], K = ["gift_svip", "gift_mail", "gift_club", "open_bp", "open_sp", "predict", "headless", "discord_enabled", "auto_check_updates"];
async function load() { const s = await api("/api/settings"); if (s.error) return; F.forEach((k) => ($(k).value = s[k])); K.forEach((k) => ($(k).checked = s[k])); $("matchesInp").value = s.matches; $("u1").value = s.agios_user; const b = s.extra_bots[0] || {}; $("u2").value = b.user || ""; const ph = (x, y) => (x ? "Đã lưu, để trống là giữ nguyên" : y); $("p1").placeholder = ph(s.agios_pass_set, ""); $("p2").placeholder = ph(b.pass_set, ""); $("discord_webhook").placeholder = ph(s.discord_webhook_set, "https://discord.com/api/webhooks/..."); $("p1").value = $("p2").value = $("discord_webhook").value = ""; if (S) { S.def = s.matches; draw(); } if (!s.welcomed && !$("wel").open) $("wel").showModal(); }
async function save(quiet) { const b = { agios_user: $("u1").value.trim(), agios_pass: $("p1").value, extra_bots: $("u2").value.trim() ? [{ user: $("u2").value.trim(), pass: $("p2").value }] : [], discord_webhook: $("discord_webhook").value.trim() }; F.forEach((k) => (b[k] = $(k).value)); K.forEach((k) => (b[k] = $(k).checked)); const r = await api("/api/settings", b); if (!r.ok) return toast(r.error || "Không lưu được", true); await load(); if (!quiet) toast("Đã lưu cài đặt."); }
$("saveSet").onclick = () => save(); $("dTest").onclick = async () => { const r = await api("/api/discord/test", { url: $("discord_webhook").value.trim() }); toast(r.ok ? "Đã gửi tin thử." : r.error, !r.ok); };
$("chk").onclick = async () => { await save(true); $("updMsg").textContent = "Đang kiểm tra"; const u = (await api("/api/update/check", {})).update || {}; $("updMsg").textContent = u.error || (u.available ? "Có bản mới " + u.latest : "Bạn đang dùng bản mới nhất"); poll(); };
$("applyUpd").onclick = $("updateBanner").onclick = async () => { const r = await api("/api/update/apply", {}); toast(r.ok ? "Đang cài bản mới, app sẽ tự mở lại." : r.error, !r.ok); };
$("welOk").onclick = async () => { await api("/api/settings", { welcomed: true }); $("wel").close(); };
poll().then(load); setInterval(poll, 1500);
