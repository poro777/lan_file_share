// Shared text conversation: newest message on top, the page grows instead of an inner scroll area.
import {$, meta, t, LANG, copyText, dateTime} from "/static/common.js";

const token = meta("client-token");
const conversation = $("#conversation");
const input = $("#text-input");
const senderInput = $("#text-sender");
let session = "";
let latestId = 0;
let refreshing = false;
let sending = false;

function feedback(message, error = false) {
  const box = $("#text-feedback");
  box.textContent = message;
  box.classList.toggle("text-error", error);
  box.hidden = !message;
}

function messageElement(message, fresh) {
  const article = document.createElement("article");
  article.className = fresh ? "panel text-message fresh" : "panel text-message";
  article.dataset.id = message.id;
  const heading = document.createElement("div");
  heading.className = "message-heading";
  const sender = document.createElement("strong");
  sender.textContent = message.sender;
  const time = document.createElement("time");
  time.dateTime = new Date(message.created_at * 1000).toISOString();
  time.textContent = dateTime(message.created_at);
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "copy-button";
  copy.textContent = t("copy");
  copy.setAttribute("aria-label", t("copy_message_label", {sender: message.sender}));
  copy.addEventListener("click", () => copyText(message.text, t("message_copied")));
  heading.append(sender, time, copy);
  const body = document.createElement("p");
  body.className = "message-text";
  body.dir = "auto";
  body.textContent = message.text;
  article.append(heading, body);
  return article;
}

async function refreshText() {
  if (refreshing) return;
  refreshing = true;
  try {
    const query = new URLSearchParams({after: String(latestId), session});
    const response = await fetch(`/api/text?${query}`, {cache: "no-store", signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error("refresh failed");
    const data = await response.json();
    const reset = session !== data.session;
    if (reset) conversation.querySelectorAll(".text-message").forEach(item => item.remove());
    for (const item of conversation.querySelectorAll(".text-message")) {
      if (Number(item.dataset.id) < data.oldest_id) item.remove();
    }
    // Messages arrive oldest-first; prepending each one leaves the newest on top.
    for (const message of data.messages) conversation.prepend(messageElement(message, !reset && latestId > 0));
    $("#text-empty").hidden = data.latest_id > 0;
    latestId = data.latest_id;
    session = data.session;
    $("#text-connection").textContent = t("text_connected");
  } catch (_) {
    $("#text-connection").textContent = t("text_retrying");
  } finally {
    refreshing = false;
  }
}

try { senderInput.value = localStorage.getItem("lan-drop-sender") || document.body.dataset.sender || ""; }
catch (_) { senderInput.value = document.body.dataset.sender || ""; }

input.addEventListener("input", () => { $("#text-length").textContent = `${input.value.length.toLocaleString(LANG)} / 20,000`; });
// PC (mouse/trackpad): Enter sends, Shift+Enter adds a line. Touch keyboards keep Enter as a newline.
const desktop = window.matchMedia("(pointer: fine)").matches;
if (desktop) $("#text-help-keys").textContent = t("keys_desktop");
input.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
  if ((desktop && !event.shiftKey) || event.ctrlKey || event.metaKey) {
    event.preventDefault();
    $("#text-form").requestSubmit();
  }
});

$("#text-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (sending) return;
  const text = input.value;
  if (!text.trim()) { feedback(t("text_required"), true); input.focus(); return; }
  const sender = senderInput.value.trim() || t("sender_default");
  sending = true;
  $("#send-text").disabled = true;
  feedback("");
  try {
    const response = await fetch("/api/text", {
      method: "POST", headers: {"Content-Type": "application/json", "X-Client-Token": token},
      body: JSON.stringify({text, sender}), signal: AbortSignal.timeout(10000)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || t("send_failed"));
    if (input.value === text) { input.value = ""; input.dispatchEvent(new Event("input")); }
    try { localStorage.setItem("lan-drop-sender", sender); } catch (_) { /* Storage may be disabled. */ }
    await refreshText();
    input.focus();
  } catch (error) {
    feedback(error.name === "TimeoutError" || error.name === "TypeError"
      ? t("send_lost") : error.message, true);
  } finally {
    sending = false;
    $("#send-text").disabled = false;
  }
});

document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshText(); });
document.addEventListener("lan-drop:tab", event => { if (event.detail === "text-transfer") refreshText(); });
refreshText();
setInterval(() => { if (!document.hidden) refreshText(); }, 2000);
