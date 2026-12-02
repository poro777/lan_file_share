// Shared helpers for the host page and the LAN client page.
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
export const meta = name => $(`meta[name="${name}"]`).content;
export const LARGE_FILE = 100 * 1024 * 1024;

// UI strings come from the server-rendered data block (language chosen from Accept-Language).
const STRINGS = JSON.parse(document.getElementById("i18n")?.textContent || "{}");
export const LANG = STRINGS.lang || "en";
export function t(key, values = {}) {
  return (STRINGS[key] ?? key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? values[name] : match));
}

export function bytes(size) {
  if (!size) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const n = Math.min(Math.floor(Math.log(size) / Math.log(1024)), units.length - 1);
  return `${(size / 1024 ** n).toFixed(n ? 1 : 0)} ${units[n]}`;
}

export function dateTime(seconds) {
  return new Date(seconds * 1000).toLocaleString(LANG.startsWith("zh") ? "zh-TW" : undefined, {hour12: false});
}

let noticeTimer;
export function notice(message, error = false) {
  const box = $("#notice");
  clearTimeout(noticeTimer);
  box.textContent = message;
  box.classList.toggle("error", error);
  box.hidden = false;
  noticeTimer = setTimeout(() => { box.hidden = true; }, error ? 8000 : 2600);
}

// A selectable dialog for browsers that block both clipboard APIs (common on LAN HTTP).
let copyDialog;
function manualCopy(text) {
  if (!copyDialog) {
    copyDialog = document.createElement("dialog");
    copyDialog.className = "copy-dialog";
    copyDialog.innerHTML = '<label for="copy-content"></label><textarea id="copy-content" rows="8" readonly></textarea><button type="button" class="copy-button"></button>';
    $("label", copyDialog).textContent = t("copy_manual");
    $("button", copyDialog).textContent = t("close");
    $("button", copyDialog).addEventListener("click", () => copyDialog.close());
    document.body.append(copyDialog);
  }
  const field = $("textarea", copyDialog);
  field.value = text;
  copyDialog.showModal();
  field.focus();
  field.select();
}

export async function copyText(text, label = t("copied")) {
  try {
    if (!navigator.clipboard || !window.isSecureContext) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(text);
    return notice(label);
  } catch (_) { /* Fall back to execCommand below. */ }
  const field = document.createElement("textarea");
  field.className = "copy-fallback";
  field.value = text;
  field.readOnly = true;
  document.body.append(field);
  field.select();
  field.setSelectionRange(0, text.length);
  let copied = false;
  try { copied = document.execCommand("copy"); } catch (_) { /* Manual copy below. */ }
  field.remove();
  if (copied) notice(label);
  else manualCopy(text);
}

// Accessible tabs synced with location.hash; emits "lan-drop:tab" with the panel id.
export function setupTabs(list) {
  const tabs = $$('[role="tab"]', list);
  const select = (tab, focus = false) => {
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
    }
    if (focus) tab.focus();
    document.dispatchEvent(new CustomEvent("lan-drop:tab", {detail: tab.getAttribute("aria-controls")}));
  };
  const fromHash = () => select(tabs.find(tab => `#${tab.dataset.hash}` === location.hash) || tabs[0]);
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => { select(tab); history.replaceState(null, "", `#${tab.dataset.hash}`); });
    tab.addEventListener("keydown", event => {
      const moves = {ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1};
      if (!(event.key in moves)) return;
      event.preventDefault();
      const next = tabs[(moves[event.key] + tabs.length) % tabs.length];
      next.click();
      next.focus();
    });
  });
  window.addEventListener("hashchange", fromHash);
  fromHash();
}

// Drag-and-drop onto a zone; folders are reported separately because browsers cannot upload them.
export function setupDropzone(zone, onFiles) {
  let depth = 0;
  zone.addEventListener("dragenter", event => { event.preventDefault(); depth++; zone.classList.add("dragging"); });
  zone.addEventListener("dragover", event => event.preventDefault());
  zone.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; zone.classList.remove("dragging"); } });
  zone.addEventListener("drop", event => {
    event.preventDefault();
    depth = 0;
    zone.classList.remove("dragging");
    const items = [...(event.dataTransfer.items || [])];
    const folders = items.filter(item => item.webkitGetAsEntry?.()?.isDirectory).map(item => item.getAsFile()?.name);
    const files = [...event.dataTransfer.files].filter(file => !folders.includes(file.name));
    onFiles(files, folders);
  });
  // Dropping outside the zone must not navigate away from the page.
  document.addEventListener("dragover", event => event.preventDefault());
  document.addEventListener("drop", event => event.preventDefault());
}

// Streams one file with progress; resolves with the server's JSON reply.
export function sendFile(url, file, headers, onProgress) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise((resolve, reject) => {
    xhr.open("POST", url);
    for (const [key, value] of Object.entries(headers)) xhr.setRequestHeader(key, value);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = event => { if (event.lengthComputable) onProgress(event.loaded / event.total); };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* Generic message below. */ }
      xhr.status === 201 ? resolve(data) : reject(new Error(data.error || t("upload_failed")));
    };
    xhr.onerror = () => reject(new Error(t("connection_lost")));
    xhr.onabort = () => reject(new Error(t("upload_cancelled")));
    xhr.send(file);
  });
  return {promise, abort: () => xhr.abort()};
}
