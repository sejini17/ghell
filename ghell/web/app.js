// 궬 데스크톱: 창 관리자 + 앱 4개(궬, 시스템, 실행 기록, 도구). 빌드 단계 없는 바닐라 JS.
"use strict";

const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("ghell-token") || "";
if (TOKEN) { sessionStorage.setItem("ghell-token", TOKEN); history.replaceState(null, "", location.pathname); }

const $ = (s, el = document) => el.querySelector(s);
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null) el.append(k.nodeType ? k : document.createTextNode(k));
  return el;
};
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

let ADMIN = sessionStorage.getItem("ghell-admin") || "";
async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { ...(TOKEN ? { "X-Ghell-Token": TOKEN } : {}), ...(ADMIN ? { "X-Ghell-Admin": ADMIN } : {}), ...(opts.headers || {}) } });
  if (r.status === 403) throw new Error("접속 권한이 없습니다.");
  return r;
}
const getJSON = async (p) => (await api(p)).json();
const postJSON = (p, body) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const RISK_KO = { read: "조회", change: "변경", privileged: "관리자 권한", destructive: "되돌리기 어려움", network: "네트워크", unknown: "미분류" };

// ---------- 아주 작은 마크다운 렌더러(답변용) ----------
function md(src) {
  const lines = esc(src).split("\n");
  const out = [];
  let i = 0;
  const inline = (s) => s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      const buf = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) buf.push(lines[i]);
      i++;
      out.push(`<pre><code>${buf.join("\n")}</code></pre>`);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
      let t = "<table><thead><tr>" + cells(l).map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>";
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) t += "<tr>" + cells(lines[i]).map((c) => `<td>${c}</td>`).join("") + "</tr>";
      out.push(t + "</tbody></table>");
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
      const ordered = /^\s*\d+\./.test(l);
      const items = [];
      for (; i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i]); i++) items.push(`<li>${inline(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""))}</li>`);
      out.push(`<${ordered ? "ol" : "ul"}>${items.join("")}</${ordered ? "ol" : "ul"}>`);
      continue;
    }
    if (/^#{1,6}\s/.test(l)) { out.push(`<p><strong>${inline(l.replace(/^#+\s/, ""))}</strong></p>`); i++; continue; }
    if (!l.trim()) { i++; continue; }
    const para = [];
    for (; i < lines.length && lines[i].trim() && !/^(```|\s*[-*]\s|\s*\d+\.\s|#{1,6}\s|\s*\|)/.test(lines[i]); i++) para.push(inline(lines[i]));
    if (!para.length) { para.push(inline(lines[i])); i++; }
    out.push(`<p>${para.join("<br>")}</p>`);
  }
  return out.join("");
}

// ---------- 창 관리자 ----------
const APPS = {
  chat: { title: "궬", icon: "i-shell", w: 640, h: 560, make: makeChat },
  system: { title: "시스템", icon: "i-gauge", w: 520, h: 520, make: makeSystem },
  log: { title: "실행 기록", icon: "i-scroll", w: 760, h: 480, make: makeLog },
  tools: { title: "도구", icon: "i-tools", w: 680, h: 520, make: makeTools },
  admin: { title: "관리자", icon: "i-term", w: 820, h: 640, make: makeAdmin },
};
const wins = {};
let z = 10;

function renderShelf() {
  const bar = $("#shelf-apps");
  bar.replaceChildren(...Object.entries(APPS).map(([id, app]) => {
    const w = wins[id];
    return h("button", {
      class: `shelf-app${w ? " open" : ""}${w && w.el.classList.contains("focused") && !w.el.hidden ? " active" : ""}`,
      "aria-label": app.title, title: app.title,
      onclick: () => (w && !w.el.hidden && w.el.classList.contains("focused") ? minimize(id) : openApp(id)),
    }, svgUse(app.icon));
  }));
}
function svgUse(id) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  const u = document.createElementNS("http://www.w3.org/2000/svg", "use");
  u.setAttribute("href", "#" + id);
  s.append(u);
  return s;
}
function focus(id) {
  for (const w of Object.values(wins)) w.el.classList.remove("focused");
  const w = wins[id];
  w.el.hidden = false;
  w.el.classList.add("focused");
  w.el.style.zIndex = ++z;
  renderShelf();
  scheduleSaveLayout();
}
function minimize(id) { wins[id].el.hidden = true; wins[id].el.classList.remove("focused"); renderShelf(); scheduleSaveLayout(); }
function closeWin(id) { wins[id].onclose?.(); wins[id].el.remove(); delete wins[id]; renderShelf(); scheduleSaveLayout(); }

// 창 배치(열린 창, 위치·크기, 최소화 여부)를 기억해서, 탭을 닫았다 다시 열어도
// (컴퓨터나 서버는 그대로인데) 창이 사라지지 않게 한다. 서버가 다시 켜진 뒤에도
// 대화 내용은 세션별 실행 기록에서 복원한다(아래 makeChat의 restoreKey 참고).
const LAYOUT_KEY = "ghell-layout";
let layoutTimer = null;
function scheduleSaveLayout() { clearTimeout(layoutTimer); layoutTimer = setTimeout(saveLayout, 200); }
function saveLayout() {
  const data = { wins: {}, focused: null };
  for (const [id, w] of Object.entries(wins)) {
    data.wins[id] = {
      left: w.el.style.left, top: w.el.style.top, width: w.el.style.width, height: w.el.style.height,
      max: w.el.classList.contains("max"), hidden: w.el.hidden,
    };
    if (w.el.classList.contains("focused")) data.focused = id;
  }
  store.set(LAYOUT_KEY, data);
}
function restoreLayout() {
  const data = store.get(LAYOUT_KEY, null);
  if (!data || !data.wins) return false;
  let any = false;
  for (const [id, info] of Object.entries(data.wins)) {
    if (!APPS[id]) continue;
    openApp(id);
    const w = wins[id];
    if (!w) continue;
    if (info.left) w.el.style.left = info.left;
    if (info.top) w.el.style.top = info.top;
    if (info.width) w.el.style.width = info.width;
    if (info.height) w.el.style.height = info.height;
    if (info.max) w.el.classList.add("max");
    if (info.hidden) minimize(id);
    any = true;
  }
  if (data.focused && wins[data.focused] && !wins[data.focused].el.hidden) focus(data.focused);
  renderShelf();
  return any;
}
addEventListener("beforeunload", saveLayout);
addEventListener("pagehide", saveLayout);

function openApp(id, arg) {
  closeLauncher();
  if (wins[id]) { focus(id); wins[id].onopen?.(arg); return wins[id]; }
  const app = APPS[id];
  const el = $("#t-window").content.firstElementChild.cloneNode(true);
  $(".win-title", el).textContent = app.title;
  $(".win-icon use", el).setAttribute("href", "#" + app.icon);
  el.setAttribute("aria-label", app.title);
  const n = Object.keys(wins).length;
  const W = Math.min(app.w, innerWidth - 24), H = Math.min(app.h, innerHeight - 90);
  el.style.width = W + "px";
  el.style.height = H + "px";
  el.style.left = Math.max(12, (innerWidth - W) / 2 - 120 + n * 36) + "px";
  el.style.top = Math.max(12, (innerHeight - 56 - H) / 2 - 40 + n * 30) + "px";
  $("#windows").append(el);
  const w = { el, body: $(".win-body", el) };
  wins[id] = w;
  Object.assign(w, app.make(w.body, arg) || {});
  el.addEventListener("pointerdown", () => focus(id));
  $(".win-ctl", el).addEventListener("click", (e) => {
    const act = e.target.closest("button")?.dataset.act;
    if (act === "min") minimize(id);
    if (act === "max") { el.classList.toggle("max"); scheduleSaveLayout(); }
    if (act === "close") closeWin(id);
  });
  drag(el, $(".win-bar", el));
  new ResizeObserver(scheduleSaveLayout).observe(el);
  focus(id);
  return w;
}
function drag(el, handle) {
  handle.addEventListener("dblclick", (e) => { if (!e.target.closest("button")) { el.classList.toggle("max"); scheduleSaveLayout(); } });
  handle.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button") || el.classList.contains("max")) return;
    const sx = e.clientX - el.offsetLeft, sy = e.clientY - el.offsetTop;
    handle.setPointerCapture(e.pointerId);
    const move = (ev) => {
      el.style.left = Math.min(innerWidth - 80, Math.max(-el.offsetWidth + 80, ev.clientX - sx)) + "px";
      el.style.top = Math.min(innerHeight - 100, Math.max(0, ev.clientY - sy)) + "px";
    };
    const up = () => { handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up); scheduleSaveLayout(); };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
  });
}

// ---------- 음성 ----------
let voiceOut = store.get("ghell-voice-out", false);
function renderVoiceToggle() { $("#tray-voice").setAttribute("aria-pressed", String(voiceOut)); $("#tray-voice").title = voiceOut ? "답을 소리로 읽는 중" : "답을 소리로 듣기"; }
$("#tray-voice").addEventListener("click", () => { voiceOut = !voiceOut; store.set("ghell-voice-out", voiceOut); renderVoiceToggle(); });

let audio = null;
async function speak(text) {
  try {
    audio?.pause();
    const r = await postJSON("/api/tts", { text });
    if (r.status !== 200) return;
    audio = new Audio(URL.createObjectURL(await r.blob()));
    audio.play();
  } catch (e) { console.warn(e); }
}

const rec = { mr: null, btn: null, chunks: [] };
async function toggleMic(btn) {
  if (rec.mr) { rec.mr.stop(); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) { toast("마이크를 쓸 수 없습니다. 브라우저 마이크 권한을 확인하세요."); return; }
  audio?.pause();
  rec.chunks = [];
  rec.btn = btn;
  rec.mr = new MediaRecorder(stream);
  rec.mr.ondataavailable = (e) => e.data.size && rec.chunks.push(e.data);
  rec.mr.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    document.querySelectorAll(".mic").forEach((b) => { b.classList.remove("listening"); b.classList.add("busy"); });
    const blob = new Blob(rec.chunks, { type: rec.mr.mimeType });
    rec.mr = null;
    try {
      const r = await api("/api/stt", { method: "POST", body: blob });
      const d = await r.json();
      if (d.error) throw new Error(d.error);
      if (!d.text) toast("말소리를 알아듣지 못했습니다. 조금 더 크게 다시 말해 보세요.");
      else openApp("chat").ask(d.text, { voice: true, via: "말" });
    } catch (e) { toast(e.message); }
    document.querySelectorAll(".mic").forEach((b) => b.classList.remove("busy"));
  };
  rec.mr.start();
  document.querySelectorAll(".mic").forEach((b) => b.classList.add("listening"));
  btn.setAttribute("aria-label", "말하기 끝내기");
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-mic]"); if (b) toggleMic(b); });

function toast(msg) {
  const t = h("div", { class: "toast", role: "status" }, msg);
  Object.assign(t.style, { position: "fixed", left: "50%", bottom: "72px", transform: "translateX(-50%)", background: "#123341", color: "#E9E1EF", padding: "9px 16px", borderRadius: "18px", zIndex: 9999, fontSize: "14px", boxShadow: "0 8px 24px rgba(0,0,0,.3)" });
  document.body.append(t);
  setTimeout(() => t.remove(), 4200);
}

// 실행 기록(서버의 진실)에서 창 하나 분량의 대화를 복원한다. 질문(ask/admin_ask)마다 새 턴을 시작하고,
// 그 사이 궬의 도구 호출(sys_read 등)과 답(answer)을 묶는다. 로그는 오늘 것만 보관하므로 자정을 넘기면
// 그 전 대화는 복원되지 않는다.
function groupTurns(entries) {
  const turns = [];
  let cur = null;
  const STEP_ACTIONS = new Set(["sys_read", "sys_propose", "catalog_search", "catalog_describe", "ghell_patch"]);
  for (const r of entries) {
    if (r.actor === "user" && (r.action === "ask" || r.action === "admin_ask")) {
      cur = { question: r.question, steps: [], answer: null, error: null };
      turns.push(cur);
    } else if (!cur) {
      continue;
    } else if (r.actor === "agent" && STEP_ACTIONS.has(r.action)) {
      cur.steps.push({ name: r.action, input: { ...(r.args || {}), why: r.why } });
    } else if (r.actor === "agent" && r.action === "answer") {
      cur.answer = { text: r.answer, info: { duration_ms: r.duration_ms, total_cost_usd: r.total_cost_usd, cancelled: r.cancelled } };
    } else if (r.actor === "ghell" && r.action === "error") {
      cur.error = r.error;
    }
  }
  return turns;
}

// ---------- 앱: 궬(대화) ----------
function makeChat(body, _arg, opt = {}) {
  const admin = !!opt.admin;
  const restoreKey = admin ? "ghell-session-admin" : "ghell-session-chat";
  let session = null;
  let busy = false;
  const log = h("div", { class: "chat-log", "aria-live": "polite" });
  const suggestions = ["디스크 왜 찼어?", "부팅이 왜 느려?", "실패한 서비스 있어?", "메모리 제일 많이 쓰는 프로그램은?"];
  if (admin) suggestions.splice(0, 4, "궬 구조를 설명해 줘", "채팅창에서 할 수 있는 일을 늘리려면?", "실행 기록 창에 검색을 넣어 줘", "TODO.md에서 다음에 할 일은?");
  const empty = h("div", { class: "chat-empty" },
    h("p", {}, admin ? "궬 자체를 고치는 창입니다. 궬이 코드를 읽고 수정안을 내면, 변경 내역을 보고 적용할지 고르세요."
                     : "이 기기에 대해 물어보세요. 궬이 직접 조회해서 답합니다."),
    h("p", {}, admin ? "적용하면 문법 검사와 테스트가 바로 돌고, 저장하기 전까지는 언제든 되돌릴 수 있습니다."
                     : "설치나 설정 변경이 필요하면 먼저 제안하고, 승인하실 때만 실행합니다."),
    h("div", { class: "suggest" }, suggestions.map((s) => h("button", { class: "chip", onclick: () => ask(s) }, s))));
  log.append(empty);
  const ta = h("textarea", { rows: 1, placeholder: "궬에게 묻기 (/help 로 명령 보기)", "aria-label": "질문" });
  const send = h("button", { class: "btn", type: "submit" }, "묻기");
  const stop = h("button", { class: "btn danger", type: "button", hidden: true, onclick: () => cancel() }, "중단");
  const mic = h("button", { class: "mic", type: "button", "data-mic": "chat", "aria-label": "말로 묻기" }, svgUse("i-mic"));
  const thumbs = h("div", { class: "thumbs", hidden: true });
  const fileIn = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", multiple: true, hidden: true });
  const attBtn = h("button", { class: "att-btn", type: "button", "aria-label": "이미지 붙이기", title: "이미지 붙이기 (붙여넣기·끌어다 놓기도 됩니다)" }, "+");
  const cmdMenu = h("div", { class: "cmd-menu", hidden: true, role: "menu" });
  const cmdBtn = h("button", { class: "cmd-btn", type: "button", "aria-label": "명령 목록", title: "명령 목록" }, "/");
  const form = h("form", { class: "composer", onsubmit: (e) => { e.preventDefault(); ask(ta.value); } }, cmdMenu, fileIn, ta, attBtn, cmdBtn, mic, stop, send);
  // 입력 기록(↑/↓), 모델 선택, 이 화면에서 쓴 비용, 스크롤 따라가기
  const histKey = admin ? "ghell-hist-admin" : "ghell-hist-chat";
  const modelKey = admin ? "ghell-model-admin" : "ghell-model-chat";
  const effortKey = admin ? "ghell-effort-admin" : "ghell-effort-chat";
  let hist = store.get(histKey, []), hpos = -1, model = store.get(modelKey, ""), costSum = 0, follow = true;
  let effort = store.get(effortKey, ""), transcript = [], lastAnswer = "", queue = [], pics = [];  // transcript: 내보내기용 원문 질문·답
  log.addEventListener("scroll", () => { follow = log.scrollHeight - log.scrollTop - log.clientHeight < 60; });
  const stick = () => { if (follow) log.scrollTop = log.scrollHeight; };
  ta.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
    else if (e.key === "Escape" && busy) { e.preventDefault(); cancel(); }
    else if (e.key === "ArrowUp" && hist.length && (!ta.value || (hpos >= 0 && ta.selectionStart === 0))) {
      e.preventDefault(); hpos = Math.min(hpos + 1, hist.length - 1); ta.value = hist[hist.length - 1 - hpos];
    } else if (e.key === "ArrowDown" && hpos >= 0) {
      e.preventDefault(); hpos--; ta.value = hpos < 0 ? "" : hist[hist.length - 1 - hpos];
    }
  });
  ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = ta.scrollHeight + "px"; });
  const repoBar = admin ? opt.repoBar : null;
  const info = h("span", { class: "chat-info" });
  const bar = h("div", { class: "chat-bar" },
    h("button", { class: "btn ghost", type: "button", onclick: () => newChat() }, "새 대화"),
    h("button", { class: "btn ghost", type: "button", onclick: () => toggleList() }, "이전 대화"),
    h("span", { style: "flex:1" }), info);
  const listBox = h("div", { class: "chat-list", hidden: true });
  body.append(h("div", { class: "chat" }, bar, listBox, log, repoBar, thumbs, form));
  setTimeout(() => ta.focus(), 30);
  renderInfo();

  function renderInfo() {
    info.textContent = [model ? `모델 ${model}` : "", effort ? `강도 ${effort}` : "", costSum ? `$${costSum.toFixed(3)}` : ""].filter(Boolean).join(" · ");
  }
  function note(text) { empty.remove(); log.append(h("div", { class: "note-line" }, text)); stick(); }
  async function cancel() {
    if (!busy || !session) return;
    try { await postJSON("/api/cancel", { session }); } catch {}
  }
  function newChat() {
    if (busy) return note("답하는 중에는 새 대화를 시작할 수 없습니다. 먼저 중단하세요.");
    session = null; store.set(restoreKey, null); costSum = 0; follow = true; transcript = []; lastAnswer = "";
    log.replaceChildren(empty);
    listBox.hidden = true; renderInfo(); ta.focus();
  }
  async function toggleList() {
    if (!listBox.hidden) { listBox.hidden = true; return; }
    listBox.hidden = false;
    listBox.replaceChildren(h("div", { class: "pane" }, "불러오는 중…"));
    try {
      const r = await api("/api/chats?mode=" + (admin ? "admin" : "chat"));
      if (r.status === 401) { listBox.hidden = true; opt.onLocked?.(); return; }
      const list = await r.json();
      listBox.replaceChildren(...(list.length ? list.map((c) =>
        h("button", { class: `chat-item${c.session === session ? " cur" : ""}`, type: "button", onclick: () => openChat(c.session) },
          h("b", {}, c.title || "(제목 없음)"), h("span", {}, (c.ts || "").slice(5, 16).replace("T", " ")))) :
        [h("div", { class: "pane" }, "이전 대화가 아직 없습니다.")]));
    } catch (e) { listBox.replaceChildren(h("div", { class: "pane err" }, e.message)); }
  }
  async function openChat(id) {
    if (busy) return;
    listBox.hidden = true;
    log.replaceChildren(); session = null; costSum = 0; follow = true; transcript = []; lastAnswer = "";
    await restore(id);
    if (!session) { log.append(empty); note("이 대화의 기록을 찾지 못했습니다."); }
    renderInfo();
  }
  // 이미지 첨부: 버튼, 붙여넣기, 끌어다 놓기. 최대 4장, 한 장 5MB.
  function renderThumbs() {
    thumbs.hidden = !pics.length;
    thumbs.replaceChildren(...pics.map((p, i) => h("div", { class: "thumb" }, h("img", { src: p.url, alt: "첨부 이미지" }),
      h("button", { type: "button", "aria-label": "첨부 빼기", onclick: () => { pics.splice(i, 1); renderThumbs(); } }, "×"))));
  }
  function addPics(files) {
    for (const f of files) {
      if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) { note("PNG·JPEG·GIF·WEBP 이미지만 붙일 수 있습니다."); continue; }
      if (f.size > 5e6) { note("이미지는 한 장에 5MB 이하만 붙일 수 있습니다."); continue; }
      if (pics.length >= 4) { note("이미지는 최대 4장까지 붙일 수 있습니다."); break; }
      const rd = new FileReader();
      rd.onload = () => { pics.push({ media_type: f.type, data: String(rd.result).split(",")[1], url: rd.result }); renderThumbs(); };
      rd.readAsDataURL(f);
    }
  }
  attBtn.addEventListener("click", () => fileIn.click());
  fileIn.addEventListener("change", () => { addPics([...fileIn.files]); fileIn.value = ""; });
  ta.addEventListener("paste", (e) => {
    const fs = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (fs.length) { e.preventDefault(); addPics(fs); }
  });
  body.addEventListener("dragover", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) e.preventDefault(); });
  body.addEventListener("drop", (e) => { const fs = [...(e.dataTransfer?.files || [])]; if (fs.length) { e.preventDefault(); addPics(fs); } });

  // 대화 갈라 가기, 환경 점검, 테마
  async function branchChat() {
    if (busy) return note("답하는 중에는 갈라 낼 수 없습니다. 먼저 중단하거나 기다리세요.");
    if (!session) return note("먼저 질문을 한 번 해야 갈라 낼 수 있습니다.");
    try {
      const r = await postJSON("/api/chats/branch", { session });
      if (r.status === 401) { opt.onLocked?.(); return; }
      const d = await r.json();
      if (d.error) return note(d.error);
      session = d.session; store.set(restoreKey, session);
      note(`여기서 갈라졌습니다. 지금부터는 새 대화('${d.title}')에 쌓이고, 원래 대화는 '이전 대화'에서 열 수 있습니다.`);
    } catch (e) { note(e.message); }
  }
  async function doctorNote() {
    try {
      const list = await getJSON("/api/doctor");
      note(list.map((c) => `${c.ok ? "✓" : "✗"} ${c.name}: ${c.detail}`).join("\n"));
    } catch (e) { note(e.message); }
  }
  function setTheme(t) {
    if (t === "dark" || t === "light") document.documentElement.dataset.theme = t;
    else { t = ""; delete document.documentElement.dataset.theme; }
    store.set("ghell-theme", t);
    note(t ? `${t === "dark" ? "어두운" : "밝은"} 테마로 바꿨습니다.` : "시스템 설정을 따릅니다.");
  }

  // 명령 메뉴: '/' 버튼을 누르거나 입력창에 '/'를 치면 명령 목록이 뜨고, 눌러서 실행한다.
  const CMDS = [
    { c: "/new", d: "새 대화 시작" },
    { c: "/model", d: "모델 바꾸기", sub: [["opus"], ["sonnet"], ["haiku"], ["default", "기본값으로"]] },
    { c: "/effort", d: "추론 강도", sub: [["low", "빠르게"], ["medium"], ["high"], ["xhigh"], ["max", "가장 깊게"], ["default", "기본값으로"]] },
    { c: "/plan", d: "고치기 전에 계획부터", arg: true },
    { c: "/compact", d: "대화를 요약해 맥락 줄이기" },
    { c: "/rename", d: "대화 제목 바꾸기", arg: true },
    { c: "/branch", d: "여기서 대화를 갈라 새로 이어 가기" },
    { c: "/btw", d: "대화를 끊지 않고 곁질문", arg: true },
    { c: "/theme", d: "화면 테마", sub: [["dark", "어둡게"], ["light", "밝게"], ["auto", "시스템 설정 따름"]] },
    { c: "/doctor", d: "궬 환경 점검" },
    { c: "/export", d: "마크다운 파일로 저장" },
    { c: "/copy", d: "마지막 답 복사" },
    { c: "/status", d: "현재 상태 보기" },
    { c: "/cost", d: "이 대화에 쓴 비용" },
    { c: "/stop", d: "답하는 중 멈춤" },
    { c: "/help", d: "명령 설명 보기" },
  ];
  function closeCmd() { cmdMenu.hidden = true; }
  function openCmd(filter = "") {
    const list = CMDS.filter((x) => x.c.startsWith(filter.toLowerCase()));
    if (!list.length) return closeCmd();
    cmdMenu.hidden = false;
    cmdMenu.replaceChildren(...list.map((x) =>
      h("button", { class: "cmd-item", type: "button", onclick: () => pickCmd(x) }, h("b", {}, x.c), h("span", {}, x.d))));
  }
  function pickCmd(x) {
    if (x.sub) {  // 값을 고르는 명령은 선택지를 버튼으로 보여 준다
      cmdMenu.replaceChildren(
        h("button", { class: "cmd-item back", type: "button", onclick: () => openCmd() }, h("b", {}, "←"), h("span", {}, `${x.c} · ${x.d}`)),
        ...x.sub.map(([v, label]) => h("button", { class: "cmd-item", type: "button", onclick: () => { closeCmd(); ta.value = ""; ask(`${x.c} ${v}`); } },
          h("b", {}, v), h("span", {}, label || ""))));
      return;
    }
    closeCmd();
    if (x.arg) { ta.value = x.c + " "; ta.focus(); return; }  // 내용이 필요한 명령은 입력창에 채워 준다
    ta.value = ""; ask(x.c);
  }
  // 관리자 창: '@'를 치면 저장소 파일 목록이 뜨고, 골라서 질문에 넣는다.
  async function openFiles(q, start) {
    try {
      const r = await api("/api/admin/files?q=" + encodeURIComponent(q));
      if (!r.ok) return closeCmd();
      const list = await r.json();
      if (!list.length) return closeCmd();
      const end = ta.selectionStart;
      cmdMenu.hidden = false;
      cmdMenu.replaceChildren(...list.map((p) => h("button", { class: "cmd-item", type: "button", onclick: () => {
        ta.value = ta.value.slice(0, start) + "@" + p + " " + ta.value.slice(end);
        closeCmd(); ta.focus();
      } }, h("b", {}, "@"), h("span", {}, p))));
    } catch { closeCmd(); }
  }
  let atTimer = 0;
  ta.addEventListener("input", () => {
    if (/^\/\S*$/.test(ta.value)) return openCmd(ta.value);
    const m = admin && /(^|\s)@([^\s@]*)$/.exec(ta.value.slice(0, ta.selectionStart));
    if (!m) return closeCmd();
    clearTimeout(atTimer);
    const at = ta.selectionStart - m[2].length - 1;
    atTimer = setTimeout(() => openFiles(m[2], at), 150);
  });
  cmdBtn.addEventListener("click", () => (cmdMenu.hidden ? openCmd() : closeCmd()));
  document.addEventListener("pointerdown", (e) => { if (!cmdMenu.hidden && !e.target.closest(".cmd-menu, .cmd-btn")) closeCmd(); });

  async function renameChat(title) {
    if (!session) return note("아직 시작한 대화가 없습니다. 먼저 질문을 하세요.");
    if (!title) return note("/rename <새 제목>");
    try {
      const r = await postJSON("/api/chats/rename", { session, title });
      if (r.status === 401) { opt.onLocked?.(); return; }
      const d = await r.json();
      note(d.error ? d.error : `대화 제목을 '${d.title}'(으)로 바꿨습니다.`);
    } catch (e) { note(e.message); }
  }
  function exportChat() {
    if (!transcript.length) return note("내보낼 대화가 없습니다.");
    const text = transcript.map((t) => `## ${t.q}\n\n${t.a}\n`).join("\n");
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    const a = h("a", { href: url, download: `ghell-${session || "chat"}.md` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    note("대화를 마크다운 파일로 내려받았습니다.");
  }
  async function copyLast() {
    if (!lastAnswer) return note("복사할 답이 없습니다.");
    try { await navigator.clipboard.writeText(lastAnswer); note("마지막 답을 복사했습니다."); } catch { note("복사하지 못했습니다."); }
  }
  function statusNote() {
    note([`대화: ${session || "(아직 없음)"}`, `모델: ${model || "기본값"}`, `추론 강도: ${effort || "기본값"}`,
      `이 화면에서 쓴 비용: $${costSum.toFixed(4)}`, `주고받은 질문: ${transcript.length}개`].join("\n"));
  }
  function planAsk(req) {
    if (!req) return note("/plan <요청>  고치기 전에 계획부터 세우게 합니다.");
    ask(`먼저 아무것도 고치지 말고, 어떻게 할지 계획만 세워서 알려 줘. 내가 동의하면 그때 수정안을 내 줘.\n\n${req}`, { via: "계획" });
  }
  // 슬래시 명령. 아는 명령만 처리하고, 나머지는 그냥 질문으로 보낸다.
  function slash(line) {
    const [cmd, ...rest] = line.split(/\s+/);
    const arg = rest.join(" ");
    if (cmd === "/clear" || cmd === "/new") newChat();
    else if (cmd === "/stop") cancel();
    else if (cmd === "/cost") note(`이 화면에서 이 대화에 쓴 비용: $${costSum.toFixed(4)}`);
    else if (cmd === "/model") {
      if (!arg) note(`쓰는 모델: ${model || "기본값"}\n바꾸기: /model opus, /model sonnet, /model haiku, 정확한 모델 이름도 됩니다. 기본값으로: /model default`);
      else if (arg === "default") { model = ""; store.set(modelKey, model); renderInfo(); note("기본 모델로 돌아갑니다."); }
      else if (!/^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}$/.test(arg)) note("모델 이름이 올바르지 않습니다.");
      else { model = arg; store.set(modelKey, model); renderInfo(); note(`다음 질문부터 ${model} 모델을 씁니다.`); }
    } else if (cmd === "/effort") {
      if (!arg) note(`추론 강도: ${effort || "기본값"}\n바꾸기: /effort low | medium | high | xhigh | max, 기본값으로: /effort default`);
      else if (arg === "default") { effort = ""; store.set(effortKey, effort); renderInfo(); note("추론 강도를 기본값으로 돌립니다."); }
      else if (!["low", "medium", "high", "xhigh", "max"].includes(arg)) note("low, medium, high, xhigh, max 중에서 고르세요.");
      else { effort = arg; store.set(effortKey, effort); renderInfo(); note(`다음 질문부터 추론 강도 ${arg}로 답합니다.`); }
    } else if (cmd === "/rename") renameChat(arg);
    else if (cmd === "/export") exportChat();
    else if (cmd === "/copy") copyLast();
    else if (cmd === "/status") statusNote();
    else if (cmd === "/plan") planAsk(arg);
    else if (cmd === "/branch") branchChat();
    else if (cmd === "/btw") { if (!arg) note("/btw <질문>  지금 대화에는 남기지 않는 곁질문입니다."); else ask(arg, { btw: true, via: "곁질문" }); }
    else if (cmd === "/theme") setTheme(arg);
    else if (cmd === "/doctor") doctorNote();
    else if (cmd === "/compact") return false;  // 맥락 요약은 claude가 직접 처리하므로 그대로 질문으로 보낸다
    else if (cmd === "/help") note("/new, /clear  새 대화\n/model [이름|default]  모델 보기·바꾸기\n/effort [low|medium|high|xhigh|max|default]  추론 강도\n/plan <요청>  고치기 전에 계획부터\n/compact  지금까지의 대화를 요약해 맥락 줄이기\n/rename <제목>  대화 제목 바꾸기\n/export  대화를 마크다운으로 저장\n/copy  마지막 답 복사\n/status, /cost  현재 상태, 이 대화의 비용\n/branch  여기서 대화 갈라 가기\n/btw <질문>  본 대화에 남기지 않는 곁질문\n/theme [dark|light|auto]  테마\n/doctor  환경 점검\n/stop  답하는 중 멈춤(Esc도 됩니다)\n↑ ↓  이전에 입력한 질문 불러오기\n+  이미지 붙이기(붙여넣기·끌어다 놓기도 됩니다)\n@  (관리자 창) 파일 이름 자동완성\n답하는 중에 쓴 질문은 순서대로 대기합니다");
    else return false;
    return true;
  }

  async function ask(question, opts = {}) {
    question = (question || "").trim();
    if (!question) return;
    if (question.startsWith("/") && slash(question)) { ta.value = ""; ta.style.height = "auto"; return; }
    if (busy) {  // 답하는 중에 쓴 질문은 대기열에 넣고, 끝나면 차례로 보낸다
      queue.push({ question, opts }); ta.value = ""; ta.style.height = "auto";
      note(`대기열에 넣었습니다 (${queue.length}번째). 앞의 답이 끝나면 보냅니다.`);
      return;
    }
    hist.push(question); hist = hist.slice(-50); store.set(histKey, hist); hpos = -1; follow = true;
    busy = true; send.hidden = true; stop.hidden = false; ta.value = ""; ta.style.height = "auto";
    empty.remove();
    const sendPics = pics.map(({ media_type, data }) => ({ media_type, data }));  // 이번 질문에 붙인 이미지
    const picUrls = pics.map((p) => p.url);
    pics = []; renderThumbs();
    const thinkBox = h("details", { class: "think", hidden: true }, h("summary", {}, "생각 과정"), h("pre", {}));
    const trail = h("div", { class: "trail" });
    const thinking = h("div", { class: "thinking" }, "확인하는 중");
    const answer = h("div", { class: "a" });
    const turn = h("div", { class: "turn" },
      h("div", { class: "q" }, opts.via ? h("span", { class: "via" }, opts.via) : null, question,
        ...picUrls.map((u) => h("img", { class: "q-img", src: u, alt: "첨부 이미지" }))), thinkBox, trail, thinking, answer);
    log.append(turn);
    log.scrollTop = log.scrollHeight;
    const wantVoice = !!opts.voice || voiceOut;
    let streamed = "", raf = 0;
    const steps = {};
    const paint = () => { raf = 0; answer.innerHTML = md(streamed); stick(); };
    try {
      const r = await postJSON(admin ? "/api/admin/ask" : "/api/ask", { question, session, voice: wantVoice, model: model || undefined, effort: effort || undefined,
        images: sendPics.length ? sendPics : undefined, btw: opts.btw || undefined });
      if (r.status === 401) { opt.onLocked?.(); throw new Error("관리자 잠금이 풀려 있지 않습니다."); }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let k;
        while ((k = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
          const ev = /^event: (.*)$/m.exec(chunk)?.[1];
          const data = JSON.parse(/^data: (.*)$/m.exec(chunk)?.[1] || "{}");
          if (ev === "session") { session = data.session; store.set(restoreKey, session); }
          if (ev === "thinking") {  // 생각 과정은 접어 둔 상자에 쌓는다
            thinkBox.hidden = false; thinkBox.lastChild.textContent += data.text;
          }
          if (ev === "text") {  // 답이 흘러나오는 중
            streamed += data.text; thinking.hidden = true;
            if (!raf) raf = requestAnimationFrame(paint);
          }
          if (ev === "step") {  // 도구를 부르기 전의 중간 말은 지운다
            streamed = ""; answer.replaceChildren(); thinking.hidden = false;
            const el = stepEl(data); steps[data.id] = el; trail.append(el);
          }
          if (ev === "result" && steps[data.id]) attachResult(steps[data.id], data);
          if (ev === "answer") {
            if (raf) { cancelAnimationFrame(raf); raf = 0; }
            const cancelled = !!data.info?.cancelled;
            if (cancelled) answer.innerHTML = md(streamed); else answer.innerHTML = md(data.text);
            lastAnswer = cancelled ? streamed : data.text; transcript.push({ q: question, a: lastAnswer });
            addCopy(answer);
            const s = data.info?.duration_ms ? `${(data.info.duration_ms / 1000).toFixed(0)}초` : "";
            const n = trail.children.length;
            const cost = data.info?.total_cost_usd;
            if (typeof cost === "number") { costSum += cost; renderInfo(); }
            answer.append(h("div", { class: "meta" }, [cancelled ? "중단했습니다" : "", n ? `조회 ${n}번` : "", s, typeof cost === "number" ? `$${cost.toFixed(3)}` : ""].filter(Boolean).join(", ")));
            if (wantVoice && !cancelled) speak(data.text);
            refreshUsage();
          }
          if (ev === "proposals") { data.forEach((p) => turn.append(propEl(p))); showApplyAll(); }
          if (ev === "error") answer.append(h("p", { class: "err" }, data.error));
          stick();
        }
      }
    } catch (e) {
      answer.append(h("p", { class: "err" }, e.message));
    }
    if (raf) cancelAnimationFrame(raf);
    thinking.remove();
    busy = false; send.hidden = false; stop.hidden = true;
    ta.focus();
    const next = queue.shift();  // 대기열에 쌓인 질문이 있으면 이어서 묻는다
    if (next) ask(next.question, next.opts);
  }

  function stepEl({ name, input }) {
    let what = "";
    if (name === "sys_read") what = (input.pipeline || [input.command || []]).map((s) => s.join(" ")).join(" | ");
    else if (name === "sys_propose") what = (input.command || []).join(" ");
    else if (name === "ghell_patch") what = input.path || "";
    else what = input.query || input.name || input.file_path || input.pattern || input.path || "";
    const label = { sys_read: "조회", sys_propose: "제안", catalog_search: "도구 찾기", catalog_describe: "도구 보기",
      ghell_patch: "수정안", Read: "읽기", Grep: "검색", Glob: "파일 찾기" }[name] || name;
    const el = h("div", { class: "step" }, h("span", { class: "tool" }, label), h("code", {}, what), input.why ? h("span", { class: "why" }, input.why) : null);
    el._t0 = Date.now();
    return el;
  }

  // 도구가 돌려준 결과를 접어서 붙인다(소요 시간 포함). sys_read 결과가 JSON이면 stdout만 보여 준다.
  function attachResult(el, r) {
    let text = r.text || "";
    try { const j = JSON.parse(text); if (j && typeof j.stdout === "string") text = j.stdout + (j.stderr ? "\n" + j.stderr : ""); } catch {}
    const sec = ((Date.now() - (el._t0 || Date.now())) / 1000).toFixed(1);
    const lines = text ? text.split("\n").length : 0;
    el.append(h("details", { class: `result${r.error ? " bad" : ""}` },
      h("summary", {}, `${r.error ? "실패" : "결과"} ${lines}줄 · ${sec}초`), h("pre", {}, text || "(출력 없음)")));
  }

  function patchEl(p) {
    const box = h("div", { class: "prop patch" },
      h("div", { class: "risk" }, "궬 수정안"),
      h("div", { class: "path" }, p.path),
      h("div", { class: "why" }, p.why),
      diffEl(p.diff));
    const ok = h("button", { class: "btn", onclick: () => decide("approve") }, "적용");
    const no = h("button", { class: "btn ghost", onclick: () => decide("reject") }, "거절");
    const acts = h("div", { class: "acts" }, ok, no);
    box.append(acts);
    box.dataset.pid = p.id; box.dataset.pending = "1";
    async function decide(act) {
      ok.disabled = no.disabled = true;
      delete box.dataset.pending; showApplyAll();
      const d = await (await postJSON(`/api/proposals/${p.id}/${act}`, { session })).json();
      if (act === "reject") { acts.replaceChildren(h("span", { class: "why" }, "거절했습니다.")); return; }
      if (d.error || !d.applied) { acts.replaceChildren(h("span", { class: "err" }, d.error || "적용하지 못했습니다.")); return; }
      acts.replaceChildren(h("span", { class: "why" }, d.checks_ok ? "적용했습니다. 검사를 모두 통과했습니다." : "적용했지만 검사에 실패한 항목이 있습니다."));
      box.append(h("div", { class: "checks" }, d.checks.map((c) =>
        h("div", { class: c.ok ? "ok" : "bad" }, `${c.ok ? "통과" : "실패"}  ${c.name}`, !c.ok && c.output ? h("pre", {}, c.output) : null))));
      opt.onChanged?.();
    }
    return box;
  }

  // 대기 중인 수정안이 둘 이상이면 '모두 적용' 카드를 대화 맨 아래에 하나 둔다.
  let allBox = null;
  function showApplyAll() {
    allBox?.remove(); allBox = null;
    const pend = [...log.querySelectorAll(".prop.patch[data-pending]")];
    const n = new Set(pend.map((b) => b.dataset.pid)).size;  // 질문마다 같은 수정안이 다시 그려지므로 id로 센다
    if (!admin || n < 2) return;
    const out = h("div", { class: "checks" });
    const btn = h("button", { class: "btn", onclick: applyAll }, `수정안 ${n}개 모두 적용`);
    allBox = h("div", { class: "prop patch apply-all" },
      h("div", { class: "risk" }, "한 번에 적용"),
      h("div", { class: "why" }, "대기 중인 수정안을 만든 순서대로 적용하고, 검사는 마지막에 한 번만 돌립니다."),
      h("div", { class: "acts" }, btn), out);
    log.append(allBox);
    log.scrollTop = log.scrollHeight;
    async function applyAll() {
      btn.disabled = true; btn.textContent = "적용하는 중…";
      try {
        const r = await postJSON("/api/admin/apply_all", { session });
        if (r.status === 401) { opt.onLocked?.(); return; }
        const d = await r.json();
        for (const x of d.results || []) {
          for (const box of log.querySelectorAll(`.prop.patch[data-pid="${x.id}"]`)) {
            delete box.dataset.pending;
            box.querySelector(".acts")?.replaceChildren(h("span", { class: x.applied ? "why" : "err" }, x.applied ? "적용했습니다." : x.error));
          }
        }
        const okN = (d.results || []).filter((x) => x.applied).length;
        const failN = (d.results || []).length - okN;
        btn.textContent = `${okN}개 적용${failN ? `, ${failN}개 실패` : ""}`;
        out.replaceChildren(...(d.checks || []).map((c) =>
          h("div", { class: c.ok ? "ok" : "bad" }, `${c.ok ? "통과" : "실패"}  ${c.name}`, !c.ok && c.output ? h("pre", {}, c.output) : null)));
        opt.onChanged?.();
      } catch (e) {
        out.replaceChildren(h("p", { class: "err" }, e.message));
        btn.disabled = false; btn.textContent = "다시 시도";
      }
    }
  }

  function propEl(p) {
    if (p.kind === "patch") return patchEl(p);
    const hard = p.risk === "destructive";
    const box = h("div", { class: `prop ${p.risk}` },
      h("div", { class: "risk" }, `승인이 필요한 ${RISK_KO[p.risk] || p.risk} 명령`),
      h("pre", {}, p.command.join(" ")),
      h("div", { class: "why" }, "이유: " + p.why),
      p.undo ? h("div", { class: "undo" }, "되돌리기: " + p.undo) : null);
    const confirm = hard ? h("input", { placeholder: "yes 입력", "aria-label": "확인 문구" }) : null;
    const ok = h("button", { class: `btn${hard ? " danger" : ""}`, disabled: hard, onclick: () => decide("approve") }, "실행");
    const no = h("button", { class: "btn ghost", onclick: () => decide("reject") }, "거절");
    confirm?.addEventListener("input", () => { ok.disabled = confirm.value.trim() !== "yes"; });
    const acts = h("div", { class: "acts" }, confirm, ok, no);
    if (p.risk === "privileged") acts.append(h("span", { class: "why" }, "관리자 암호가 필요하면 화면에서는 실패합니다. 그때는 터미널의 ask로 실행하세요."));
    box.append(acts);
    async function decide(act) {
      ok.disabled = no.disabled = true;
      const r = await postJSON(`/api/proposals/${p.id}/${act}`, { session });
      const d = await r.json();
      acts.replaceChildren(h("span", { class: "why" }, act === "reject" ? "거절했습니다." :
        d.exit_code === 0 ? "실행했습니다." : `실패했습니다(종료 코드 ${d.exit_code}).`));
      if (d.output) box.append(h("pre", { class: "result" }, d.output));
    }
    return box;
  }

  function buildTurn(t) {
    const trail = h("div", { class: "trail" });
    t.steps.forEach((s) => trail.append(stepEl(s)));
    const answer = h("div", { class: "a" });
    if (t.answer) {
      answer.innerHTML = md(t.answer.text || "");
      addCopy(answer);
      const s = t.answer.info?.duration_ms ? `${(t.answer.info.duration_ms / 1000).toFixed(0)}초` : "";
      const n = t.steps.length;
      answer.append(h("div", { class: "meta" }, [n ? `조회 ${n}번` : "", s].filter(Boolean).join(", ")));
    } else if (t.error) {
      answer.append(h("p", { class: "err" }, t.error));
    }
    return h("div", { class: "turn" }, h("div", { class: "q" }, t.question), trail, answer);
  }

  async function restore(saved = store.get(restoreKey, null)) {
    if (!saved) return;
    try {
      const [entries, props] = await Promise.all([
        getJSON("/api/log?n=300&session=" + encodeURIComponent(saved)),
        getJSON("/api/proposals?session=" + encodeURIComponent(saved)),
      ]);
      const turns = groupTurns(entries);
      if (!turns.length) { store.set(restoreKey, null); return; }  // 자정을 넘기는 등 로그가 없으면 새로 시작
      session = saved;
      store.set(restoreKey, saved);
      costSum = turns.reduce((s, t) => s + (t.answer?.info?.total_cost_usd || 0), 0);
      renderInfo();
      empty.remove();
      let last = null;
      for (const t of turns) {
        last = buildTurn(t); log.append(last);
        transcript.push({ q: t.question, a: t.answer?.text || "" });
        if (t.answer?.text) lastAnswer = t.answer.text;
      }
      props.forEach((p) => last?.append(propEl(p)));
      showApplyAll();
      log.scrollTop = log.scrollHeight;
    } catch (e) { console.warn("대화 복원 실패", e); }
  }
  restore();

  return { ask, onopen: (q) => q && ask(q) };
}

// 답변의 코드블록마다 복사 버튼을 붙인다.
function addCopy(root) {
  root.querySelectorAll("pre").forEach((pre) => {
    if (pre.querySelector(".copy")) return;
    const code = pre.querySelector("code");
    const b = h("button", { class: "copy", type: "button", "aria-label": "코드 복사" }, "복사");
    b.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(code ? code.textContent : pre.textContent); b.textContent = "복사됨"; setTimeout(() => (b.textContent = "복사"), 1200); }
      catch { toast("복사하지 못했습니다."); }
    });
    pre.append(b);
  });
}

function diffEl(diff) {
  const pre = h("pre", { class: "diff" });
  for (const line of (diff || "").split("\n")) {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "f" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : line.startsWith("@@") ? "hunk" : "";
    pre.append(h("span", { class: cls }, line + "\n"));
  }
  return pre;
}

// ---------- 앱: 관리자(궬 자체 수정) ----------
function makeAdmin(body) {
  const root = h("div", { class: "admin-root" });
  body.append(root);
  let user = "";

  async function start() {
    const who = await getJSON("/api/admin/whoami");
    user = who.user;
    who.admin ? unlocked() : locked();
  }

  function locked(msg) {
    ADMIN = ""; sessionStorage.removeItem("ghell-admin");
    const pw = h("input", { type: "password", autocomplete: "current-password", "aria-label": `${user} 암호` });
    const err = h("p", { class: "err" }, msg || "");
    const form = h("form", { class: "lock", onsubmit: async (e) => {
      e.preventDefault();
      btn.disabled = true;
      const r = await postJSON("/api/admin/login", { password: pw.value });
      const d = await r.json();
      btn.disabled = false;
      if (!d.token) { err.textContent = d.error; pw.select(); return; }
      ADMIN = d.token; sessionStorage.setItem("ghell-admin", ADMIN);
      unlocked();
    } },
      h("h3", {}, "관리자 잠금"),
      h("p", {}, `궬을 고치려면 이 기기 사용자 ${user}의 로그인 암호를 입력하세요. 암호는 확인에만 쓰고 저장하지 않습니다.`),
      h("label", {}, `${user} 암호`, pw), err);
    const btn = h("button", { class: "btn", type: "submit" }, "잠금 풀기");
    form.append(btn);
    root.replaceChildren(form);
    setTimeout(() => pw.focus(), 30);
  }

  function unlocked() {
    const count = h("span", { class: "repo-count" });
    const diffBox = h("div", { class: "repo-diff", hidden: true });
    const showBtn = h("button", { class: "btn ghost", onclick: () => { diffBox.hidden = !diffBox.hidden; } }, "변경 보기");
    const saveBtn = h("button", { class: "btn", onclick: save }, "저장");
    const revertBtn = h("button", { class: "btn ghost", onclick: revert }, "되돌리기");
    const restartBtn = h("button", { class: "btn ghost", onclick: restart }, "궬 다시 시작");
    const lockBtn = h("button", { class: "btn ghost", onclick: async () => { await postJSON("/api/admin/logout", {}); locked(); } }, "잠그기");
    const repoBar = h("div", { class: "repo-bar" },
      h("div", { class: "repo-row" }, count, h("span", { style: "flex:1" }), showBtn, saveBtn, revertBtn, restartBtn, lockBtn), diffBox);
    root.replaceChildren();
    const chat = makeChat(root, null, { admin: true, repoBar, onChanged: refresh, onLocked: () => locked("잠금이 만료되었습니다. 다시 입력하세요.") });
    async function refresh() {
      const r = await api("/api/admin/status");
      if (r.status === 401) return locked("잠금이 만료되었습니다. 다시 입력하세요.");
      const st = await r.json();
      const n = st.files.length;
      count.textContent = n ? `저장 안 한 변경 ${n}개` : "저장 안 한 변경 없음";
      saveBtn.disabled = revertBtn.disabled = showBtn.disabled = !n;
      diffBox.replaceChildren(n ? diffEl(st.diff) : "");
      if (!n) diffBox.hidden = true;
    }
    async function save() {
      saveBtn.disabled = true;
      const label = saveBtn.textContent;
      saveBtn.textContent = "메시지 만드는 중…";
      let draft = "관리자 창에서 궬 수정";
      try {
        const r = await postJSON("/api/admin/commit_message", {});
        if (r.ok) draft = (await r.json()).message || draft;
      } catch {}
      saveBtn.textContent = label; saveBtn.disabled = false;
      const message = prompt("저장 메모(커밋 메시지). 자동으로 만들었으니 고쳐도 됩니다", draft);
      if (message == null) return;
      const d = await (await postJSON("/api/admin/commit", { message })).json();
      toast(d.ok ? (d.pushed ? "저장하고 GitHub에도 올렸습니다." : "저장했습니다. GitHub에 올리지는 못했습니다.") : d.output);
      refresh();
    }
    async function revert() {
      if (!confirm("저장 안 한 변경을 모두 되돌릴까요? (git stash에 보관되어 나중에 되살릴 수 있습니다)")) return;
      const d = await (await postJSON("/api/admin/revert", {})).json();
      toast(d.ok ? "되돌렸습니다." : d.output);
      refresh();
    }
    async function restart() {
      await postJSON("/api/admin/restart", {});
      toast("궬을 다시 시작합니다. 잠시 뒤 새로고침됩니다.");
      for (let i = 0; i < 30; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        try { if ((await fetch("/shell.svg", { cache: "no-store" })).ok && i > 1) { location.reload(); return; } } catch {}
      }
    }
    refresh();
    return chat;
  }

  start();
  return { onopen: () => {} };
}

// ---------- 앱: 시스템(모델 없이 바로 조회) ----------
function makeSystem(body) {
  const pane = h("div", { class: "pane" }, "불러오는 중…");
  body.append(pane);
  async function load() {
    try {
      const s = await getJSON("/api/status");
      // btrfs 서브볼륨은 같은 장치가 여러 번 나오므로 장치마다 첫 마운트만 보여 준다
      const seen = new Set();
      const disks = s.disk.split("\n").slice(1).map((l) => l.trim().split(/\s+/))
        .filter((c) => c.length >= 6 && !seen.has(c[0]) && seen.add(c[0])).map((c) => c.slice(1));
      pane.replaceChildren(
        h("h3", {}, "가동 시간"), h("div", {}, s.uptime.replace(/^up /, "") ),
        h("h3", {}, "디스크"),
        ...disks.map(([mount, size, used, avail, pct]) => {
          const n = parseInt(pct, 10) || 0;
          return h("div", { class: "bar-row", title: `${used} / ${size}, 남은 공간 ${avail}` },
            h("span", { class: "mount" }, mount),
            h("div", { class: "bar", role: "meter", "aria-valuenow": n, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": mount },
              h("i", { class: n >= 90 ? "full" : n >= 80 ? "hi" : "", style: `width:${n}%` })),
            h("span", {}, `${n}%`));
        }),
        h("h3", {}, "메모리"), h("pre", {}, s.memory),
        h("h3", {}, "실패한 서비스"), h("div", {}, s.failed ? h("pre", {}, s.failed) : "없음"),
        h("p", { class: "note" }, "이 창은 모델을 부르지 않고 조회 명령만 직접 실행합니다."),
        h("button", { class: "btn ghost", onclick: load }, "새로고침"));
    } catch (e) { pane.replaceChildren(h("p", { class: "err" }, e.message)); }
  }
  load();
  return { onopen: load };
}

// ---------- 앱: 실행 기록 ----------
function makeLog(body) {
  const rows = h("div", { class: "rows" });
  const bar = h("div", { class: "toolbar" }, h("span", {}, "오늘 궬이 한 일"), h("span", { style: "flex:1" }),
    h("button", { class: "btn ghost", onclick: load }, "새로고침"));
  body.append(bar, rows);
  const WHO = { user: "나", agent: "궬", ghell: "시스템" };
  async function load() {
    const list = (await getJSON("/api/log?n=200")).reverse();
    if (!list.length) { rows.replaceChildren(h("p", { class: "pane" }, "아직 기록이 없습니다. 궬에게 질문하면 여기에 남습니다.")); return; }
    rows.replaceChildren(...list.map((r) => {
      let what = r.question || r.answer || "";
      const a = r.args || {};
      if (r.action === "sys_read") what = (a.pipeline || [a.command || []]).map((s) => s.join(" ")).join(" | ");
      else if (r.action === "sys_propose") what = (a.command || []).join(" ");
      else if (r.action.startsWith("catalog")) what = a.query || a.name || "";
      else if (r.proposal) what = r.proposal.command.join(" ");
      else if (r.command) what = r.command.join(" ");
      return h("div", { class: "row" },
        h("span", { class: "t" }, r.ts.slice(11, 19)),
        h("span", { class: "who" }, WHO[r.actor] || r.actor),
        h("span", { class: `act ${r.status || ""}` }, r.action + (r.status && r.status !== "ok" ? ` (${r.status})` : "")),
        h("span", { class: "what", title: what }, what, r.why ? h("small", {}, r.why) : null));
    }));
  }
  load();
  return { onopen: load };
}

// ---------- 앱: 도구(카탈로그) ----------
function makeTools(body, initial) {
  const input = h("input", { placeholder: "도구 찾기 (예: disk, 온도, 패키지)", "aria-label": "도구 검색" });
  const info = h("span", { class: "risk-tag" });
  const list = h("div", { class: "rows" });
  body.append(h("div", { class: "toolbar" }, input, info), list);
  let t;
  input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => search(input.value), 180); });
  getJSON("/api/catalog/stats").then((s) => { info.textContent = s.tools ? `${s.tools.toLocaleString()}개` : "카탈로그 없음"; });
  async function search(q) {
    if (!q.trim()) { list.replaceChildren(h("p", { class: "pane" }, "이 기기에 설치된 프로그램과 서비스를 찾습니다.")); return; }
    const hits = await getJSON("/api/catalog/search?n=40&q=" + encodeURIComponent(q));
    list.replaceChildren(...(hits.length ? hits.map(rowEl) : [h("p", { class: "pane" }, "찾는 도구가 없습니다. 영어 키워드로도 찾아보세요.")]));
  }
  function rowEl(r) {
    const row = h("div", { class: "tool-row", tabindex: 0, role: "button" },
      h("b", {}, r.name), h("span", { class: `risk-tag ${r.risk}` }, RISK_KO[r.risk] || r.risk), h("span", {}, r.summary));
    const toggle = async () => {
      if (row.nextSibling?.classList?.contains("tool-detail")) { row.nextSibling.remove(); return; }
      const d = await getJSON("/api/catalog/show?name=" + encodeURIComponent(r.name));
      row.after(h("div", { class: "tool-detail" },
        h("div", {}, `${d.kind === "binary" ? "프로그램" : "서비스"}${d.package ? `, 패키지 ${d.package}` : ""}, 출처 ${(d.sources || []).join(", ")}`),
        d.description && d.description !== d.summary ? h("div", {}, d.description) : null,
        d.usage ? h("pre", {}, d.usage) : null,
        h("button", { class: "btn ghost", style: "margin-top:10px", onclick: () => openApp("chat").ask(`${r.name}는 이 기기에서 어떻게 쓰고 있어?`) }, "궬에게 이 도구 묻기")));
    };
    row.addEventListener("click", toggle);
    row.addEventListener("keydown", (e) => e.key === "Enter" && toggle());
    return row;
  }
  const onopen = (q) => { if (q) { input.value = q; search(q); } input.focus(); };
  onopen(initial);
  if (!initial) search("");
  return { onopen };
}

// ---------- 런처 ----------
const launcher = $("#launcher"), launchInput = $("#launch-input"), hitsEl = $("#launch-hits");
function openLauncher() {
  launcher.hidden = false;
  $("#launcher-btn").setAttribute("aria-expanded", "true");
  launchInput.value = ""; renderHits([], "");
  launchInput.focus();
}
function closeLauncher() { launcher.hidden = true; $("#launcher-btn").setAttribute("aria-expanded", "false"); }
$("#launcher-btn").addEventListener("click", () => (launcher.hidden ? openLauncher() : closeLauncher()));
$("#app-grid").append(...Object.entries(APPS).map(([id, a]) =>
  h("button", { class: "app-tile", onclick: () => openApp(id) }, h("i", {}, svgUse(a.icon)), a.title)));
function renderHits(hits, q) {
  hitsEl.replaceChildren();
  if (!q) return;
  hitsEl.append(h("button", { class: "hit ask sel", onclick: () => openApp("chat").ask(q) }, h("b", {}, "궬에게 묻기"), h("span", {}, q)));
  for (const r of hits.slice(0, 6)) hitsEl.append(h("button", { class: "hit", onclick: () => openApp("tools", r.name) }, h("b", {}, r.name), h("span", {}, r.summary)));
}
let lt;
launchInput.addEventListener("input", () => {
  const q = launchInput.value;
  renderHits([], q);
  clearTimeout(lt);
  lt = setTimeout(async () => { if (q.trim()) renderHits(await getJSON("/api/catalog/search?n=6&q=" + encodeURIComponent(q)), q); }, 160);
});
$("#launch-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = launchInput.value.trim();
  if (q) openApp("chat").ask(q);
});
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey && e.code === "Space") || e.key === "Meta") { e.preventDefault(); launcher.hidden ? openLauncher() : closeLauncher(); }
  if (e.key === "Escape" && !launcher.hidden) closeLauncher();
});
$("#desktop").addEventListener("pointerdown", (e) => { if (e.target.id === "desktop" || e.target.id === "windows") closeLauncher(); });

// ---------- 트레이: 쓰는 모델·오늘 비용 ----------
const MODEL_LABEL = { "claude-opus-5-5[1m]": "Opus 5.5", "claude-sonnet-5": "Sonnet 5", "claude-haiku-4-5-20251001": "Haiku 4.5" };
function modelLabel(id) { return MODEL_LABEL[id] || id?.replace(/^claude-/, "").replace(/\[1m\]$/, "") || ""; }
// 구독 한도: 5시간 창과 주간 창의 '남은 비율'과 초기화까지 남은 시간. 값은 claude가 답할 때마다 알려 준다.
function fmtReset(epoch) {
  const m = Math.max(0, Math.round((epoch * 1000 - Date.now()) / 60000));
  if (m >= 1440) return `${Math.floor(m / 1440)}일 ${Math.floor((m % 1440) / 60)}시간`;
  if (m >= 60) return `${Math.floor(m / 60)}시간 ${m % 60}분`;
  return `${m}분`;
}
function leftPct(w) {  // 초기화 시각이 지났으면 새 창이므로 100% 남음
  if (!w) return null;
  if (w.resetsAt && w.resetsAt * 1000 <= Date.now()) return 100;
  return Math.max(0, Math.round((1 - w.utilization) * 100));
}
// 평소엔 게이지 아이콘만 보이고(남은 한도가 적으면 색이 변함), 누르면 5시간·주간 한도를 자세히 보여 준다.
let usageData = null;
const usagePop = h("div", { id: "usage-pop", hidden: true, role: "dialog", "aria-label": "사용량" });
document.body.append(usagePop);
function renderUsagePop() {
  const u = usageData || {}, L = u.limits || {};
  const row = (label, w) => {
    const p = leftPct(w);
    if (p == null) return null;
    const pending = w.resetsAt && w.resetsAt * 1000 > Date.now();
    return h("div", { class: "usage-row" },
      h("div", { class: "usage-head" }, h("b", {}, `${label} 한도`), h("span", {}, `${p}% 남음`)),
      h("div", { class: "bar", role: "meter", "aria-valuenow": p, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": `${label} 남은 한도` },
        h("i", { class: p <= 10 ? "full" : p <= 30 ? "hi" : "", style: `width:${p}%` })),
      h("div", { class: "usage-note" }, pending ? `${fmtReset(w.resetsAt)} 뒤 초기화` : "방금 초기화됨"));
  };
  const rows = [row("5시간", L.five_hour), row("주간", L.seven_day)].filter(Boolean);
  const ago = L.updated ? Math.max(0, Math.round((Date.now() / 1000 - L.updated) / 60)) : null;
  usagePop.replaceChildren(
    h("h3", {}, "사용량"),
    ...(rows.length ? rows : [h("p", { class: "usage-note" }, "아직 한도 정보를 받지 못했습니다. 궬에게 한 번 질문하면 채워집니다.")]),
    h("div", { class: "usage-note" }, u.model ? `모델 ${modelLabel(u.model)} · 오늘 ${u.answers}번 답함 · 환산 $${(u.cost_usd || 0).toFixed(3)}` : "오늘 아직 답한 적이 없습니다."),
    ago != null ? h("div", { class: "usage-note" }, `${ago}분 전 기준`) : null);
}
function setUsagePop(open) {
  usagePop.hidden = !open;
  $("#tray-model").setAttribute("aria-expanded", String(open));
  if (open) { renderUsagePop(); refreshUsage(); }
}
$("#tray-model").addEventListener("click", () => setUsagePop(usagePop.hidden));
document.addEventListener("pointerdown", (e) => { if (!usagePop.hidden && !e.target.closest("#usage-pop, #tray-model")) setUsagePop(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !usagePop.hidden) setUsagePop(false); });
async function refreshUsage() {
  try {
    usageData = await getJSON("/api/usage");
    const L = usageData.limits || {};
    const lefts = ["five_hour", "seven_day"].map((k) => leftPct(L[k])).filter((p) => p != null);
    const min = lefts.length ? Math.min(...lefts) : 100;
    const el = $("#tray-model");
    el.classList.toggle("low", min <= 10);
    el.classList.toggle("warn", min > 10 && min <= 30);
    el.title = lefts.length ? `남은 한도 ${min}% (눌러서 자세히)` : "사용량 보기";
    if (!usagePop.hidden) renderUsagePop();
  } catch {}
}
refreshUsage();
setInterval(refreshUsage, 60000);

// ---------- 시계 ----------
function tick() {
  const d = new Date();
  $("#clock").textContent = d.toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" });
  $("#clock").title = d.toLocaleDateString("ko-KR", { dateStyle: "full" });
}
tick(); setInterval(tick, 15000);

{ const t = store.get("ghell-theme", ""); if (t) document.documentElement.dataset.theme = t; }  // /theme 로 고른 테마 복원
renderVoiceToggle();
const restoredWindows = restoreLayout();
renderShelf();
// 이 기기에서는 토큰으로, 다른 기기에서는 허용된 Tailscale 계정으로 들어온다.
getJSON("/api/config")
  .then((c) => { if (c.remote) toast(`${c.remote} 계정으로 원격 접속 중입니다`); if (!restoredWindows) openApp("chat"); })
  .catch(() => toast("접속 권한이 없습니다. 이 기기에서는 ghell gui 로, 다른 기기에서는 허용된 Tailscale 계정으로 여세요."));
