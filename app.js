"use strict";
const tg = window.Telegram.WebApp; tg.ready(); tg.expand();
const $ = s => document.querySelector(s), view = $("#view");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let ME = null, stack = [], poll = null, toastT;

const toast = m => { const t = $("#toast"); t.textContent = m; t.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 2200); tg.HapticFeedback?.impactOccurred("light"); };
async function api(path, body) {
  const r = await fetch("/api/" + path, { method: body ? "POST" : "GET", headers: { "Content-Type": "application/json", Authorization: "tma " + tg.initData }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { if (j.detail === "JOIN_REQUIRED") throw { gate: true }; throw new Error(typeof j.detail === "string" ? j.detail : "Something went wrong. Try again."); }
  return j;
}
const setChip = () => { $("#chip").textContent = ME ? ME.balance.toFixed(2) + " TK" : ""; };
const go = (name, p = {}) => { stack.push({ name, p }); show(); };
const back = () => { if (stack.length > 1) { stack.pop(); show(); } };
$("#back").onclick = back; tg.BackButton.onClick(back);

const row = (icon, title, sub, attrs, extra = "") => `<button class="row" ${attrs}><span>${icon}</span><span class="grow">${esc(title)}${sub ? `<small>${esc(sub)}</small>` : ""}</span>${extra}</button>`;
const field = (id, ph, label, attrs, val = "") => `<div class="field"><input id="${id}" placeholder="${esc(ph)}" value="${esc(val)}" autocomplete="off"><button class="btn sm" ${attrs} data-in="${id}">${label}</button></div>`;
const refresh = `<button class="btn ghost" data-retry style="width:100%;margin-top:12px">Refresh</button>`;
const empty = m => `<div class="empty">${esc(m)}</div>`;
const goAttr = (n, p) => `data-go="${n}" data-p="${esc(JSON.stringify(p || {}))}"`;

async function show() {
  clearInterval(poll);
  const { name, p } = stack[stack.length - 1];
  $("#back").hidden = stack.length < 2; stack.length > 1 ? tg.BackButton.show() : tg.BackButton.hide();
  view.innerHTML = '<div class="skel"></div><div class="skel"></div><div class="skel"></div>';
  try {
    const s = await SCREENS[name](p);
    $("#title").textContent = s.title; setChip();
    view.innerHTML = `<div class="page">${s.html}</div>`; s.bind && s.bind();
  } catch (e) {
    if (e.gate) return gate();
    view.innerHTML = `<div class="empty">${esc(e.message)}</div><button class="btn ghost" data-retry style="width:100%">Retry</button>`;
  }
}

view.addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return; const d = b.dataset;
  if (d.go) return go(d.go, d.p ? JSON.parse(d.p) : {});
  if (d.retry !== undefined) return show();
  if (d.copy) { try { await navigator.clipboard.writeText(d.copy); } catch { } return toast("Copied"); }
  if (d.link) return /t\.me/.test(d.link) ? tg.openTelegramLink(d.link) : tg.openLink(d.link);
  if (d.toast) return toast(d.toast);
  if (d.op) {
    const v = d.in ? $("#" + d.in).value : (d.v || "");
    if (d.confirm && !confirm(d.confirm)) return;
    b.disabled = true;
    try { await api("admin/act", { op: d.op, k: d.k || "", v }); toast("Saved"); show(); } catch (err) { toast(err.message); b.disabled = false; }
  }
});

function gate() {
  $("#title").textContent = "Access required"; $("#back").hidden = true; tg.BackButton.hide();
  view.innerHTML = `<div class="page"><div class="hero"><b>Join to continue</b><small>Join all channels below, then tap Verify.</small></div><div class="list">${(ME?.channels || []).map(c => row("🔗", "Join " + c.title, "", `data-link="${esc(c.url)}"`)).join("")}</div><button class="btn good" id="verify" style="width:100%;margin-top:14px">Verify</button></div>`;
  $("#verify").onclick = async () => { ME = await api("me"); if (ME.joined) { stack = [{ name: "home", p: {} }]; show(); } else toast("You haven't joined all channels!"); };
}

const SCREENS = {
  async home() {
    ME = await api("me");
    if (!ME.joined) throw { gate: true };
    const t = (icon, n, to, cls = "") => `<button class="tile ${cls}" data-go="${to}"><span>${icon}</span><b>${n}</b></button>`;
    return { title: "Galaxy BOT", html: `<div class="hero"><small>Hi ${esc(ME.name)}</small><b>${ME.balance.toFixed(2)} BDT</b><small>${ME.otps} OTPs received · ${ME.invites} invites</small></div>
      <div class="grid">${t("📱", "GET NUMBER", "services")}${t("📈", "LIVE TRAFFIC", "traffic")}${t("👥", "INVITE FRIEND", "invite")}${t("💰", "WALLET", "wallet")}${t("🏆", "LEADERBOARD", "leaderboard")}${ME.is_admin ? t("👑", "OWNER PANEL", "admin", "wide") : ""}</div>` };
  },
  async services() {
    const l = await api("services");
    return { title: "Select app", html: l.length ? `<div class="list">${l.map(s => row(s.emoji, s.sid, "", goAttr("countries", { sid: s.sid }))).join("")}</div>${refresh}` : empty("Loading services, please try again in a few seconds...") + refresh };
  },
  async countries({ sid }) {
    const l = await api("countries?sid=" + encodeURIComponent(sid));
    return { title: sid + " · Country", html: `<div class="list">${l.map(c => row(c.name.split(" ")[0], c.name.split(" ").slice(1).join(" ") + ` (+${c.code})`, "", goAttr("number", { sid, code: c.code }), `<b class="pill good">${c.reward} TK</b>`)).join("")}</div>` };
  },
  async number({ sid, code }) {
    const r = await api("number", { sid, code });
    return { title: r.service, html: `<p class="muted">${esc(r.emoji)} ${esc(r.service)} ➜ ${esc(r.country)}. Use a number below — your OTP appears here and in the bot chat.</p>
      ${r.numbers.map(n => `<div class="num"><span class="mono">${esc(n.number)}</span><button class="btn sm" data-copy="${esc(n.number)}">Copy</button></div>`).join("")}
      <div class="grid"><button class="btn bad" data-retry>Change Number</button>${r.otp_link ? `<button class="btn good" data-link="${esc(r.otp_link)}">OTP Group</button>` : ""}</div>
      <h2>Received OTPs</h2><div id="inbox" class="list"></div>`,
      bind() {
        const draw = async () => { try { const l = await api("inbox"); $("#inbox").innerHTML = l.length ? l.map(o => row(APP(o.service), o.code, `+${o.number.replace(/^\+/, "")} · +${o.reward.toFixed(2)} TK`, `data-copy="${esc(o.code)}"`)).join("") : empty("Waiting for OTP…"); } catch { } };
        draw(); poll = setInterval(draw, 5000);
      } };
  },
  async traffic() {
    const l = await api("traffic");
    return { title: "Live traffic", html: (l.length ? `<div class="list">${l.map(t => row(t.emoji, t.sid, "", "", `<b>🔥 ${t.count} OTP</b>`)).join("")}</div>` : empty("No traffic data available.")) + refresh };
  },
  async invite() {
    const i = await api("invite");
    return { title: "Referral program", html: `<div class="hero"><small>Per invite</small><b>${i.reward} TK</b><small>Total invites: ${i.invites}</small></div><h2>Your invite link</h2><div class="num"><span class="mono" style="word-break:break-all;font-size:13px">${esc(i.link)}</span></div>
      <div class="grid"><button class="btn" data-copy="${esc(i.link)}">Copy link</button><button class="btn good" data-link="https://t.me/share/url?url=${encodeURIComponent(i.link)}">Share</button></div>` };
  },
  async wallet() {
    ME = await api("me");
    return { title: "Your wallet", html: `<div class="hero"><small>${esc(ME.name)} · ID ${ME.id}</small><b>${ME.balance.toFixed(2)} BDT</b><small>Minimum withdraw ${ME.min_withdraw} BDT</small></div><h2>Withdrawal methods</h2>
      <div class="list">${ME.w_methods.length ? ME.w_methods.map(m => row("💳", m, "", ME.balance < ME.min_withdraw ? `data-toast="Minimum withdraw is ${ME.min_withdraw} BDT. You have ${ME.balance.toFixed(2)} BDT."` : goAttr("withdraw", { method: m }))).join("") : empty("No withdrawal methods available.")}</div>` };
  },
  async withdraw({ method }) {
    return { title: "Withdraw via " + method, html: `<p class="muted">Balance: ${ME.balance.toFixed(2)} BDT</p><div class="field"><input id="amt" inputmode="decimal" placeholder="Amount (min ${ME.min_withdraw})"></div><div class="field"><input id="acc" inputmode="tel" placeholder="Your ${esc(method)} account number"></div><button class="btn good" id="go" style="width:100%">Request withdrawal</button>`,
      bind() { $("#go").onclick = async () => { const amount = parseFloat($("#amt").value), account = $("#acc").value; if (!(amount > 0)) return toast("Invalid amount. Send numbers only."); $("#go").disabled = true;
        try { const r = await api("withdraw", { method, amount, account }); ME.balance = r.balance; toast("Withdrawal requested"); tg.HapticFeedback?.notificationOccurred("success"); back(); } catch (e) { toast(e.message); $("#go").disabled = false; } }; } };
  },
  async leaderboard() {
    const l = await api("leaderboard"); const m = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"];
    return { title: "Top 5 today", html: (l.length ? `<div class="list">${l.map((u, i) => row(m[i], u.name, "", "", `<b>${u.otps} OTP</b>`)).join("")}</div>` : empty("No OTPs received today.")) + refresh };
  },

  // ---- Owner panel (every call is re-checked on the server) ----
  async admin() {
    const o = await api("admin/overview"); const r = (i, n, to, sub = "") => row(i, n, sub, `data-go="${to}"`);
    return { title: "Owner panel", html: `<div class="grid"><div class="num"><span>👤 Users</span><b>${o.users}</b></div><div class="num"><span>📱 Today</span><b>${o.numbers}</b></div><div class="num"><span>💬 OTP</span><b>${o.otps}</b></div><div class="num"><span>💳 Pending</span><b>${o.pending}</b></div></div>
      <div class="list">${r("🔑", "VOLTX SETTINGS", "a_voltx")}${r("📣", "BROADCAST", "a_bc")}${r("🔗", "FORCE JOIN", "a_fj")}${r("🛡", "OTP GROUP", "a_otpg")}${r("👥", "USER CONTROL", "a_users")}${r("⚙️", "DXA CONTROL", "a_dxa")}${r("💸", "WITHDRAWALS", "a_wd", o.pending + " pending")}${row("🗄", o.db, "", `data-toast="Current DB: SQLITE"`)}</div>` };
  },
  async a_voltx() {
    const s = await api("admin/state");
    return { title: "Voltx keys", html: `<button class="row" data-op="toggle_voltx"><span>${s.voltx_auto ? "✅" : "❌"}</span><span class="grow">VOLTX AUTO: ${s.voltx_auto ? "ON" : "OFF"}</span></button><h2>API keys</h2><div class="list">${s.voltx_keys.map((k, i) => row("🔑", k, "", `data-op="del_key" data-k="${i}" data-confirm="Delete this key?"`, `<span class="pill bad">Delete</span>`)).join("")}</div>${field("nk", "New Voltx API key", "Add key", 'data-op="add_key"')}` };
  },
  async a_bc() {
    return { title: "Broadcast", html: `<p class="muted">Sends a text message (HTML allowed) to every user. Photo, video and audio broadcasts from the old bot are not supported here.</p>${field("bc", "Message to all users", "Send", 'data-op="broadcast" data-confirm="Send this message to ALL users?"')}` };
  },
  async a_fj() {
    const s = await api("admin/state");
    return { title: "Force join", html: `<button class="row" data-op="toggle_fj"><span>${s.fj_on ? "✅" : "❌"}</span><span class="grow">STATUS: ${s.fj_on ? "ON" : "OFF"}</span></button><h2>Channels</h2><div class="list">${s.fj_channels.map((c, i) => row("📣", c.username || c.title, "", `data-op="del_fj" data-k="${i}"`, `<span class="pill bad">Delete</span>`)).join("") || empty("No channels yet.")}</div>${field("fj", "@channel or t.me link (bot must be admin)", "Add channel", 'data-op="add_fj"')}` };
  },
  async a_otpg() {
    const s = await api("admin/state");
    return { title: "OTP group", html: `<p class="muted">Forward group: <b>${esc(s.otp_groups[0] || "Not set")}</b></p>${field("og", "Group @username or chat ID (bot must be admin)", "Set group", 'data-op="set_otpg"')}${s.otp_groups.length ? `<button class="btn bad sm" data-op="clear_otpg">Delete group</button>` : ""}
      <h2>OTP button link</h2>${field("ol", "https://t.me/...", "Save", 'data-op="set" data-k="otp_link"', s.otp_link)}<h2>Main channel link</h2>${field("mc", "https://t.me/...", "Save", 'data-op="set" data-k="main_channel_link"', s.main_channel_link)}` };
  },
  async a_users() {
    return { title: "User control", html: `<div class="field"><input id="uid" inputmode="numeric" placeholder="Telegram user ID"><button class="btn sm" id="find">View profile</button></div><div id="res"></div>`,
      bind() {
        const load = async () => { try { const u = await api("admin/user/" + parseInt($("#uid").value, 10));
          $("#res").innerHTML = `<div class="num"><span>${esc(u.first_name)}<small class="muted"> · ${u.user_id}</small></span><b>${u.balance.toFixed(2)} BDT</b></div><p class="muted">Invites ${u.total_invites} · OTPs ${u.total_otps}</p><div class="field"><input id="amt" inputmode="decimal" placeholder="Add 50 or subtract -10"><button class="btn good sm" id="bal">Update balance</button></div>`;
          $("#bal").onclick = async () => { try { await api("admin/act", { op: "balance", k: String(u.user_id), v: $("#amt").value }); toast("Balance updated"); load(); } catch (e) { toast(e.message); } };
        } catch (e) { $("#res").innerHTML = empty(e.message); } };
        $("#find").onclick = load; } };
  },
  async a_dxa() {
    const s = await api("admin/state"); const f = (l, k, id) => `<h2>${l}</h2>` + field(id, l, "Save", `data-op="set" data-k="${k}"`, s[k]);
    return { title: "DXA control", html: f("Min withdraw", "min_withdraw", "d1") + f("Refer reward", "refer_reward", "d2") + f("Cooldown (seconds)", "cooldown", "d3") + f("Numbers per request", "num_req", "d4") + `<h2>Withdraw group</h2>${field("wg", "Group @username or chat ID", "Save", 'data-op="set" data-k="w_group"', s.w_group)}<div class="list" style="margin-top:12px">${row("💰", "OTP CONTROL", "", 'data-go="a_otpc"')}${row("💳", "W. METHODS", "", 'data-go="a_wm"')}</div>` };
  },
  async a_otpc() {
    const s = await api("admin/state");
    return { title: "OTP rewards", html: `<h2>Default rate</h2>${field("dr", "Default rate", "Save", 'data-op="set" data-k="otp_default_rate"', s.otp_default_rate)}<h2>Service rate</h2>${field("sr", "ServiceName - Rate (e.g. Telegram - 2.5)", "Set", 'data-op="set_rate"')}<div class="list">${Object.entries(s.otp_service_rates).map(([n, r]) => row("💰", n + " (" + r + ")", "", `data-op="del_rate" data-k="${esc(n)}"`, `<span class="pill bad">Delete</span>`)).join("")}</div>` };
  },
  async a_wm() {
    const s = await api("admin/state");
    return { title: "Withdraw methods", html: `<div class="list">${s.w_methods.map((m, i) => row("💳", m, "", `data-op="del_wm" data-k="${i}"`, `<span class="pill bad">Delete</span>`)).join("")}</div>${field("wm", "New method (e.g. bKash)", "Add method", 'data-op="add_wm"')}` };
  },
  async a_wd() {
    const l = await api("admin/withdrawals");
    return { title: "Withdrawals", html: l.length ? l.map(w => `<div class="num" style="flex-direction:column;align-items:stretch"><div style="display:flex;justify-content:space-between"><b>${w.amount.toFixed(2)} BDT · ${esc(w.method)}</b><span class="pill ${w.status === "approved" ? "good" : w.status === "rejected" ? "bad" : ""}">${w.status}</span></div><small class="muted">${esc(w.name)} · ${w.user_id}<br>${esc(w.account)}</small>${w.status === "pending" ? `<div class="grid" style="margin-top:8px"><button class="btn good sm" data-op="resolve" data-k="${w.id}" data-v="approve">Approve</button><button class="btn bad sm" data-op="resolve" data-k="${w.id}" data-v="reject">Reject</button></div>` : ""}</div>`).join("") : empty("No withdrawal requests yet.") };
  },
};
const APP = s => ({ Facebook: "📘", WhatsApp: "💬", Telegram: "✈️", Instagram: "📸", Google: "🔍", Microsoft: "🪟", TikTok: "🎵", Bkash: "🏦", Binance: "💱", Snapchat: "👻", Uber: "🚗", Discord: "🎬", Amazon: "🌟", Viber: "💜", Twitter: "🐦", Netflix: "🎥", Spotify: "🎵", Foodpanda: "🐼", Pathao: "🛵", ChatGPT: "🤖", Imo: "💭" }[s] || "📶");

(async () => {
  try {
    ME = await api("me");
    const a = new URLSearchParams(location.search).get("alloc");
    stack = [{ name: "home", p: {} }];
    if (ME.joined && a && /^\d+_/.test(a)) { const [code, sid] = [a.split("_")[0], a.split("_").slice(1).join("_")]; stack.push({ name: "number", p: { sid, code } }); }
    ME.joined ? show() : gate();
  } catch (e) { view.innerHTML = `<div class="empty">Open this app from Telegram.<br><small>${esc(e.message)}</small></div>`; }
})();
