"use strict";
// KnowledgeFlow web page: plain JavaScript, no build step. Talks to the API under /api.

const $ = (id) => document.getElementById(id);
const state = {
  token: sessionStorage.getItem("kf_token") || "",
  email: sessionStorage.getItem("kf_email") || "",
  chats: [],
  chatId: null,
  documents: [],
  attached: new Set(),        // document ids attached to the next message
  references: [],             // [{uri, title, kind}] picked with @
  referenceKind: "doc",
  google: { configured: false, connected: false, google_email: "" },
  registering: false,
  sending: false,
};

// ------------------------------------------------------------------ API helper

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body, form, raw } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const response = await fetch(`/api${path}`, { method, headers, body: payload });
  if (response.status === 401 && state.token && !path.startsWith("/auth/login")) {
    signOut("Your session has ended. Please log in again.");
    throw new ApiError(401, "Not signed in");
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail) && data.detail[0]?.msg) detail = data.detail[0].msg;
    } catch (_) { /* not JSON */ }
    throw new ApiError(response.status, detail);
  }
  if (raw) return response;
  return response.status === 204 ? null : response.json();
}

// ------------------------------------------------------------------ small helpers

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child != null) node.append(child);
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

let toastTimer;
function toast(message) {
  if (!message) return;
  const box = $("toast");
  box.textContent = message;
  box.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 4500);
}

const show = (id, visible) => $(id).classList.toggle("hidden", !visible);
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const kb = (bytes) => bytes > 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.ceil(bytes / 1024)} KB`;

// Safe Markdown: text is escaped first, then a few patterns become tags.
function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function inline(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*?)\*(?!\*)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}
function renderMarkdown(source) {
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let i = 0;
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1] || "")) {
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push('<div class="table-wrap"><table><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join("") +
        "</tr></thead><tbody>" + rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") +
        "</tbody></table></div>");
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) { out.push(`<h4>${inline(heading[2])}</h4>`); i++; continue; }
    if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [];
      while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/).test(lines[i])) {
        items.push(`<li>${inline(lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, ""))}</li>`);
        i++;
      }
      out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`);
      continue;
    }
    if (!line.trim()) { i++; continue; }
    const paragraph = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*[-*+]\s|\s*\d+[.)]\s|\s*\|)/.test(lines[i])) {
      paragraph.push(inline(lines[i]));
      i++;
    }
    if (paragraph.length) out.push(`<p>${paragraph.join("<br>")}</p>`);
    else { out.push(`<p>${inline(line)}</p>`); i++; }
  }
  return out.join("");
}

// ------------------------------------------------------------------ menus and the mobile drawer

function closeMenus() { $("account-menu").classList.add("hidden"); $("chat-menu").classList.add("hidden"); }
function toggleMenu(id, event) {
  event.stopPropagation();
  const menu = $(id);
  const open = menu.classList.contains("hidden");
  closeMenus();
  menu.classList.toggle("hidden", !open);
}
const openDrawer = () => $("app-view").classList.add("drawer-open");
const closeDrawer = () => $("app-view").classList.remove("drawer-open");

// ------------------------------------------------------------------ sign in

function setAuthMode(registering) {
  state.registering = registering;
  $("auth-heading").textContent = registering ? "Create your account" : "Sign in";
  $("auth-submit").textContent = registering ? "Create account" : "Log in";
  $("auth-toggle").textContent = registering ? "Have an account? Log in" : "No account? Register";
  $("auth-password").autocomplete = registering ? "new-password" : "current-password";
  show("auth-error", false);
}

async function submitAuth(event) {
  event.preventDefault();
  const email = $("auth-email").value.trim();
  const password = $("auth-password").value;
  $("auth-submit").disabled = true;
  show("auth-error", false);
  try {
    if (state.registering) await api("/auth/register", { method: "POST", body: { email, password } });
    const result = await api("/auth/login", { method: "POST", body: { email, password } });
    state.token = result.access_token;
    state.email = result.user.email;
    sessionStorage.setItem("kf_token", state.token);
    sessionStorage.setItem("kf_email", state.email);
    $("auth-password").value = "";
    await startApp();
  } catch (error) {
    $("auth-error").textContent = error.message;
    show("auth-error", true);
  } finally {
    $("auth-submit").disabled = false;
  }
}

// Google's pages open in a small popup over the app. Google sends the popup back to /google-done.html,
// which hands the result to this window over a same-origin BroadcastChannel and closes.
// If the browser blocks the popup, the whole page goes to Google and comes back instead.
let googlePopup = null;
let googleNonce = "";

async function openGoogle(startPath) {
  const width = 480, height = 640;
  const left = Math.max(0, window.screenX + (window.outerWidth - width) / 2);
  const top = Math.max(0, window.screenY + (window.outerHeight - height) / 2);
  // opened right away, inside the click, so the browser doesn't block it; the address comes a moment later
  googlePopup = window.open("", "kf-google", `popup,width=${width},height=${height},left=${left},top=${top}`);
  let url;
  try {
    ({ url } = await api(startPath, { method: "POST", body: {} }));
  } catch (error) {
    if (googlePopup) googlePopup.close();
    throw error;
  }
  if (!googlePopup) { location.assign(url); return; }
  googleNonce = crypto.randomUUID();
  localStorage.setItem("kf_google_popup", JSON.stringify({ nonce: googleNonce, at: Date.now() }));
  googlePopup.location.href = url;
  googlePopup.focus();
}

async function handleGoogleResult(result) {
  const messages = { connected: "Google account connected.", cancelled: "Google sign-in cancelled.",
    error: "Connecting Google failed. Please try again.", "login-error": "Signing in with Google failed. Please try again." };
  if (result.login) {
    try {
      await finishGoogleSignIn(result.login);
      await startApp();
      toast("Signed in with Google.");
    } catch (error) { toast(error.message); }
    return;
  }
  if (result.google) toast(messages[result.google] || "");
  if (result.google === "connected" && state.token) await loadGoogle().catch(() => {});
  $("google-sign-in").disabled = false;
}

new BroadcastChannel("kf-google").addEventListener("message", (event) => {
  const result = event.data || {};
  if (!googleNonce || result.nonce !== googleNonce) return;    // only the window that opened the popup acts
  googleNonce = "";
  try { googlePopup?.close(); } catch (_) { /* the popup closes itself */ }
  handleGoogleResult(result);
});

async function googleSignIn() {
  $("google-sign-in").disabled = true;
  show("auth-error", false);
  try {
    await openGoogle("/auth/google/start");
  } catch (error) {
    $("auth-error").textContent = error.message;
    show("auth-error", true);
  }
  setTimeout(() => { $("google-sign-in").disabled = false; }, 1500);
}

async function finishGoogleSignIn(code) {
  const result = await api("/auth/google/finish", { method: "POST", body: { code } });
  state.token = result.access_token;
  state.email = result.user.email;
  sessionStorage.setItem("kf_token", state.token);
  sessionStorage.setItem("kf_email", state.email);
}

async function showGoogleSignIn() {
  try {
    const health = await api("/health");
    show("google-sign-in-area", Boolean(health.google_configured));
  } catch (_) { /* the button just stays hidden */ }
}

function signOut(message) {
  state.token = ""; state.email = ""; state.chatId = null;
  sessionStorage.removeItem("kf_token");
  sessionStorage.removeItem("kf_email");
  closeMenus();
  show("app-view", false);
  show("auth-view", true);
  showGoogleSignIn();
  setAuthMode(false);
  toast(message);
}

async function deleteAccount() {
  closeMenus();
  try {
    const me = await api("/auth/me");
    const warning = "This deletes your account, PDFs, chats and Google connection.";
    const answer = prompt(me.has_password ? `${warning} Enter your password to confirm:`
      : `${warning} Type your email (${me.email}) to confirm:`);
    if (!answer) return;
    await api("/auth/me", { method: "DELETE", body: me.has_password ? { password: answer } : { confirm_email: answer } });
    signOut("Your account was deleted.");
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ chats

async function loadChats() {
  state.chats = await api("/chats");
  renderChatList();
}

function chatGroup(dateText) {
  const days = (Date.now() - new Date(dateText).getTime()) / 86400000;
  if (days < 1 && new Date(dateText).toDateString() === new Date().toDateString()) return "Today";
  if (days < 2) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  return "Older";
}

function renderChatList() {
  const list = $("chat-list");
  const query = $("chat-search").value.trim().toLowerCase();
  const chats = state.chats.filter((chat) => !query || chat.title.toLowerCase().includes(query));
  if (!chats.length) {
    list.replaceChildren(el("div", { class: "empty-list",
      text: query ? "No chats match your search." : "No chats yet. Ask your first question." }));
    return;
  }
  const nodes = [];
  let current = null;
  for (const chat of chats) {
    const group = chatGroup(chat.updated_at);
    if (group !== current) { nodes.push(el("div", { class: "group-label", text: group })); current = group; }
    nodes.push(el("button", {
      type: "button", class: chat.id === state.chatId ? "active" : "", title: chat.title, text: chat.title,
      onclick: () => { closeDrawer(); openChat(chat.id); },
    }));
  }
  list.replaceChildren(...nodes);
}

function setChatHeader(title) {
  $("chat-title").textContent = title || "New chat";
  $("chat-menu-button").disabled = !state.chatId;
}

async function openChat(chatId) {
  state.chatId = chatId;
  renderChatList();
  const chat = await api(`/chats/${chatId}`);
  setChatHeader(chat.title);
  renderMessages(chat.messages);
}

function newChat() {
  state.chatId = null;
  greeting = null;                      // a new chat gets a new greeting
  closeCommandMenu();
  closeDrawer();
  renderChatList();
  setChatHeader("New chat");
  renderMessages([]);
  $("message-input").focus();
}

async function renameChat() {
  closeMenus();
  const chat = state.chats.find((c) => c.id === state.chatId);
  const title = prompt("New title:", chat ? chat.title : "");
  if (!title || !title.trim()) return;
  try {
    const updated = await api(`/chats/${state.chatId}`, { method: "PATCH", body: { title: title.trim() } });
    setChatHeader(updated.title);
    await loadChats();
  } catch (error) { toast(error.message); }
}

async function deleteChat() {
  closeMenus();
  if (!state.chatId || !confirm("Delete this chat?")) return;
  try {
    await api(`/chats/${state.chatId}`, { method: "DELETE" });
    await loadChats();
    newChat();
  } catch (error) { toast(error.message); }
}

function thread() {
  const box = $("messages");
  let inner = box.querySelector(".thread");
  if (!inner) { inner = el("div", { class: "thread" }); box.replaceChildren(inner); }
  return inner;
}

function feature(iconName, title, text) {
  return el("div", { class: "feature" }, el("span", { class: "feature-icon" }, icon(iconName)),
    el("strong", { text: title }), el("span", { text }));
}

// A friendly greeting on a new chat: it depends on the time of day and changes with each new chat.
const GREETINGS = {
  morning: ["Good morning", "Morning, reader", "Fresh pages, fresh questions", "Coffee and a good PDF?"],
  afternoon: ["Good afternoon", "Let's dig in", "What are we reading today?", "Back to the books"],
  evening: ["Good evening", "Evening study session?", "Wind down with a good read", "One more question?"],
  night: ["Hello, night owl", "Burning the midnight oil?", "Late-night reading?", "Still curious at this hour?"],
  any: ["Let's find answers", "Ask away", "What's on your mind?", "Ready when you are", "Your PDFs are listening",
    "Hello, curious mind", "Let's read between the lines", "Turn a page, ask a question"],
};
let greeting = null;

function pickGreeting() {
  const hour = new Date().getHours();
  const part = hour >= 5 && hour < 12 ? "morning" : hour < 17 && hour >= 12 ? "afternoon" : hour < 22 && hour >= 17 ? "evening" : "night";
  const options = [...GREETINGS[part], ...GREETINGS[part], ...GREETINGS.any];   // time-of-day ones come up twice as often
  return options[Math.floor(Math.random() * options.length)];
}

function emptyState() {
  greeting = greeting || pickGreeting();
  const docs = state.documents;
  const lead = docs.length
    ? `${docs.length} PDF${docs.length === 1 ? " is" : "s are"} ready. Ask a question and every answer comes with its sources.`
    : "Upload a PDF from \"My PDFs\" to start. Every answer comes with its sources.";
  const suggestions = docs.slice(0, 3).map((doc) => `Summarize ${doc.filename.replace(/\.pdf$/i, "")}`);
  if (docs.length > 1) suggestions.push("What do my PDFs have in common?");
  return el("div", { class: "empty" },
    el("h3", { class: "greeting" }, el("span", { class: "greeting-mark" }, icon("logo")), greeting),
    el("p", { class: "lead", text: lead }),
    el("div", { class: "features" },
      feature("file", "Search all PDFs", "Answers from every PDF you uploaded, with page sources."),
      feature("paperclip", "Focus on some", "Attach PDFs to answer only from them."),
      feature("at", "Gmail and Google Docs", "Type @ to add a Doc, Sheet or email.")),
    suggestions.length ? el("div", { class: "suggest-label", text: "Try asking" }) : null,
    suggestions.length ? el("div", { class: "suggestions" }, ...suggestions.map((text) => el("button", {
      type: "button", onclick: () => { $("message-input").value = text; $("composer").requestSubmit(); },
    }, icon("search"), text))) : null);
}

function renderMessages(messages) {
  const box = $("messages");
  if (!messages.length) { box.replaceChildren(emptyState()); return; }
  const inner = el("div", { class: "thread" }, ...messages.map(messageNode));
  box.replaceChildren(inner);
  box.scrollTop = box.scrollHeight;
}

function messageNode(message) {
  const node = el("div", { class: `message ${message.role}` });
  if (message.role === "assistant") {
    node.append(el("div", { class: "answer-head" }, el("span", { class: "brand-mark" }, icon("logo")), "KnowledgeFlow"));
    const body = el("div");
    body.innerHTML = renderMarkdown(message.content);   // escaped inside renderMarkdown
    node.append(body);
  } else {
    node.append(el("div", { text: message.content }));
  }
  const meta = el("div", { class: "meta" });
  for (const id of message.attachments || []) {
    const doc = state.documents.find((d) => d.id === id);
    meta.append(el("span", { class: "badge", text: `PDF: ${doc ? doc.filename : "#" + id}` }));
  }
  for (const ref of message.references || []) {
    meta.append(el("span", { class: "badge", text: `@ ${ref.title || ref.uri}` }));
  }
  if ((message.sources || []).length) meta.append(el("span", { class: "meta-label", text: "Sources" }));
  for (const source of message.sources || []) {
    meta.append(el("button", {
      class: "badge", type: "button", title: source.snippet,
      onclick: () => viewPdf(source.document_id, source.filename),
    }, icon("file"), `${source.filename} · p.${source.page}`));
  }
  for (const call of message.tool_calls || []) {
    meta.append(el("span", { class: "badge tool", text: `${call.name}${call.ok ? "" : " (failed)"}` }));
  }
  if (meta.childElementCount) node.append(meta);
  return node;
}

// The loader: four dots that split and merge, the current step in words, and the seconds so far.
function loaderNode({ hasReferences, hasAttachments }) {
  const steps = [
    hasAttachments ? "Reading the attached PDFs" : "Searching your PDFs",
    ...(hasReferences ? ["Reading your @ references"] : []),
    "Finding the relevant passages",
    "Thinking",
    "Writing the answer",
  ];
  const label = el("span", { class: "thinking-label", text: steps[0] });
  const seconds = el("span", { class: "thinking-time", text: "0s" });
  const node = el("div", { class: "message pending", role: "status" },
    el("span", { class: "dots", "aria-hidden": "true" }, el("i"), el("i"), el("i"), el("i")), label, seconds);
  const started = Date.now();
  let step = 0;
  node.timer = setInterval(() => {
    const elapsed = Math.floor((Date.now() - started) / 1000);
    seconds.textContent = `${elapsed}s`;
    const next = Math.min(Math.floor(elapsed / 2), steps.length - 1);  // a new step every 2 seconds, then stay on the last
    if (next !== step) { step = next; label.textContent = steps[step]; }
  }, 250);
  return node;
}

function autosize() {
  const input = $("message-input");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 220)}px`;
}

async function sendMessage(event) {
  event.preventDefault();
  if (state.sending) return;
  const input = $("message-input");
  const content = input.value.trim();
  if (!content) return;
  state.sending = true;
  updateJumpButton();
  $("send-button").disabled = true;
  const box = thread();
  const attachments = [...state.attached];
  const references = state.references.map((r) => ({ uri: r.uri, title: r.title }));
  box.append(messageNode({ role: "user", content, attachments, references }));
  const pending = loaderNode({ hasReferences: references.length > 0, hasAttachments: attachments.length > 0 });
  box.append(pending);
  input.value = "";
  autosize();
  $("messages").scrollTop = $("messages").scrollHeight;
  let createdChat = null;
  try {
    if (!state.chatId) {
      createdChat = await api("/chats", { method: "POST", body: {} });
      state.chatId = createdChat.id;
    }
    const result = await api(`/chats/${state.chatId}/messages`, {
      method: "POST", body: { content, document_ids: attachments, references },
    });
    pending.replaceWith(messageNode(result.assistant_message));
    state.attached.clear();
    state.references = [];
    renderChips();
    setChatHeader(result.chat.title);
    await loadChats();
  } catch (error) {
    pending.replaceWith(el("div", { class: "message failed", text: error.message }));  // clear error, never a made-up answer
    if (!input.value) { input.value = content; autosize(); }                           // keep the text to edit and retry
    if (createdChat) {                       // don't leave an empty chat behind when the first message fails
      state.chatId = null;
      api(`/chats/${createdChat.id}`, { method: "DELETE" }).catch(() => {});
    }
  } finally {
    clearInterval(pending.timer);
    state.sending = false;
    updateJumpButton();
    $("send-button").disabled = false;
    $("messages").scrollTop = $("messages").scrollHeight;
  }
}

// ------------------------------------------------------------------ attachments and @ references (chips)

function chip(label, onRemove) {
  return el("span", { class: "chip" }, label,
    el("button", { type: "button", "aria-label": "Remove", onclick: onRemove }, icon("x")));
}

function renderChips() {
  const chips = [];
  for (const id of state.attached) {
    const doc = state.documents.find((d) => d.id === id);
    if (doc) chips.push(chip(`PDF: ${doc.filename}`, () => { state.attached.delete(id); renderChips(); }));
  }
  state.references.forEach((ref, index) => {
    chips.push(chip(`@ ${ref.title}`, () => { state.references.splice(index, 1); renderChips(); }));
  });
  $("chips").replaceChildren(...chips);
  const count = state.attached.size;
  $("scope-chip").textContent = count ? `Using ${count} attached PDF${count === 1 ? "" : "s"}`
    : state.documents.length === 1 ? "Using your 1 PDF" : state.documents.length ? `Using all ${state.documents.length} PDFs` : "No PDFs yet";
  $("composer-hint").textContent = state.attached.size
    ? "The answer will come only from the attached PDFs."
    : "Without attachments the answer uses all your PDFs.";
}

function openAttach() {
  const list = $("attach-list");
  if (!state.documents.length) {
    list.replaceChildren(el("li", { class: "muted", text: "No PDFs yet. Upload one from \"My PDFs\"." }));
  } else {
    list.replaceChildren(...state.documents.map((doc) => {
      const box = el("input", { type: "checkbox" });
      box.checked = state.attached.has(doc.id);
      box.addEventListener("change", () => {
        if (box.checked) state.attached.add(doc.id); else state.attached.delete(doc.id);
        renderChips();
      });
      return el("li", {}, el("label", {}, box, el("span", { class: "title", text: doc.filename })));
    }));
  }
  $("attach-dialog").showModal();
}

let searchTimer;
function openReferences() {
  if (!state.google.connected) {
    toast(state.google.configured ? "Connect your Google account first." : "Google isn't set up on this server.");
    return;
  }
  $("reference-query").value = "";
  $("reference-results").replaceChildren();
  $("reference-dialog").showModal();
  $("reference-query").focus();
  searchReferences();
}

function selectKind(kind) {
  state.referenceKind = kind;
  document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.kind === kind));
  searchReferences();
}

async function searchReferences() {
  const query = $("reference-query").value.trim();
  const status = $("reference-status");
  status.textContent = "Searching...";
  try {
    const results = await api(`/references/search?kind=${state.referenceKind}&q=${encodeURIComponent(query || "*")}`);
    status.textContent = results.length ? "" : "Nothing found.";
    $("reference-results").replaceChildren(...results.map((item) => el("li", {},
      el("div", { class: "grow" }, el("div", { class: "title", text: item.title }),
        el("div", { class: "muted small", text: item.subtitle })),
      el("button", { type: "button", text: "Add", onclick: () => addReference(item) }))));
  } catch (error) {
    status.textContent = error.message;
    $("reference-results").replaceChildren();
  }
}

function addReference(item) {
  if (state.references.some((r) => r.uri === item.uri)) return;
  if (state.references.length >= 5) { toast("At most 5 @ references per message."); return; }
  state.references.push({ uri: item.uri, title: item.title, kind: item.kind });
  renderChips();
  $("reference-dialog").close();
  $("message-input").focus();
}

// ------------------------------------------------------------------ / commands (the MCP server's prompts)
// Typing "/" at the start of the chat box opens the list. A command fills the box with a ready-made request
// that you can read and change before sending.

const commands = { list: null, open: false, items: [], active: 0, form: null };

function commandMenu() { return $("command-menu"); }

function closeCommandMenu() {
  commands.open = false;
  commands.form = null;
  commandMenu().classList.add("hidden");
  commandMenu().replaceChildren();
}

async function loadCommands() {
  if (commands.list) return commands.list;
  commands.list = await api("/prompts");
  return commands.list;
}

async function openCommandMenu(filter) {
  commands.open = true;
  commands.form = null;
  commandMenu().classList.remove("hidden");
  if (!commands.list) commandMenu().replaceChildren(el("div", { class: "command-empty", text: "Loading commands..." }));
  try {
    await loadCommands();
  } catch (error) {
    if (commands.open) commandMenu().replaceChildren(el("div", { class: "command-empty", text: error.message }));
    return;
  }
  if (!commands.open || commands.form) return;
  const word = filter.toLowerCase();
  commands.items = commands.list.filter((c) => c.name.startsWith(word) || c.title.toLowerCase().includes(word));
  commands.active = 0;
  renderCommandList();
}

function renderCommandList() {
  const menu = commandMenu();
  if (!commands.items.length) {
    menu.replaceChildren(el("div", { class: "command-empty", text: "No command with that name." }));
    return;
  }
  menu.replaceChildren(
    el("div", { class: "command-head" }, el("strong", { text: "Commands" }), "ready-made requests from the MCP server"),
    ...commands.items.map((command, index) => el("button", {
      type: "button", class: `command-item${index === commands.active ? " active" : ""}`,
      onmousedown: (event) => event.preventDefault(),           // keep the focus in the chat box
      onclick: () => chooseCommand(command),
    }, el("span", { class: "command-name", text: `/${command.name}` }),
      el("span", { class: "command-text" }, el("span", { class: "command-title", text: command.title }),
        el("span", { class: "command-desc", text: command.description })))));
  menu.querySelector(".command-item.active")?.scrollIntoView({ block: "nearest" });
}

function chooseCommand(command) {
  if (!command.arguments.length) { useCommand(command, {}); return; }
  commands.form = command;
  const label = (name) => name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, " ");
  const fields = command.arguments.map((arg) => {
    const input = el("input", { type: "text", maxlength: "500", "data-name": arg.name, placeholder: arg.description || "" });
    return el("label", {}, el("span", {}, label(arg.name), arg.required ? "" : el("span", { class: "muted", text: " (optional)" })), input);
  });
  const status = el("div", { class: "command-desc" });
  const submit = () => {
    const values = {};
    for (const field of fields) {
      const input = field.querySelector("input");
      if (input.value.trim()) values[input.dataset.name] = input.value.trim();
    }
    const missing = command.arguments.find((arg) => arg.required && !values[arg.name]);
    if (missing) { status.textContent = `Please fill in "${label(missing.name)}".`; return; }
    useCommand(command, values, status);
  };
  const form = el("div", {
    class: "command-form",
    onkeydown: (event) => {
      if (event.key === "Enter") { event.preventDefault(); submit(); }
      if (event.key === "Escape") { event.preventDefault(); closeCommandMenu(); $("message-input").focus(); }
    },
  }, ...fields, status, el("div", { class: "command-actions" },
    el("button", { type: "button", text: "Back", onclick: () => { $("message-input").focus(); openCommandMenu(command.name); } }),
    el("button", { type: "button", class: "primary", text: "Insert", onclick: submit })));
  commandMenu().replaceChildren(
    el("div", { class: "command-head" }, el("strong", { text: `/${command.name}` }), command.description), form);
  fields[0].querySelector("input").focus();
}

async function useCommand(command, values, status) {
  if (status) status.textContent = "Filling in...";
  try {
    const result = await api(`/prompts/${command.name}`, { method: "POST", body: { arguments: values } });
    closeCommandMenu();
    const input = $("message-input");
    const typed = input.value.trim();               // keep text the user wrote, unless it is just the "/name" they typed
    input.value = !typed || /^\/[a-z0-9_]*$/i.test(typed) ? result.text : `${typed}

${result.text}`;
    autosize();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  } catch (error) {
    if (status) status.textContent = error.message; else toast(error.message);
  }
}

function commandKeys(event) {
  if (!commands.open || commands.form || !commands.items.length) {
    if (commands.open && event.key === "Escape") { event.preventDefault(); closeCommandMenu(); return true; }
    return false;
  }
  const count = commands.items.length;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    commands.active = (commands.active + (event.key === "ArrowDown" ? 1 : count - 1)) % count;
    renderCommandList();
  } else if (event.key === "Enter" || event.key === "Tab") {
    chooseCommand(commands.items[commands.active]);
  } else if (event.key === "Escape") {
    closeCommandMenu();
  } else {
    return false;
  }
  event.preventDefault();
  return true;
}

function watchForCommand(input) {
  const match = /^\/([a-z0-9_]*)$/i.exec(input.value);
  if (match) openCommandMenu(match[1]);
  else if (commands.open && !commands.form) closeCommandMenu();
}

// ------------------------------------------------------------------ documents

async function loadDocuments() {
  state.documents = await api("/documents");
  for (const id of [...state.attached]) if (!state.documents.some((d) => d.id === id)) state.attached.delete(id);
  $("doc-count").textContent = state.documents.length || "";
  renderDocuments();
  renderChips();
}

function renderDocuments() {
  const list = $("document-list");
  if (!state.documents.length) {
    list.replaceChildren(el("li", { class: "muted", text: "No PDFs yet." }));
    return;
  }
  list.replaceChildren(...state.documents.map((doc) => el("li", {},
    el("span", { class: "file-icon" }, icon("file")),
    el("div", { class: "grow" }, el("div", { class: "title", text: doc.filename }),
      el("div", { class: "muted small", text: `${plural(doc.page_count, "page")} · ${plural(doc.chunk_count, "chunk")} · ${kb(doc.size_bytes)}` })),
    el("button", { type: "button", text: "View", onclick: () => viewPdf(doc.id, doc.filename) }),
    el("button", { type: "button", class: "danger", text: "Delete", onclick: () => deleteDocument(doc) }))));
}

async function uploadPdf(event) {
  event.preventDefault();
  const file = $("upload-input").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  $("upload-status").textContent = `Uploading and indexing ${file.name}...`;
  try {
    const doc = await api("/documents", { method: "POST", form });
    $("upload-status").textContent = `${doc.filename}: ${doc.page_count} pages, ${doc.chunk_count} chunks stored.`;
    $("upload-form").reset();
    $("upload-name").textContent = "Choose a PDF (up to 20 MB)";
    await loadDocuments();
    if (!state.chatId) renderMessages([]);
  } catch (error) {
    $("upload-status").textContent = error.message;
  }
}

async function deleteDocument(doc) {
  if (!confirm(`Delete ${doc.filename}?`)) return;
  try {
    await api(`/documents/${doc.id}`, { method: "DELETE" });
    await loadDocuments();
  } catch (error) { toast(error.message); }
}

let pdfUrl;
async function viewPdf(documentId, filename) {
  try {
    const response = await api(`/documents/${documentId}/file`, { raw: true });
    if (pdfUrl) URL.revokeObjectURL(pdfUrl);
    pdfUrl = URL.createObjectURL(await response.blob());
    $("pdf-title").textContent = filename;
    $("pdf-frame").src = pdfUrl;
    $("pdf-dialog").showModal();
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ Google

async function loadGoogle() {
  state.google = await api("/google/status");
  const button = $("google-button");
  button.disabled = !state.google.configured;
  button.classList.toggle("connected", state.google.connected);
  button.title = state.google.connected ? "Click to disconnect" : "";
  $("google-label").textContent = !state.google.configured ? "Google not set up"
    : state.google.connected ? (state.google.google_email || "Google connected") : "Connect Google";
}

async function googleButton() {
  closeDrawer();
  try {
    if (state.google.connected) {
      if (!confirm("Disconnect your Google account?")) return;
      await api("/google/connect", { method: "DELETE" });
      await loadGoogle();
      toast("Google account disconnected.");
    } else {
      await openGoogle("/google/connect");
    }
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ usage log

async function openUsage() {
  closeDrawer();
  try {
    const rows = await api("/usage?limit=30");
    $("usage-list").replaceChildren(...(rows.length ? rows.map((row) => {
      const llm = row.llm_calls.map((c) => `${c.purpose} ${Math.round(c.ms)} ms${c.ok ? "" : " (failed)"}`).join(", ");
      const tools = row.tool_calls.map((c) => `${c.name}${c.ok ? "" : " (failed)"}`).join(", ");
      return el("li", {}, el("div", { class: "grow" },
        el("div", {}, el("span", { class: row.success ? "status-dot" : "status-dot bad" }),
          `${new Date(row.started_at).toLocaleString()} · ${(row.duration_ms / 1000).toFixed(1)} s`),
        el("div", { class: "usage-calls", text: `LLM: ${llm || "none"}${tools ? ` · tools: ${tools}` : ""}` }),
        row.error ? el("div", { class: "usage-calls danger", text: row.error }) : null));
    }) : [el("li", { class: "muted", text: "No requests yet." })]));
    $("usage-dialog").showModal();
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ start

async function startApp() {
  show("auth-view", false);
  show("app-view", true);
  $("account-email").textContent = state.email;
  $("account-avatar").textContent = (state.email || "?")[0];
  await Promise.all([loadDocuments(), loadChats(), loadGoogle()]);
  newChat();
}

function bind() {
  $("auth-form").addEventListener("submit", submitAuth);
  $("auth-toggle").addEventListener("click", () => setAuthMode(!state.registering));
  $("google-sign-in").addEventListener("click", googleSignIn);
  $("account-button").addEventListener("click", (e) => toggleMenu("account-menu", e));
  $("chat-menu-button").addEventListener("click", (e) => toggleMenu("chat-menu", e));
  document.addEventListener("click", closeMenus);
  $("logout").addEventListener("click", () => signOut());
  $("delete-account").addEventListener("click", deleteAccount);
  $("sidebar-open").addEventListener("click", openDrawer);
  $("sidebar-close").addEventListener("click", closeDrawer);
  $("backdrop").addEventListener("click", closeDrawer);
  $("new-chat").addEventListener("click", newChat);
  $("chat-search").addEventListener("input", renderChatList);
  $("rename-chat").addEventListener("click", renameChat);
  $("delete-chat").addEventListener("click", deleteChat);
  $("composer").addEventListener("submit", sendMessage);
  $("message-input").addEventListener("keydown", (event) => {
    if (commandKeys(event)) return;
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); $("composer").requestSubmit(); }
  });
  $("message-input").addEventListener("input", (event) => {
    autosize();
    watchForCommand(event.target);
    // Typing "@" at the start of a word opens the reference picker.
    const input = event.target;
    const before = input.value.slice(0, input.selectionStart);
    if (event.data === "@" && /(^|\s)@$/.test(before)) {
      input.value = before.slice(0, -1) + input.value.slice(input.selectionStart);
      openReferences();
    }
  });
  $("attach-button").addEventListener("click", openAttach);
  $("at-button").addEventListener("click", openReferences);
  $("slash-button").addEventListener("click", () => {
    const input = $("message-input");
    if (commands.open) { closeCommandMenu(); input.focus(); return; }
    if (!input.value.trim()) input.value = "/";
    input.focus();
    if (/^\/[a-z0-9_]*$/i.test(input.value)) watchForCommand(input); else openCommandMenu("");
  });
  document.addEventListener("click", (event) => {
    if (commands.open && !event.target.closest(".composer-card")) closeCommandMenu();
  });
  $("open-documents").addEventListener("click", () => { closeDrawer(); renderDocuments(); $("documents-dialog").showModal(); });
  $("upload-input").addEventListener("change", () => {
    const file = $("upload-input").files[0];
    $("upload-name").textContent = file ? file.name : "Choose a PDF (up to 20 MB)";
  });
  $("upload-form").addEventListener("submit", uploadPdf);
  $("google-button").addEventListener("click", googleButton);
  $("open-usage").addEventListener("click", openUsage);
  $("reference-query").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(searchReferences, 300); });
  document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => selectKind(tab.dataset.kind)));
  document.querySelectorAll("dialog .close").forEach((button) =>
    button.addEventListener("click", () => button.closest("dialog").close()));
  $("pdf-dialog").addEventListener("close", () => { $("pdf-frame").removeAttribute("src"); });
}

async function init() {
  bind();
  const params = new URLSearchParams(location.search);
  const google = params.get("google");
  const loginCode = params.get("login");
  // Only when the popup was blocked does Google's result arrive in this page's address.
  if (google || loginCode) history.replaceState(null, "", "/");   // the one-time code leaves the address bar at once
  if (google) {
    toast({ connected: "Google account connected.", cancelled: "Google sign-in cancelled.",
      error: "Connecting Google failed. Please try again.",
      "login-error": "Signing in with Google failed. Please try again." }[google] || "");
  }
  if (loginCode) {
    try { await finishGoogleSignIn(loginCode); } catch (error) { toast(error.message); }
  }
  if (!state.token) { showGoogleSignIn(); show("auth-view", true); return; }
  try { await startApp(); } catch (_) { signOut(); }
}

// The start-up screen stays until both the logo animation (about 3 s) and the first load have finished.
function hideSplash() {
  const splash = $("splash");
  splash.classList.add("splash-out");
  setTimeout(() => splash.remove(), 400);
}
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const splashTime = new Promise((resolve) => setTimeout(resolve, reducedMotion ? 600 : 3100));
Promise.all([init().catch(() => {}), splashTime]).then(hideSplash);

// A shorter placeholder on phones so it fits on one line.
const phoneQuery = window.matchMedia("(max-width: 820px)");
function fitPlaceholder() {
  document.getElementById("message-input").placeholder = phoneQuery.matches
    ? "Ask about your PDFs, or type @ or /"
    : "Ask about your PDFs, type @ to add a Google Doc, Sheet or email, or / for commands";
}
phoneQuery.addEventListener("change", fitPlaceholder);
fitPlaceholder();

// The round button above the composer: it shows when you have scrolled up, and jumps back to the latest message.
function updateJumpButton() {
  const box = $("messages");
  const awayFromBottom = box.scrollHeight - box.scrollTop - box.clientHeight > 120;
  $("jump-button").classList.toggle("hidden", !awayFromBottom);
  $("jump-button").classList.toggle("busy", state.sending);
}
$("messages").addEventListener("scroll", updateJumpButton);
$("jump-button").addEventListener("click", () => $("messages").scrollTo({ top: $("messages").scrollHeight, behavior: "smooth" }));
new MutationObserver(updateJumpButton).observe($("messages"), { childList: true, subtree: true });
