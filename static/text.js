"use strict";
const $ = selector => document.querySelector(selector);
const token = $('meta[name="text-token"]').content;
const conversation = $("#conversation");
const input = $("#text-input");
let session = "";
let latestId = 0;
let refreshing = false;
let sending = false;

function feedback(message, error = false) {
  $("#text-feedback").textContent = message;
  $("#text-feedback").classList.toggle("text-error", error);
  $("#text-feedback").hidden = false;
}

async function copyText(text, field) {
  try {
    if (!navigator.clipboard) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(text);
    feedback("已複製。");
  } catch (_) {
    // LAN HTTP often has no Clipboard API. Keep a native, selectable fallback.
    const temporary = !field;
    if (temporary) {
      field = document.createElement("textarea");
      field.className = "copy-fallback";
      field.value = text;
      field.readOnly = true;
      document.body.append(field);
    }
    field.focus();
    field.select();
    field.setSelectionRange(0, field.value.length);
    let copied = false;
    try { copied = document.execCommand("copy"); } catch (_) { /* Manual selection below. */ }
    if (temporary) field.remove();
    if (copied) feedback("已複製。");
    else if (!temporary) feedback("已選取網址，請使用系統的複製功能。");
    else {
      $("#copy-content").value = text;
      $("#copy-dialog").showModal();
      $("#copy-content").focus();
      $("#copy-content").select();
    }
  }
}

// A selectable dialog supports copying on browsers that block both copy APIs.
const dialog = document.createElement("dialog");
dialog.id = "copy-dialog";
dialog.className = "copy-dialog";
const copyLabel = document.createElement("label");
copyLabel.htmlFor = "copy-content";
copyLabel.textContent = "請選取文字，使用系統的複製功能。";
const copyContent = document.createElement("textarea");
copyContent.id = "copy-content";
copyContent.readOnly = true;
copyContent.rows = 8;
const closeCopy = document.createElement("button");
closeCopy.type = "button";
closeCopy.className = "copy-button";
closeCopy.textContent = "關閉";
closeCopy.addEventListener("click", () => dialog.close());
dialog.append(copyLabel, copyContent, closeCopy);
document.body.append(dialog);

function appendMessage(message) {
  const article = document.createElement("article");
  article.className = "text-message";
  article.dataset.id = message.id;
  const heading = document.createElement("div");
  heading.className = "message-heading";
  const sender = document.createElement("strong");
  sender.textContent = message.sender;
  const time = document.createElement("time");
  const date = new Date(message.created_at * 1000);
  time.dateTime = date.toISOString();
  time.textContent = date.toLocaleString("zh-TW", {hour12: false});
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "copy-button";
  copy.textContent = "複製文字";
  copy.addEventListener("click", () => copyText(message.text));
  heading.append(sender, time, copy);
  const body = document.createElement("p");
  body.className = "message-text";
  body.dir = "auto";
  body.textContent = message.text;
  article.append(heading, body);
  conversation.append(article);
}

async function refreshText() {
  if (refreshing) return;
  refreshing = true;
  try {
    const query = new URLSearchParams({after: String(latestId), session});
    const response = await fetch(`/api/text?${query}`, {signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error("無法更新對話");
    const data = await response.json();
    const atBottom = conversation.scrollHeight - conversation.scrollTop - conversation.clientHeight < 80;
    const reset = session !== data.session;
    if (reset) conversation.querySelectorAll(".text-message").forEach(item => item.remove());
    for (const item of conversation.querySelectorAll(".text-message")) {
      if (Number(item.dataset.id) < data.oldest_id) item.remove();
    }
    for (const message of data.messages) appendMessage(message);
    $("#text-empty").hidden = data.latest_id > 0;
    latestId = data.latest_id;
    session = data.session;
    if (atBottom || reset) conversation.scrollTop = conversation.scrollHeight;
    $("#text-connection").textContent = "已連線 · 每 2 秒同步";
  } catch (_) {
    $("#text-connection").textContent = "連線中斷 · 正在重試";
  } finally {
    refreshing = false;
  }
}

$("#text-link").value = new URL($("#text-link").value, window.location.origin).href;
$("#copy-text-link").addEventListener("click", () => copyText($("#text-link").value, $("#text-link")));
$("#refresh-text").addEventListener("click", refreshText);
try { $("#text-sender").value = localStorage.getItem("lan-drop-sender") || ""; } catch (_) { /* Storage may be disabled. */ }
input.addEventListener("input", () => { $("#text-length").textContent = `${input.value.length.toLocaleString("zh-TW")} / 20,000`; });
input.addEventListener("keydown", event => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
    event.preventDefault();
    $("#text-form").requestSubmit();
  }
});
$("#text-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (sending) return;
  const text = input.value;
  if (!text.trim()) { feedback("請先輸入要傳送的文字。", true); input.focus(); return; }
  const sender = $("#text-sender").value.trim() || "訪客";
  sending = true;
  $("#send-text").disabled = true;
  $("#send-text").textContent = "傳送中…";
  try {
    const response = await fetch("/api/text", {
      method: "POST", headers: {"Content-Type": "application/json", "X-Text-Token": token},
      body: JSON.stringify({text, sender}), signal: AbortSignal.timeout(10000)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "傳送失敗，請稍後再試。");
    if (input.value === text) { input.value = ""; input.dispatchEvent(new Event("input")); }
    try { localStorage.setItem("lan-drop-sender", sender); } catch (_) { /* Storage may be disabled. */ }
    feedback("文字已傳送，其他裝置會自動更新。");
    await refreshText();
  } catch (error) {
    feedback(error.name === "TimeoutError" || error.name === "TypeError" ? "連線中斷，文字已保留；請先查看對話確認是否送達，再重試。" : error.message, true);
  } finally {
    sending = false;
    $("#send-text").disabled = false;
    $("#send-text").textContent = "傳送文字 ↑";
  }
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshText(); });
document.addEventListener("lan-drop:tab-change", event => {
  if (event.detail === "text-transfer") {
    conversation.scrollTop = conversation.scrollHeight;
    refreshText();
  }
});
refreshText();
setInterval(() => { if (!document.hidden) refreshText(); }, 2000);
