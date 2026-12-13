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
  if (name === "settings") loadSettings();
}
$$("#nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- tài khoản
let accounts = [];     // bản lưu trên máy
let accRows = [];      // bản đang sửa trong bảng

async function loadAccounts() {
  accounts = (await api("/api/accounts")) || [];
  if (!Array.isArray(accounts)) accounts = [];
  accRows = accounts.map((a) => ({ user: a.user, pass: "", c2: "", group: a.group, enabled: a.enabled, has_pass: a.has_pass, has_c2: a.has_c2 }));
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
  const res = await api("/api/accounts/save", { accounts: accRows.map((r) => ({ user: r.user, pass: r.pass, c2: r.c2, group: r.group, enabled: r.enabled })) });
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

  // bảng tình trạng
  const tb = $("#liveTbl tbody");
  tb.replaceChildren(...accounts.map((a) => {
    const live = s.live && s.live[a.user];
    const today = s.today && s.today[a.user];
    const st = live ? live.status : (today ? today.status : "");
    const note = live ? live.note : (today ? today.note : "");
    return h("tr", {}, h("td", {}, a.user), h("td", {}, a.group), h("td", {}, chip(st)), h("td", { class: "small" }, note));
  }));

  // cập nhật
  const u = s.update, ban = $("#updateBanner");
  if (u && u.available && !u.error) {
    ban.textContent = `Có bản mới ${u.latest} — bấm để cập nhật`;
    ban.classList.remove("hidden");
  } else ban.classList.add("hidden");
  $("#applyUpd").classList.toggle("hidden", !(u && u.available && !u.error));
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
const TEXT_KEYS = ["agios_user", "update_repo", "discord_user_id"];
const NUM_KEYS = ["matches_min", "matches_max", "minutes_per_match", "garena_switch_seconds"];
const BOOL_KEYS = ["headless", "auto_check_updates", "discord_enabled"];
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
}

$("#saveSet").addEventListener("click", async () => {
  const body = { browser: $("#s_browser").value, discord_mode: $("#s_discord_mode").value };
  TEXT_KEYS.forEach((k) => (body[k] = $("#s_" + k).value));
  NUM_KEYS.forEach((k) => (body[k] = parseInt($("#s_" + k).value, 10) || 0));
  BOOL_KEYS.forEach((k) => (body[k] = $("#s_" + k).checked));
  SECRET_KEYS.forEach((k) => (body[k] = $("#s_" + k).value));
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
  await $("#saveSet").click();
  $("#updMsg").textContent = "Đang kiểm tra...";
  setTimeout(async () => {
    const r = await api("/api/update/check", {});
    const u = r.update || {};
    $("#updMsg").textContent = u.error ? u.error : (u.available ? `Có bản mới ${u.latest} (đang dùng ${u.current}).` : `Đang dùng bản mới nhất (${u.current}).`);
    poll();
  }, 400);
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
