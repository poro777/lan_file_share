"use strict";
const $ = (selector, root = document) => root.querySelector(selector);
const adminToken = $('meta[name="admin-token"]').content;
const state = {files: [], port: 8765, address: "", xhr: null, busy: false, qrUrls: []};
let spaceQrUrl = "";
let spaceLink = "";
let noticeTimer;

const transferTabs = [...document.querySelectorAll('.host-tabs [role="tab"]')];
function selectTransferTab(tab) {
  for (const item of transferTabs) {
    const selected = item === tab;
    item.setAttribute("aria-selected", String(selected));
    item.tabIndex = selected ? 0 : -1;
    document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
  }
  const panelId = tab.getAttribute("aria-controls");
  const textSelected = panelId === "text-transfer";
  $("#transfer-eyebrow").textContent = textSelected ? "同一個連結，同一段對話。" : "一個 QR CODE，檔案就到手。";
  $("#transfer-description").textContent = textSelected
    ? "貼上文字、網址或程式碼，讓手機與電腦在同一個對話欄互通。"
    : "選擇檔案、掃描 QR Code。同一個 Wi-Fi 裡，分享就是這麼簡單。";
  document.dispatchEvent(new CustomEvent("lan-drop:tab-change", {detail: panelId}));
}
for (const [index, tab] of transferTabs.entries()) {
  tab.addEventListener("click", () => {
    selectTransferTab(tab);
    history.replaceState(null, "", `#${tab.getAttribute("aria-controls")}`);
  });
  tab.addEventListener("keydown", event => {
    let next;
    if (event.key === "ArrowRight") next = (index + 1) % transferTabs.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + transferTabs.length) % transferTabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = transferTabs.length - 1;
    else return;
    event.preventDefault();
    transferTabs[next].click();
    transferTabs[next].focus();
  });
}
function selectTabFromHash() {
  selectTransferTab(transferTabs.find(tab => `#${tab.getAttribute("aria-controls")}` === location.hash) || transferTabs[0]);
}
window.addEventListener("hashchange", selectTabFromHash);
selectTabFromHash();

function notice(message, error = false) {
  clearTimeout(noticeTimer);
  const box = $("#notice");
  box.textContent = message;
  box.classList.toggle("error", error);
  box.hidden = false;
  noticeTimer = setTimeout(() => { box.hidden = true; }, error ? 9000 : 3500);
}

async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers: {"X-Admin-Token": adminToken, ...options.headers}});
  if (!response.ok) {
    let message = "操作失敗，請稍後再試。";
    try { message = (await response.json()).error || message; } catch (_) { /* Non-JSON server response. */ }
    throw new Error(message);
  }
  return response;
}

function bytes(size) {
  if (!size) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const n = Math.min(Math.floor(Math.log(size) / Math.log(1024)), units.length - 1);
  return `${(size / 1024 ** n).toFixed(n ? 1 : 0)} ${units[n]}`;
}

async function refresh(initial = false) {
  try {
    const data = await (await api("/api/files")).json();
    state.port = data.port;
    $("#upload-location").textContent = data.upload_directory;
    const select = $("#address");
    const previous = select.value;
    const previousAddress = state.address;
    select.replaceChildren();
    for (const address of data.addresses) {
      const option = document.createElement("option");
      option.value = address;
      option.textContent = address;
      select.append(option);
    }
    if (data.addresses.includes(previous)) select.value = previous;
    state.address = select.value;
    if (!state.address) {
      select.add(new Option("未偵測到區網 IP，請檢查網路後重新啟動", ""));
      if (initial) notice("未偵測到區網 IP。請連上 Wi-Fi／網路線後重新啟動程式。", true);
    }
    const changed = JSON.stringify(state.files) !== JSON.stringify(data.files);
    state.files = data.files;
    if (changed || initial || previousAddress !== state.address) await render();
    await renderSpace();
    $("#connection").textContent = state.address ? "本機服務已就緒" : "尚未連接區網";
    $(".status").classList.toggle("offline", !state.address);
  } catch (error) {
    $("#connection").textContent = "服務已離線";
    $(".status").classList.add("offline");
    if (initial) notice("無法連線到分享程式，請重新執行 Mac 的 start.command 或 Windows 的 start.bat。", true);
  }
}

async function renderSpace() {
  $("#text-link").value = state.address ? `http://${state.address}:${state.port}/text` : "請先連接區網";
  $("#copy-text-link").disabled = !state.address;
  $("#space-count").textContent = `目前有 ${state.files.length} 個檔案可下載`;
  const link = state.address ? `http://${state.address}:${state.port}/downloads` : "";
  if (link && link === spaceLink && spaceQrUrl) return;
  spaceLink = link;
  if (spaceQrUrl) URL.revokeObjectURL(spaceQrUrl);
  spaceQrUrl = "";
  $("#space-link").value = link || "請先連接區網";
  $("#copy-space").disabled = !link;
  $("#open-space").hidden = !link;
  if (link) $("#open-space").href = link;
  else $("#open-space").removeAttribute("href");
  $("#space-qr").hidden = true;
  $("#space-qr").removeAttribute("src");
  $("#save-space-qr").hidden = true;
  const status = $("#space-qr-status");
  status.hidden = false;
  status.textContent = link ? "正在產生 QR Code…" : "連上區網後，即可產生下載空間 QR Code。";
  if (!link) return;
  try {
    const blob = await (await api(`/downloads/qr?host=${encodeURIComponent(state.address)}`)).blob();
    if (link !== spaceLink) return;
    spaceQrUrl = URL.createObjectURL(blob);
    $("#space-qr").src = spaceQrUrl;
    $("#space-qr").hidden = false;
    $("#save-space-qr").href = spaceQrUrl;
    $("#save-space-qr").hidden = false;
    status.hidden = true;
  } catch (_) {
    if (link === spaceLink) status.textContent = "QR Code 暫時無法產生，請複製網址或稍後重試。";
  }
}

async function render() {
  for (const url of state.qrUrls) URL.revokeObjectURL(url);
  state.qrUrls = [];
  const container = $("#shares");
  container.replaceChildren();
  $("#empty-state").hidden = state.files.length > 0;
  $("#share-count").textContent = `${state.files.length} 個分享`;
  for (const file of [...state.files].reverse()) {
    const card = $("#share-template").content.firstElementChild.cloneNode(true);
    $(".file-name", card).textContent = file.name;
    $(".file-name", card).title = file.name;
    const kind = {direct: "直接讀取原始檔案", folder: "資料夾 ZIP 快照", upload: "本機暫存副本", saved: "區網上傳 · 已永久保存"}[file.kind] || "已準備好分享";
    $(".file-meta", card).textContent = `${bytes(file.size)} · ${kind}`;
    const link = state.address ? `http://${state.address}:${state.port}/s/${file.token}` : "請先連接區網";
    const input = $(".share-link", card);
    input.value = link;
    $(".expiry-note", card).textContent = file.expires_at
      ? `有效至 ${new Date(file.expires_at * 1000).toLocaleString("zh-TW", {hour12: false})} · 關閉程式也會結束分享`
      : "分享持續至程式關閉 · 持有連結的人皆可下載";
    if (file.kind === "direct") $(".expiry-note", card).textContent += " · 原始檔案變更或移動後，需重新分享";
    if (file.kind === "saved") $(".expiry-note", card).textContent += " · 停止分享後檔案仍保留";
    $(".copy-button", card).addEventListener("click", async () => {
      if (!state.address) return notice("請先連接區網。", true);
      try {
        if (!navigator.clipboard) throw new Error("Clipboard unavailable");
        await navigator.clipboard.writeText(link);
        notice("下載網址已複製。");
      } catch (_) {
        input.focus(); input.select();
        notice("已選取網址，請按 ⌘C（Mac）或 Ctrl+C（Windows）複製。");
      }
    });
    $(".stop-button", card).addEventListener("click", async (event) => {
      event.currentTarget.disabled = true;
      try {
        await api(`/api/files/${file.token}`, {method: "DELETE"});
        await refresh();
        notice("已停止分享，原始檔案保留在你的電腦。");
      } catch (error) { notice(error.message, true); event.target.disabled = false; }
    });
    container.append(card);
    if (state.address) {
      const address = state.address;
      api(`/qr/${file.token}?host=${encodeURIComponent(address)}`)
        .then(response => response.blob())
        .then(blob => {
          if (!card.isConnected || address !== state.address) return;
          const url = URL.createObjectURL(blob);
          state.qrUrls.push(url);
          $(".qr-image", card).src = url;
          $(".save-qr", card).href = url;
        })
        .catch(() => { if (card.isConnected) notice("QR Code 產生失敗，請重新整理。", true); });
    } else {
      $(".qr-area", card).hidden = true;
    }
  }
}

function uploadOne(file, hours) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    state.xhr = xhr;
    xhr.open("POST", `/api/files?name=${encodeURIComponent(file.name)}&hours=${hours}`);
    xhr.setRequestHeader("X-Admin-Token", adminToken);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = event => {
      if (!event.lengthComputable) return;
      const percent = Math.round(event.loaded / event.total * 100);
      $("#upload-progress").value = percent;
      $("#upload-percent").textContent = percent === 100 ? "正在準備分享…" : `${percent}%`;
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* Fall back to generic error. */ }
      xhr.status === 201 ? resolve(data) : reject(new Error(data.error || "檔案上傳失敗。"));
    };
    xhr.onerror = () => reject(new Error("連線中斷，請確認程式仍在執行。"));
    xhr.onabort = () => reject(new Error("已取消上傳。"));
    xhr.send(file);
  });
}

async function upload(files) {
  if (!files.length) return;
  if (state.busy) return notice("請等目前的檔案上傳完成。", true);
  if (!state.address) return notice("請先連接區網，再重新啟動程式。", true);
  state.busy = true;
  const hours = $("#expiry").value;
  $("#file-input").disabled = true;
  $("#share-path").disabled = true;
  $("#upload-status").hidden = false;
  let completed = 0;
  try {
    for (const file of files) {
      $("#upload-name").textContent = `${completed + 1} / ${files.length} · ${file.name}`;
      $("#upload-progress").value = 0;
      $("#upload-percent").textContent = "0%";
      await uploadOne(file, hours);
      completed++;
      await refresh();
    }
    notice(`${completed} 個檔案已準備好，現在可以掃描 QR Code。`);
  } catch (error) { notice(error.message, true); }
  finally {
    state.busy = false;
    state.xhr = null;
    $("#file-input").disabled = false;
    $("#share-path").disabled = false;
    $("#file-input").value = "";
    $("#upload-status").hidden = true;
  }
}

async function shareLocalPath() {
  if (state.busy) return notice("請等目前的檔案準備完成。", true);
  if (!state.address) return notice("請先連接區網，再重新啟動程式。", true);
  const path = $("#local-path").value.trim();
  if (!path) { $("#local-path").focus(); return notice("請先貼上完整的檔案或資料夾路徑。", true); }
  state.busy = true;
  $("#file-input").disabled = true;
  $("#share-path").disabled = true;
  $("#local-path").disabled = true;
  $("#path-status").hidden = false;
  try {
    const response = await api("/api/path", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({path, hours: Number($("#expiry").value)})
    });
    const file = await response.json();
    await refresh();
    $("#local-path").value = "";
    notice(file.kind === "folder" ? "資料夾已打包為 ZIP，現在可以掃碼下載。" : "檔案已直接分享，現在可以掃碼下載。");
  } catch (error) { notice(error.message || "無法分享此路徑。", true); }
  finally {
    state.busy = false;
    $("#file-input").disabled = false;
    $("#share-path").disabled = false;
    $("#local-path").disabled = false;
    $("#path-status").hidden = true;
  }
}

$("#share-path").addEventListener("click", shareLocalPath);
$("#local-path").addEventListener("keydown", event => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); shareLocalPath(); } });
$("#file-input").addEventListener("change", event => upload([...event.target.files]));
$("#cancel-upload").addEventListener("click", () => state.xhr?.abort());
$("#address").addEventListener("change", async event => { state.address = event.target.value; await render(); await renderSpace(); });
$("#copy-space").addEventListener("click", async () => {
  if (!spaceLink) return;
  try {
    if (!navigator.clipboard) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(spaceLink);
    notice("下載空間網址已複製。");
  } catch (_) {
    $("#space-link").focus(); $("#space-link").select();
    notice("已選取網址，請按 ⌘C（Mac）或 Ctrl+C（Windows）複製。");
  }
});
const dropzone = $("#dropzone");
let dragDepth = 0;
dropzone.addEventListener("dragenter", event => { event.preventDefault(); dragDepth++; dropzone.classList.add("dragging"); });
dropzone.addEventListener("dragover", event => event.preventDefault());
dropzone.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; dropzone.classList.remove("dragging"); } });
dropzone.addEventListener("drop", event => { event.preventDefault(); dragDepth = 0; dropzone.classList.remove("dragging"); upload([...event.dataTransfer.files]); });
document.addEventListener("dragover", event => event.preventDefault());
document.addEventListener("drop", event => event.preventDefault());
refresh(true);
setInterval(() => { if (!state.busy) refresh(); }, 15000);
