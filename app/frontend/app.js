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

let toastTimer;
function toast(message) {
  const box = $("toast");
  box.textContent = message;
  box.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 4500);
}

const show = (id, visible) => $(id).classList.toggle("hidden", !visible);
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
      out.push("<table><thead><tr>" + head.map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>" +
        rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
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

// ------------------------------------------------------------------ sign in

function setAuthMode(registering) {
  state.registering = registering;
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

function signOut(message) {
  state.token = ""; state.email = ""; state.chatId = null;
  sessionStorage.removeItem("kf_token");
  sessionStorage.removeItem("kf_email");
  show("app-view", false);
  show("auth-view", true);
  setAuthMode(false);
  if (message) toast(message);
}

async function deleteAccount() {
  const password = prompt("This deletes your account, PDFs, chats and Google connection. Enter your password to confirm:");
  if (!password) return;
  try {
    await api("/auth/me", { method: "DELETE", body: { password } });
    signOut("Your account was deleted.");
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ chats

async function loadChats() {
  state.chats = await api("/chats");
  renderChatList();
}

function renderChatList() {
  const list = $("chat-list");
  list.replaceChildren(...state.chats.map((chat) => el("button", {
    class: chat.id === state.chatId ? "active" : "", title: chat.title, text: chat.title,
    onclick: () => openChat(chat.id),
  })));
}

function setChatHeader(title) {
  $("chat-title").textContent = title || "New chat";
  $("rename-chat").disabled = $("delete-chat").disabled = !state.chatId;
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
  renderChatList();
  setChatHeader("New chat");
  renderMessages([]);
  $("message-input").focus();
}

async function renameChat() {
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
  if (!state.chatId || !confirm("Delete this chat?")) return;
  try {
    await api(`/chats/${state.chatId}`, { method: "DELETE" });
    await loadChats();
    newChat();
  } catch (error) { toast(error.message); }
}

function renderMessages(messages) {
  const box = $("messages");
  if (!messages.length) {
    const hint = state.documents.length
      ? `Ask anything about your ${state.documents.length} PDF${state.documents.length === 1 ? "" : "s"}.`
      : "Upload a PDF from \"My PDFs\" to start, or ask about your Gmail and Google Docs.";
    box.replaceChildren(el("div", { class: "empty" },
      el("h3", { text: "Start a conversation" }), el("p", { class: "muted", text: hint })));
    return;
  }
  box.replaceChildren(...messages.map(messageNode));
  box.scrollTop = box.scrollHeight;
}

function messageNode(message) {
  const node = el("div", { class: `message ${message.role}` });
  if (message.role === "assistant") {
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
  for (const source of message.sources || []) {
    meta.append(el("button", {
      class: "badge", type: "button", title: source.snippet, text: `${source.filename} p.${source.page}`,
      onclick: () => viewPdf(source.document_id, source.filename),
    }));
  }
  for (const call of message.tool_calls || []) {
    meta.append(el("span", { class: "badge", text: `tool: ${call.name}${call.ok ? "" : " (failed)"}` }));
  }
  if (meta.childElementCount) node.append(meta);
  return node;
}

async function sendMessage(event) {
  event.preventDefault();
  if (state.sending) return;
  const input = $("message-input");
  const content = input.value.trim();
  if (!content) return;
  state.sending = true;
  $("send-button").disabled = true;
  const box = $("messages");
  if (box.querySelector(".empty")) box.replaceChildren();
  const attachments = [...state.attached];
  const references = state.references.map((r) => ({ uri: r.uri, title: r.title }));
  box.append(messageNode({ role: "user", content, attachments, references }));
  const pending = el("div", { class: "message assistant pending", text: "Thinking..." });
  box.append(pending);
  box.scrollTop = box.scrollHeight;
  try {
    if (!state.chatId) {
      const chat = await api("/chats", { method: "POST", body: {} });
      state.chatId = chat.id;
    }
    const result = await api(`/chats/${state.chatId}/messages`, {
      method: "POST", body: { content, document_ids: attachments, references },
    });
    pending.replaceWith(messageNode(result.assistant_message));
    input.value = "";
    state.attached.clear();
    state.references = [];
    renderChips();
    setChatHeader(result.chat.title);
    await loadChats();
  } catch (error) {
    pending.className = "message assistant failed";
    pending.textContent = error.message;   // clear error, never a made-up answer
  } finally {
    state.sending = false;
    $("send-button").disabled = false;
    box.scrollTop = box.scrollHeight;
  }
}

// ------------------------------------------------------------------ attachments and @ references (chips)

function renderChips() {
  const chips = [];
  for (const id of state.attached) {
    const doc = state.documents.find((d) => d.id === id);
    if (!doc) continue;
    chips.push(el("span", { class: "chip" }, `PDF: ${doc.filename}`,
      el("button", { type: "button", "aria-label": "Remove", text: "x",
        onclick: () => { state.attached.delete(id); renderChips(); } })));
  }
  state.references.forEach((ref, index) => {
    chips.push(el("span", { class: "chip" }, `@ ${ref.title}`,
      el("button", { type: "button", "aria-label": "Remove", text: "x",
        onclick: () => { state.references.splice(index, 1); renderChips(); } })));
  });
  $("chips").replaceChildren(...chips);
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

// ------------------------------------------------------------------ documents

async function loadDocuments() {
  state.documents = await api("/documents");
  for (const id of [...state.attached]) if (!state.documents.some((d) => d.id === id)) state.attached.delete(id);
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
    el("div", { class: "grow" }, el("div", { class: "title", text: doc.filename }),
      el("div", { class: "muted small", text: `${doc.page_count} pages, ${doc.chunk_count} chunks, ${kb(doc.size_bytes)}` })),
    el("button", { type: "button", text: "View", onclick: () => viewPdf(doc.id, doc.filename) }),
    el("button", { type: "button", class: "danger", text: "Delete", onclick: () => deleteDocument(doc) }))));
}

async function uploadPdf(event) {
  event.preventDefault();
  const file = $("upload-input").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  $("upload-status").textContent = `Uploading ${file.name}...`;
  try {
    const doc = await api("/documents", { method: "POST", form });
    $("upload-status").textContent = `${doc.filename}: ${doc.page_count} pages, ${doc.chunk_count} chunks stored.`;
    $("upload-form").reset();
    await loadDocuments();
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
  button.textContent = !state.google.configured ? "Google not set up on server"
    : state.google.connected ? `Google: ${state.google.google_email || "connected"} (disconnect)`
    : "Connect Google Account";
}

async function googleButton() {
  try {
    if (state.google.connected) {
      if (!confirm("Disconnect your Google account?")) return;
      await api("/google/connect", { method: "DELETE" });
      await loadGoogle();
      toast("Google account disconnected.");
    } else {
      const { url } = await api("/google/connect", { method: "POST" });
      window.location.assign(url);
    }
  } catch (error) { toast(error.message); }
}

// ------------------------------------------------------------------ usage log

async function openUsage() {
  try {
    const rows = await api("/usage?limit=30");
    $("usage-list").replaceChildren(...(rows.length ? rows.map((row) => {
      const llm = row.llm_calls.map((c) => `${c.purpose} ${Math.round(c.ms)}ms${c.ok ? "" : " failed"}`).join(", ");
      const tools = row.tool_calls.map((c) => `${c.name}${c.ok ? "" : " failed"}`).join(", ");
      return el("li", {}, el("div", { class: "grow" },
        el("div", { text: `${new Date(row.started_at).toLocaleString()} - ${row.success ? "ok" : "failed"} - ${Math.round(row.duration_ms)} ms` }),
        el("div", { class: "usage-calls", text: `LLM: ${llm || "none"}${tools ? ` | tools: ${tools}` : ""}` }),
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
  await Promise.all([loadDocuments(), loadChats(), loadGoogle()]);
  newChat();
}

function bind() {
  $("auth-form").addEventListener("submit", submitAuth);
  $("auth-toggle").addEventListener("click", () => setAuthMode(!state.registering));
  $("logout").addEventListener("click", () => signOut());
  $("delete-account").addEventListener("click", deleteAccount);
  $("new-chat").addEventListener("click", newChat);
  $("rename-chat").addEventListener("click", renameChat);
  $("delete-chat").addEventListener("click", deleteChat);
  $("composer").addEventListener("submit", sendMessage);
  $("message-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); $("composer").requestSubmit(); }
  });
  $("message-input").addEventListener("input", (event) => {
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
  $("open-documents").addEventListener("click", () => { renderDocuments(); $("documents-dialog").showModal(); });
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
  if (google) {
    history.replaceState(null, "", "/");
    toast({ connected: "Google account connected.", cancelled: "Google connection cancelled.",
      error: "Connecting Google failed. Please try again." }[google] || "");
  }
  if (!state.token) { show("auth-view", true); return; }
  try { await startApp(); } catch (_) { signOut(); }
}

init();
