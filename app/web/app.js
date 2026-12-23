"use strict";
// ---------------------------------------------------------------- tiện ích
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

let TOKEN = new URLSearchParams(location.search).get("t") || sessionStorage.getItem("t") || "";
if (TOKEN) { sessionStorage.setItem("t", TOKEN); history.replaceState(null, "", "/"); }

let offline = false;
async function api(path, body) {
  const opt = body === undefined
    ? { headers: { "X-Token": TOKEN } }
    : { method: "POST", headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) };
  try {
    const r = await fetch(path, opt);
    offline = false;
    if (r.status === 401) { toast("Phiên làm việc hết hạn. Hãy mở lại app từ biểu tượng trên màn hình.", true); return {}; }
    return await r.json();
  } catch (e) {
    if (!offline) toast("Mất kết nối với app. Nếu vừa cập nhật, hãy dùng cửa sổ mới vừa mở.", true);
    offline = true;
    return {};
  }
}

function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v;
    else if (k === "checked") e.checked = !!v;
    else e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return e;
}

let toastTimer;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), err ? 7000 : 3500);
}

function chip(status) {
  const s = (status || "").toLowerCase();
  let cls = "";
  if (s === "xong") cls = "ok";
  else if (s === "đang chạy") cls = "run";
  else if (s.startsWith("lỗi")) cls = "bad";
  else if (s === "đã dừng" || s.startsWith("thiếu")) cls = "warn";
  return h("span", { class: "chip " + cls }, status || "chưa chạy");
}

// ---------------------------------------------------------------- điều hướng
function showTab(name) {
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + name));
  if (name === "results") loadResults();
  if (name === "accounts") loadAccounts();
  if (name === "track") loadTrack();
  if (name === "event") pollJP();
  if (name === "settings") loadSettings();
}
$$("#nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- tài khoản
let accounts = [];     // bản lưu trên máy
let accRows = [];      // bản đang sửa trong bảng

async function loadAccounts() {
  accounts = (await api("/api/accounts")) || [];
  if (!Array.isArray(accounts)) accounts = [];
  accRows = accounts.map((a) => ({ user: a.user, pass: "", c2: "", group: a.group, enabled: a.enabled, has_pass: a.has_pass, has_c2: a.has_c2, sso: "", has_sso: a.has_sso, use_sso: a.use_sso }));
  renderAccTable();
  renderGroupSel();
  $("#accCount").textContent = accounts.length;
}

function renderAccTable() {
  const tb = $("#accTbl tbody");
  tb.replaceChildren(...accRows.map((r, i) => h("tr", {},
    h("td", {}, h("input", { value: r.user, placeholder: "tên acc", oninput: (e) => (r.user = e.target.value) })),
    h("td", {}, h("input", { type: "password", autocomplete: "new-password", value: r.pass, placeholder: r.has_pass ? "đã lưu (để trống = giữ)" : "mật khẩu", oninput: (e) => (r.pass = e.target.value) })),
    h("td", {}, h("input", { type: "password", autocomplete: "new-password", value: r.c2, placeholder: r.has_c2 ? "đã lưu" : "C2", style: "min-width:80px;width:100px", oninput: (e) => (r.c2 = e.target.value) })),
    h("td", {}, h("input", { type: "password", autocomplete: "new-password", value: r.sso, placeholder: r.has_sso ? (r.use_sso ? "đã lưu (đang dùng)" : "đã lưu") : "sso_key (nếu cần)", title: "Dán sso_key khi Garena báo 'yêu cầu xác minh'. Để trống = giữ.", style: "min-width:110px;width:130px", oninput: (e) => (r.sso = e.target.value) }),
      " ", h("button", { class: "btn ghost sm", type: "button", title: "Mở account.garena.com bằng trình duyệt thường của bạn và hướng dẫn lấy sso_key", onclick: () => getSso(r.user) }, "Lấy ▸")),
    h("td", {}, h("input", { value: r.group, style: "width:110px", oninput: (e) => (r.group = e.target.value) })),
    h("td", {}, h("input", { type: "checkbox", checked: r.enabled, onchange: (e) => (r.enabled = e.target.checked) })),
    h("td", {}, h("span", { class: "x", title: "Xóa dòng", onclick: () => { accRows.splice(i, 1); renderAccTable(); } }, "✕")),
  )));
}

$("#addRow").addEventListener("click", () => {
  accRows.push({ user: "", pass: "", c2: "", group: `Đợt ${Math.floor(accRows.length / 10) + 1}`, enabled: true });
  renderAccTable();
  const last = $$("#accTbl tbody tr:last-child input")[0];
  if (last) last.focus();
});

$("#saveAcc").addEventListener("click", async () => {
  const bad = accRows.find((r) => r.user.trim() && !r.has_pass && !r.pass);
  if (bad) return toast(`Acc "${bad.user}" chưa có mật khẩu.`, true);
  const res = await api("/api/accounts/save", { accounts: accRows.map((r) => ({ user: r.user, pass: r.pass, c2: r.c2, sso: r.sso, group: r.group, enabled: r.enabled })) });
  if (res.ok) { toast("Đã lưu danh sách acc."); loadAccounts(); }
});

$("#importBtn").addEventListener("click", () => { $("#importText").value = ""; $("#importDlg").showModal(); });
$("#importCancel").addEventListener("click", () => $("#importDlg").close());
$("#importOk").addEventListener("click", async () => {
  const res = await api("/api/accounts/import", { text: $("#importText").value });
  $("#importDlg").close();
  if (res.ok) { toast(`Đã nhập: thêm ${res.added}, cập nhật ${res.updated}, bỏ qua ${res.skipped}.`); loadAccounts(); }
});

function renderGroupSel() {
  const sel = $("#groupSel");
  const cur = sel.value;
  const groups = [...new Set(accounts.map((a) => a.group).filter(Boolean))];
  sel.replaceChildren(h("option", { value: "" }, "Tất cả acc đang bật"), ...groups.map((g) => h("option", { value: g }, g)));
  sel.value = groups.includes(cur) ? cur : "";
}

// ---------------------------------------------------------------- chạy
let mode = "full";
$$("#modeSeg button").forEach((b) => b.addEventListener("click", () => {
  mode = b.dataset.mode;
  $$("#modeSeg button").forEach((x) => x.classList.toggle("active", x === b));
  $("#matchesField").classList.toggle("hidden", mode === "gifts");
  updateHint();
}));

function updateHint() {
  const n = selectedUsers().length;
  const mins = Math.max(0, n - 1) * 5;
  $("#runHint").textContent = `${n} acc sẽ chạy. Agios chỉ cho đổi acc Garena mỗi 5 phút, nên riêng việc chờ đổi acc đã mất khoảng ${mins} phút` +
    (mode === "full" ? " (chưa tính thời gian đá trận)." : ".");
}
$("#groupSel").addEventListener("change", updateHint);

function selectedUsers() {
  const g = $("#groupSel").value;
  return accounts.filter((a) => a.enabled && (!g || a.group === g)).map((a) => a.user);
}

$("#startBtn").addEventListener("click", async () => {
  const users = selectedUsers();
  if (!users.length) return toast("Chưa có acc nào để chạy. Vào tab Tài khoản để thêm.", true);
  const m = parseInt($("#matchesInp").value, 10);
  const res = await api("/api/run", { mode, users, matches: mode === "full" && m > 0 ? m : null });
  if (res.ok) toast(`Bắt đầu chạy ${res.total} acc.`); else if (res.error) toast(res.error, true);
  poll();
});
$("#stopBtn").addEventListener("click", async () => {
  const res = await api("/api/stop", {});
  if (res.ok) toast("Đang dừng..."); else if (res.error) toast(res.error, true);
});
$("#clearLog").addEventListener("click", () => ($("#log").textContent = ""));

let lastState = null;
function renderState(s) {
  lastState = s;
  $("#verText").textContent = "Phiên bản " + s.version;
  $("#startBtn").classList.toggle("hidden", s.running);
  $("#stopBtn").classList.toggle("hidden", !s.running);
  const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
  $("#bar").style.width = pct + "%";
  $("#progText").textContent = s.running ? `Đã xong ${s.done}/${s.total} acc` : (s.total ? `Lần chạy gần nhất: ${s.done}/${s.total} acc` : "Chưa chạy");
  $("#curText").textContent = s.running && s.current ? "Đang chạy: " + s.current : "";

  renderLive(s);

  // cập nhật
  const u = s.update, ban = $("#updateBanner");
  if (u && u.available && !u.error) {
    ban.textContent = `Có bản mới ${u.latest} — bấm để cập nhật`;
    ban.classList.remove("hidden");
  } else ban.classList.add("hidden");
  $("#applyUpd").classList.toggle("hidden", !(u && u.available && !u.error));
}

let liveSig = "";
function renderLive(s) {
  const tb = $("#liveTbl tbody");
  const sig = accounts.map((a) => a.user + "|" + a.group).join(",");
  if (sig !== liveSig || !tb.children.length) {
    liveSig = sig;
    tb.replaceChildren(...accounts.map((a) => {
      const inp = h("input", { class: "cell sm", type: "number", min: "0", max: "99", placeholder: "auto",
        title: "Số trận GLXH riêng cho acc này. Để trống = dùng số trận chung hoặc ngẫu nhiên.",
        onchange: async (e) => {
          const r = await api("/api/accounts/matches", { user: a.user, matches: e.target.value });
          if (!r.ok) return toast(r.error || "Không lưu được.", true);
          a.matches = r.matches;
          toast(r.matches ? `${a.user}: ${r.matches} trận.` : `${a.user}: dùng số trận chung.`);
        },
        onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); } });
      inp.value = a.matches || "";
      return h("tr", { "data-u": a.user }, h("td", {}, a.user), h("td", {}, a.group), h("td", {}, inp), h("td", { class: "st" }), h("td", { class: "small nt" }));
    }));
  }
  for (const tr of tb.children) {
    const u = tr.dataset.u;
    const live = s.live && s.live[u];
    const today = s.today && s.today[u];
    const st = live ? live.status : (today ? today.status : "");
    const note = live ? live.note : (today ? today.note : "");
    tr.querySelector(".st").replaceChildren(chip(st));
    tr.querySelector(".nt").textContent = note || "";
    const inp = tr.querySelector("input");
    const acc = accounts.find((x) => x.user === u);
    if (acc && document.activeElement !== inp) inp.value = acc.matches || "";
  }
}

async function poll() {
  const s = await api("/api/state");
  if (s && s.version) renderState(s);
}

let logNext = 0;
async function pollLog() {
  const r = await api("/api/log?since=" + logNext);
  if (r && r.lines) {
    logNext = r.next;
    if (r.lines.length) {
      const el = $("#log");
      const stick = el.scrollTop + el.clientHeight >= el.scrollHeight - 30;
      el.append(document.createTextNode(r.lines.join("\n") + "\n"));
      if (stick) el.scrollTop = el.scrollHeight;
    }
  }
}

// ---------------------------------------------------------------- kết quả
async function loadResults() {
  const rows = (await api("/api/results")) || [];
  const only = $("#onlyBad").checked;
  const tb = $("#resTbl tbody");
  tb.replaceChildren(...rows.filter((r) => !only || r.status !== "xong").map((r) => h("tr", {},
    h("td", {}, r.date), h("td", {}, r.time), h("td", {}, r.acc),
    h("td", {}, r.mode === "gifts" ? "Quà" : "Đầy đủ"),
    h("td", {}, r.matches_target ? `${r.matches_played || 0}/${r.matches_target}` : "—"),
    h("td", { class: "small" }, r.event), h("td", {}, chip(r.status)),
    h("td", { class: "small" }, r.note, r.hint ? h("div", { style: "color:#fbbf24" }, "→ " + r.hint) : null),
  )));
}
$("#refreshRes").addEventListener("click", loadResults);
$("#onlyBad").addEventListener("change", loadResults);
$("#csvLink").addEventListener("click", async (e) => {
  e.preventDefault();
  const r = await fetch("/api/results.csv", { headers: { "X-Token": TOKEN } });
  const blob = await r.blob();
  const a = h("a", { href: URL.createObjectURL(blob), download: "ket-qua.csv" });
  document.body.append(a); a.click(); a.remove();
});

// ---------------------------------------------------------------- cài đặt
const TEXT_KEYS = ["agios_user", "update_repo", "discord_user_id", "event_url"];
const NUM_KEYS = ["matches_min", "matches_max", "minutes_per_match", "garena_switch_seconds", "check_workers"];
const BOOL_KEYS = ["headless", "auto_check_updates", "discord_enabled", "event_share"];
const SECRET_KEYS = ["agios_pass", "github_token", "discord_webhook"];

async function loadSettings() {
  const s = await api("/api/settings");
  if (!s || s.error) return;
  TEXT_KEYS.forEach((k) => ($("#s_" + k).value = s[k] || ""));
  NUM_KEYS.forEach((k) => ($("#s_" + k).value = s[k]));
  BOOL_KEYS.forEach((k) => ($("#s_" + k).checked = !!s[k]));
  $("#s_browser").value = s.browser;
  $("#s_discord_mode").value = s.discord_mode || "each";
  SECRET_KEYS.forEach((k) => { const el = $("#s_" + k); el.value = ""; el.placeholder = s[k + "_set"] ? "đã lưu (để trống = giữ)" : ""; });
  extraBots = (s.extra_bots || []).map((b) => ({ user: b.user, pass: "", pass_set: b.pass_set }));
  renderBots();
}

let extraBots = [];
function renderBots() {
  $("#extraBots").replaceChildren(...extraBots.map((b, i) => h("div", { class: "row gap wrap bot-row" },
    h("span", { class: "botno" }, "Bot " + (i + 2)),
    h("div", { class: "field" }, h("label", {}, "Tên đăng nhập bot"),
      h("input", { value: b.user, autocomplete: "off", oninput: (e) => (b.user = e.target.value) })),
    h("div", { class: "field" }, h("label", {}, "Mật khẩu bot"),
      h("input", { type: "password", value: b.pass, autocomplete: "new-password", placeholder: b.pass_set ? "đã lưu (để trống = giữ)" : "", oninput: (e) => (b.pass = e.target.value) })),
    h("span", { class: "x", title: "Xóa bot này", onclick: () => { extraBots.splice(i, 1); renderBots(); } }, "✕"))));
}
$("#addBot").addEventListener("click", () => {
  if (extraBots.length >= 9) return toast("Tối đa 10 bot.", true);
  extraBots.push({ user: "", pass: "", pass_set: false });
  renderBots();
});

$("#saveSet").addEventListener("click", async () => {
  const body = { browser: $("#s_browser").value, discord_mode: $("#s_discord_mode").value };
  TEXT_KEYS.forEach((k) => (body[k] = $("#s_" + k).value));
  NUM_KEYS.forEach((k) => (body[k] = parseInt($("#s_" + k).value, 10) || 0));
  BOOL_KEYS.forEach((k) => (body[k] = $("#s_" + k).checked));
  SECRET_KEYS.forEach((k) => (body[k] = $("#s_" + k).value));
  body.extra_bots = extraBots.map((b) => ({ user: b.user, pass: b.pass }));
  const res = await api("/api/settings", body);
  if (res.ok) { toast("Đã lưu cài đặt."); loadSettings(); }
});

$("#discordTest").addEventListener("click", async () => {
  const typed = $("#s_discord_webhook").value.trim();
  $("#discordMsg").textContent = "Đang gửi...";
  const r = await api("/api/discord/test", { url: typed });
  $("#discordMsg").textContent = r.ok ? "Đã gửi! Kiểm tra kênh Discord. Nhớ bấm Lưu để giữ cài đặt." : (r.error || "Không gửi được.");
  toast(r.ok ? "Đã gửi tin thử." : (r.error || "Lỗi"), !r.ok);
});

$("#openData").addEventListener("click", async () => {
  const r = await api("/api/open-data", {});
  toast(r.path ? "Thư mục dữ liệu: " + r.path : (r.error || "Không mở được."), !r.ok);
});

$("#checkUpd").addEventListener("click", async () => {
  const msg = $("#updMsg");
  msg.textContent = "Đang kiểm tra...";
  try {
    const body = { update_repo: $("#s_update_repo").value, auto_check_updates: $("#s_auto_check_updates").checked };
    if ($("#s_github_token").value) body.github_token = $("#s_github_token").value;
    await api("/api/settings", body);
    const r = await api("/api/update/check", {});
    const u = r.update || {};
    msg.textContent = u.error ? u.error : (u.available ? `Có bản mới ${u.latest} (đang dùng ${u.current}).` : `Đang dùng bản mới nhất (${u.current}).`);
    poll();
  } catch (e) {
    msg.textContent = "Không kiểm tra được: " + e;
  }
});

async function applyUpdate() {
  if (lastState && lastState.running) return toast("Hãy dừng việc đang chạy trước khi cập nhật.", true);
  if (!confirm("Cập nhật app ngay? App sẽ tự mở lại, dữ liệu và acc của bạn được giữ nguyên.")) return;
  $("#updMsg").textContent = "Đang tải bản mới...";
  const r = await api("/api/update/apply", {});
  if (r.ok) {
    document.body.replaceChildren(h("div", { style: "display:grid;place-items:center;height:100vh;text-align:center;padding:30px" },
      h("div", {}, h("h1", {}, "Đã cập nhật lên " + r.version), h("p", { class: "small" }, "App đang mở lại trong cửa sổ trình duyệt mới. Bạn có thể đóng tab này."))));
  } else {
    $("#updMsg").textContent = r.error || "Cập nhật không thành công.";
    toast(r.error || "Cập nhật không thành công.", true);
  }
}
$("#applyUpd").addEventListener("click", applyUpdate);
$("#updateBanner").addEventListener("click", applyUpdate);

// ---------------------------------------------------------------- khởi động
(async function init() {
  await loadAccounts();
  updateHint();
  await poll();
  await pollLog();
  setInterval(poll, 1500);
  setInterval(pollLog, 1000);
  setInterval(async () => { if (!lastState || !lastState.running) { const a = await api("/api/accounts"); if (Array.isArray(a)) { accounts = a; $("#accCount").textContent = a.length; renderGroupSel(); } } }, 8000);
})();


// ---------------------------------------------------------------- theo dõi
const fmtInt = (n) => (n == null || n === "" ? "—" : Number(n).toLocaleString("vi-VN"));
function shortAmt(n) {
  if (!n) return "0";
  if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
  return fmtInt(n);
}

const SELECTED = new Set();
let TRK_USERS = [];
function updSel() {
  $("#selN").textContent = SELECTED.size;
  $("#chkSel").disabled = SELECTED.size === 0;
  const all = $("#selAll");
  all.checked = TRK_USERS.length > 0 && TRK_USERS.every((u) => SELECTED.has(u));
  all.indeterminate = !all.checked && SELECTED.size > 0;
}

async function loadTrack() {
  const [accs, st] = await Promise.all([api("/api/accounts"), api("/api/state")]);
  if (!Array.isArray(accs)) return;
  const today = (st && st.today) || {};
  const chk = (st && st.check) || {};
  renderCheck(chk);
  let done = 0, fc = 0, mc = 0, bp = 0, svip = 0;
  TRK_USERS = accs.map((a) => a.user);
  for (const u of [...SELECTED]) if (!TRK_USERS.includes(u)) SELECTED.delete(u);
  const rows = accs.map((a) => {
    const p = a.profile || {};
    const t = today[a.user];
    const ck = chk.live && chk.live[a.user];
    if (t && t.status === "xong") done++;
    fc += p.fc || 0; mc += p.mc || 0; bp += p.bp || 0; if (p.svip) svip++;
    const cb = h("input", { type: "checkbox", title: "Tick để chọn acc này" });
    cb.checked = SELECTED.has(a.user);
    cb.addEventListener("change", () => { cb.checked ? SELECTED.add(a.user) : SELECTED.delete(a.user); updSel(); });
    return h("tr", {},
      h("td", {}, cb),
      h("td", {}, a.user), h("td", {}, a.group),
      h("td", {}, p.name || "—"),
      h("td", { class: "num" }, p.level != null ? p.level : "—"),
      h("td", {}, p.svip == null ? "—" : h("span", { class: p.svip ? "svip-y" : "svip-n" }, p.svip ? "SVIP" : "không")),
      h("td", { class: "num", title: p.bp != null ? fmtInt(p.bp) : "" }, p.bp_text ? p.bp_text + " BP" : "—"),
      h("td", { class: "num", title: p.fc_text || "" }, fmtInt(p.fc)),
      h("td", { class: "num" }, fmtInt(p.mc)),
      h("td", { class: "num" }, fmtInt(p.cup)),
      h("td", { class: "num" }, fmtInt(p.sp)),
      h("td", { class: "num" }, fmtInt(p.evo)),
      h("td", { class: "num" }, fmtInt(p.icon)),
      h("td", { class: "num" }, fmtInt(p.phieu)),
      h("td", {}, chip(ck && ck.status !== "chưa kiểm tra" ? "🔎 " + ck.status : (t ? t.status : ""))),
      h("td", { class: "small" }, p.updated || ""),
      h("td", {}, h("button", { class: "btn ghost sm", title: "Kiểm tra FC/MC của acc này (chạy riêng, không cần đợi đợt nuôi)", onclick: () => runCheck([a.user]) }, "FC/MC"),
        " ", h("button", { class: "btn ghost sm", title: "Cập nhật đủ: LV, BP, SVIP, phiếu, FC, MC (đăng nhập qua agios, chỉ khi không đang nuôi acc)", onclick: () => runRefresh("info", [a.user]) }, "Đủ")));
  });
  $("#trkTbl tbody").replaceChildren(...rows);
  $("#stDone").textContent = done;
  $("#stLeft").textContent = Math.max(0, accs.filter((a) => a.enabled).length - done);
  $("#stFc").textContent = fmtInt(fc);
  $("#stMc").textContent = fmtInt(mc);
  $("#stBp").textContent = shortAmt(bp);
  $("#stSvip").textContent = svip;
  updSel();
}
$("#selAll").addEventListener("change", (e) => {
  TRK_USERS.forEach((u) => (e.target.checked ? SELECTED.add(u) : SELECTED.delete(u)));
  document.querySelectorAll("#trkTbl tbody input[type=checkbox]").forEach((c) => (c.checked = e.target.checked));
  updSel();
});

setInterval(() => { if ($("#tab-track").classList.contains("active") && true) loadTrack(); }, 10000);


async function runRefresh(mode, users) {
  const r = await api("/api/run", { mode, users: users || null });
  if (!r.ok) return toast(r.error || "Không chạy được.", true);
  toast(`Đang cập nhật ${r.total} acc (${mode === "fc" ? "FC/MC" : "đủ thông tin"}). Xem tiến độ ở tab Chạy.`);
  showTab("run");
  poll();
}
$("#refInfoAll").addEventListener("click", () => runRefresh("info", null));

function renderCheck(c) {
  $("#chkAll").classList.toggle("hidden", !!c.running);
  $("#chkSel").classList.toggle("hidden", !!c.running);
  $("#chkStop").classList.toggle("hidden", !c.running);
  $("#chkInfo").textContent = c.running ? `Đang kiểm tra ${c.done || 0}/${c.total || 0} acc...` : "";
}
async function runCheck(users) {
  const r = await api("/api/check", { users: users || null });
  if (!r.ok) return toast(r.error || "Không chạy được.", true);
  toast(`Đang kiểm tra ${r.total} acc (${r.workers} luồng song song).`);
  loadTrack();
}
$("#chkAll").addEventListener("click", () => runCheck(null));
$("#chkSel").addEventListener("click", () => { if (SELECTED.size) runCheck([...SELECTED]); });
$("#chkStop").addEventListener("click", async () => {
  const r = await api("/api/check/stop", {});
  toast(r.ok ? "Đang dừng kiểm tra..." : (r.error || "Lỗi"), !r.ok);
});
setInterval(() => { if ($("#tab-track").classList.contains("active") && lastState && lastState.check && lastState.check.running) loadTrack(); }, 3000);

let chkLogNext = 0;
async function pollChkLog() {
  const r = await api("/api/check/log?since=" + chkLogNext);
  if (r && r.lines) {
    chkLogNext = r.next;
    if (r.lines.length) {
      const el = $("#chkLog");
      const stick = el.scrollTop + el.clientHeight >= el.scrollHeight - 30;
      el.append(document.createTextNode(r.lines.join("\n") + "\n"));
      if (stick) el.scrollTop = el.scrollHeight;
    }
  }
}
setInterval(() => { if ($("#tab-track").classList.contains("active")) pollChkLog(); }, 1500);


// ---------------------------------------------------------------- sự kiện: quỹ JP
const fmtJ = (n) => (n == null ? "—" : Number(n).toLocaleString("vi-VN") + " FC");
let jpState = null, jpInit = false;
function drawLine(cv, pts) {
  const w = cv.clientWidth || 500, hgt = cv.height; cv.width = w;
  const g = cv.getContext("2d"); g.clearRect(0, 0, w, hgt);
  if (!pts || pts.length < 2) { g.fillStyle = "#64748b"; g.fillText("Chưa đủ dữ liệu", 10, 20); return; }
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys) * 1.05;
  g.strokeStyle = "#fbbf24"; g.lineWidth = 2; g.beginPath();
  pts.forEach((p, i) => { const x = ((p[0] - x0) / Math.max(1, x1 - x0)) * (w - 4) + 2, y = hgt - 4 - (p[1] / y1) * (hgt - 10); i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.stroke();
}
function drawBars(cv, bins) {
  const w = cv.clientWidth || 500, hgt = cv.height; cv.width = w;
  const g = cv.getContext("2d"); g.clearRect(0, 0, w, hgt);
  if (!bins || !bins.length) return;
  const mx = Math.max(...bins.map((b) => b[1]), 1), bw = (w - 4) / bins.length;
  g.fillStyle = "#fbbf24";
  bins.forEach((b, i) => { const hh = (b[1] / mx) * (hgt - 18); g.fillRect(2 + i * bw, hgt - 14 - hh, Math.max(1, bw - 2), hh); });
  g.fillStyle = "#64748b"; g.font = "10px sans-serif";
  g.fillText(fmtInt(bins[0][0]), 2, hgt - 2); const t = fmtInt(bins[bins.length - 1][0] + 1000); g.fillText(t, w - g.measureText(t).width - 2, hgt - 2);
}
async function pollJP() {
  if (!$("#tab-event").classList.contains("active")) return;
  const r = await api("/api/jp/state");
  if (!r || r.error) return;
  jpState = r;
  const bd = $("#jpBadge");
  bd.textContent = r.running ? "● Đang theo dõi" + (r.last && r.last.src ? " (" + r.last.src + ")" : "") : (r.paused ? "⏸ Đã tạm dừng" : (r.err ? "⚠ Lỗi, sẽ tự thử lại" : "○ Chưa chạy"));
  bd.className = "chip " + (r.running ? "ok" : (r.err ? "bad" : "warn"));
  $("#jpToggle").textContent = r.running ? "⏸ Tạm dừng" : "▶ Tiếp tục";
  if (!jpInit) { jpInit = true; $("#jpAuto").checked = r.auto; const s = await api("/api/settings"); $("#jpUser").value = (s && s.jp_user) || ""; }
  const st = r.stats || {};
  $("#jpPool").textContent = r.last && r.last.pool != null ? fmtJ(r.last.pool) : "—";
  $("#jpRate").textContent = r.rate != null ? "+" + fmtInt(r.rate) + " FC/phút" : "";
  $("#jpCnt").textContent = fmtInt(st.wins_total != null ? st.wins_total : st.count) + " lần";
  $("#jpMed").textContent = st.median ? fmtJ(st.median) : "—";
  $("#jpRange").textContent = st.min ? `${fmtInt(st.min)} – ${fmtInt(st.max)}` : "—";
  $("#jpGap").textContent = st.gap_avg ? st.gap_avg + " phút" : "—";
  const pred = [];
  const pool = r.last && r.last.pool;
  if (st.p_next) {
    pred.push(`Quỹ lúc này đã vượt ${fmtInt(pool)} FC; còn ${st.samples_above} lần nổ đã ghi cao hơn mức này.`);
    pred.push(`Khả năng nổ trước khi quỹ tăng thêm 1.000 FC: ${st.p_next["1000"]}% (500 FC: ${st.p_next["500"]}%, 2.000 FC: ${st.p_next["2000"]}%, 4.000 FC: ${st.p_next["4000"]}%)`);
    const eta = r.rate ? ` (khoảng ${(Math.max(0, st.expected_level - pool) / r.rate).toFixed(1)} phút nữa)` : "";
    pred.push(`Mức nổ dự kiến: ${fmtInt(st.expected_level)} FC${eta}`);
  } else pred.push(st.count >= 20 ? "Quỹ hiện tại thấp hơn gần hết mức nổ đã ghi hoặc chưa đủ mẫu cao hơn." : `Cần ≥20 lần nổ để ước tính (đã ghi ${st.count || 0}).`);
  pred.push("Ước tính từ các lần nổ trước, không chắc chắn.");
  $("#jpPred").replaceChildren(...pred.map((t) => h("li", {}, t)));
  const wins = r.wins || [];
  $("#jpChips").replaceChildren(...wins.slice(0, 24).map((w) => h("span", { class: "chip" + (w.level >= 15000 ? " warn" : "") }, fmtInt(w.level))));
  $("#jpWinsSrc").textContent = r.wins_src === "list" ? "(đọc từ danh sách trên trang)" : (wins.length ? "(chưa đọc được người trúng: mức nổ suy từ quỹ tụt)" : "");
  $("#jpTbl tbody").replaceChildren(...wins.slice(0, 200).map((w) => h("tr", {},
    h("td", {}, (w.time || "").slice(5)), h("td", { class: "num", style: "color:#fbbf24" }, fmtInt(w.level) + " FC"),
    h("td", {}, w.winner || "—"), h("td", { class: "small" }, w.gap_min ? String(w.gap_min).replace(".", ",") + " phút" : "—"))));
  drawLine($("#jpChart"), r.chart); drawBars($("#jpHist"), r.hist);
  $("#jpLog").textContent = (r.log || []).join("\n") + (r.err ? "\nLỗi: " + r.err : "");
}
async function jpDownload(path, name) {
  const r = await fetch(path, { headers: { "X-Token": TOKEN } });
  const a = h("a", { href: URL.createObjectURL(await r.blob()), download: name });
  document.body.append(a); a.click(); a.remove();
}
$("#jpExpWins").addEventListener("click", () => jpDownload("/api/jp/wins.csv", "jp-lich-su-no.csv"));
$("#jpExpHist").addEventListener("click", () => jpDownload("/api/jp/history.csv", "jp-quy-theo-thoi-gian.csv"));
$("#jpToggle").addEventListener("click", async () => {
  if (jpState && jpState.running) await api("/api/jp/stop", {});
  else { const r = await api("/api/jp/start", {}); if (!r.ok) toast(r.error || "Lỗi", true); }
  setTimeout(pollJP, 500);
});
$("#jpSave").addEventListener("click", async () => {
  await api("/api/settings", { jp_auto: $("#jpAuto").checked, jp_user: $("#jpUser").value.trim() });
  toast("Đã lưu. Áp dụng khi bấm Tiếp tục / mở lại app.");
});
setInterval(pollJP, 1500);

// ---------------------------------------------------------------- săn JP (quay thật)
let huntInit = false;
async function loadHunt() {
  const s = await api("/api/settings"); if (!s || s.error) return;
  $("#hAcc").value = s.jp_hunt_acc || ""; $("#hStart").value = s.jp_hunt_start; $("#hBudget").value = s.jp_hunt_budget;
  $("#hReserve").value = s.jp_hunt_reserve; $("#hDelay").value = s.jp_hunt_delay; $("#hMax").value = s.jp_hunt_max_spins;
  $("#hBtn").value = s.jp_hunt_btn || ""; $("#hFree").checked = !!s.jp_hunt_free; $("#hLive").checked = !!s.jp_hunt_live;
}
async function saveHunt() {
  const live = $("#hLive").checked;
  if (live && !confirm("Bật QUAY THẬT: app sẽ tự bấm nút quay và tiêu FC thật (tối đa " + $("#hBudget").value + " FC mỗi phiên). Kỳ vọng thường là lỗ. Chắc chắn bật?")) { $("#hLive").checked = false; return false; }
  const r = await api("/api/settings", { jp_hunt_acc: $("#hAcc").value.trim(), jp_hunt_start: +$("#hStart").value, jp_hunt_budget: +$("#hBudget").value,
    jp_hunt_reserve: +$("#hReserve").value, jp_hunt_delay: +$("#hDelay").value, jp_hunt_max_spins: +$("#hMax").value,
    jp_hunt_btn: $("#hBtn").value.trim(), jp_hunt_free: $("#hFree").checked, jp_hunt_live: $("#hLive").checked });
  return true;
}
$("#hSave").addEventListener("click", async () => { if (await saveHunt()) toast("Đã lưu cài đặt săn JP."); });
$("#hStartBtn").addEventListener("click", async () => {
  if (!(await saveHunt())) return;
  const r = await api("/api/hunt/start", {}); toast(r.ok ? (r.live ? "Đang săn (QUAY THẬT)" : "Đang săn ở chế độ thử nghiệm") : (r.error || "Lỗi"), !r.ok);
  pollHunt();
});
$("#hStopBtn").addEventListener("click", async () => { await api("/api/hunt/stop", {}); toast("Đang dừng..."); });
async function pollHunt() {
  if (!$("#tab-event").classList.contains("active")) return;
  if (!huntInit) { huntInit = true; loadHunt(); }
  const r = await api("/api/hunt/get".replace("get", "state")); if (!r || r.error) return;
  $("#hStartBtn").classList.toggle("hidden", !!r.running); $("#hStopBtn").classList.toggle("hidden", !r.running);
  const st = r.state || {};
  $("#hStat").textContent = r.running ? `${st.phase || "đang chạy"} · lượt ${st.spins || 0} · đã dùng ${st.spent || 0} FC · FC còn ${st.fc != null ? st.fc : "?"}` : (st.phase ? `Kết thúc: ${st.phase} · ${st.spins || 0} lượt · dùng ${st.spent || 0} FC` : "");
  $("#hLog").textContent = (r.log || []).join("\n") + (r.err ? "\nLỗi: " + r.err : "");
}
setInterval(pollHunt, 1500);

// ---------------------------------------------------------------- màn hình chào lần đầu
(async function welcome() {
  const s = await api("/api/settings"); if (!s || s.error || s.welcomed) return;
  $("#welcome").classList.remove("hidden");
  $("#welAgree").addEventListener("change", (e) => ($("#welOk").disabled = !e.target.checked));
  $("#welOk").addEventListener("click", async () => { await api("/api/settings", { welcomed: true }); $("#welcome").classList.add("hidden"); showTab("settings"); });
})();

// ---------------------------------------------------------------- lấy sso_key (bằng trình duyệt thường của bạn)
async function getSso(user) {
  const r = await api("/api/sso/open", {});
  if (!r.ok) return toast(r.error || "Lỗi", true);
  alert("Đã mở account.garena.com trong trình duyệt của bạn.\n\n1) Tự đăng nhập acc " + (user || "") + " ở đó (làm xác minh nếu có).\n2) Dùng tiện ích mà agios hướng dẫn (link 'Cài tiện ích này' trong khung đăng nhập sso_key của agios) để chép giá trị sso_key.\n3) Dán vào ô sso_key của acc này rồi bấm 'Lưu danh sách'.\n\nApp không tự đăng nhập bước này vì Garena chặn trình duyệt tự động.");
}

// ---------------------------------------------------------------- bình chọn Gala
let galaBuilt = "";
function galaChoices() { return [...document.querySelectorAll("#gGroups select")].map((x) => x.value); }
async function pollGala() {
  if (!$("#tab-event").classList.contains("active")) return;
  const r = await api("/api/gala/state"); if (!r || r.error) return;
  $("#gStop").classList.toggle("hidden", !r.running);
  ["gScan", "gVoteAll", "gVoteSel"].forEach((id) => ($("#" + id).disabled = !!r.running));
  const key = JSON.stringify(r.groups) + JSON.stringify(r.choices);
  if (key !== galaBuilt && !r.running) {
    galaBuilt = key;
    const gs = r.groups.slice(0, 10);
    $("#gGroups").replaceChildren(...gs.map((g, i) => {
      const sel = h("select", {}, ...g.names.map((n) => h("option", { value: n }, n)));
      const want = (r.choices || [])[i]; if (want && g.names.includes(want)) sel.value = want;
      return h("div", { class: "field" }, h("label", {}, `${i + 1}. ${g.title || "Hạng mục " + (i + 1)}`), sel);
    }));
  }
  $("#gLog").textContent = (r.log || []).join("\n");
  const ok = Object.values(r.results || {}).filter((x) => x.status === "xong").length, bad = Object.values(r.results || {}).filter((x) => x.status !== "xong").length;
  $("#gRes").textContent = Object.keys(r.results || {}).length ? `Đã bình chọn: ${ok} acc xong, ${bad} lỗi.` : "";
}
$("#gScan").addEventListener("click", async () => { const r = await api("/api/gala/scan", { user: $("#gUser").value.trim() }); toast(r.ok ? "Đang tải danh sách..." : r.error, !r.ok); pollGala(); });
$("#gSave").addEventListener("click", async () => { await api("/api/gala/choices", { choices: galaChoices() }); toast("Đã lưu lựa chọn."); });
async function galaVote(users) {
  if (galaChoices().length) await api("/api/gala/choices", { choices: galaChoices() });
  const r = await api("/api/gala/vote", { users }); toast(r.ok ? `Đang bình chọn cho ${r.total} acc...` : r.error, !r.ok); pollGala();
}
$("#gVoteAll").addEventListener("click", () => { if (confirm("Bình chọn bằng TẤT CẢ acc đang bật?")) galaVote([]); });
$("#gVoteSel").addEventListener("click", () => { if (!SELECTED.size) return toast("Chưa tick acc nào ở tab Theo dõi.", true); galaVote([...SELECTED]); });
$("#gStop").addEventListener("click", async () => { await api("/api/gala/stop", {}); toast("Đang dừng..."); });
setInterval(pollGala, 1500);
