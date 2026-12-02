// Host (localhost) page: persistent space QR, file shares with per-file QR and location, path sharing.
import {$, meta, bytes, dateTime, notice, copyText, setupTabs, setupDropzone, sendFile, LARGE_FILE} from "/static/common.js";

const adminToken = meta("admin-token");
const state = {files: [], port: 0, address: "", signature: "", busy: false, upload: null};
const qrCache = new Map(); // `${address}|${token}` -> object URL
const KIND = {
  direct: {badge: "路徑分享", label: "原始檔案"},
  folder: {badge: "資料夾 ZIP", label: "來源資料夾"},
  upload: {badge: "主機拖曳", label: "暫存副本"},
  saved: {badge: "區網上傳", label: "保存位置"},
};

async function api(path, options = {}) {
  const response = await fetch(path, {cache: "no-store", ...options, headers: {"X-Admin-Token": adminToken, ...options.headers}});
  if (!response.ok) {
    let message = "操作失敗，請稍後再試。";
    try { message = (await response.json()).error || message; } catch (_) { /* Non-JSON response. */ }
    throw new Error(message);
  }
  return response;
}

async function qrUrl(token = "") {
  const key = `${state.address}|${token}`;
  if (!qrCache.has(key)) {
    const query = new URLSearchParams({host: state.address});
    if (token) query.set("token", token);
    const blob = await (await api(`/api/host/qr?${query}`)).blob();
    qrCache.set(key, URL.createObjectURL(blob));
  }
  return qrCache.get(key);
}

function forgetQr(tokens) {
  for (const [key, url] of qrCache) {
    const [address, token] = key.split("|");
    if (address !== state.address || (token && !tokens.has(token))) { URL.revokeObjectURL(url); qrCache.delete(key); }
  }
}

const spaceLink = () => state.address ? `http://${state.address}:${state.port}/space` : "";
const fileLink = token => state.address ? `http://${state.address}:${state.port}/s/${token}` : "";

async function renderDock() {
  const link = spaceLink();
  $("#space-link").value = link || "請先連接區網";
  $("#copy-space").disabled = !link;
  $("#open-space").hidden = !link;
  if (link) $("#open-space").href = link;
  const image = $("#space-qr");
  const status = $("#space-qr-status");
  if (!link) {
    image.hidden = true;
    $("#save-space-qr").hidden = true;
    status.hidden = false;
    status.textContent = "連上區網後，即可產生 QR Code。";
    return;
  }
  try {
    const url = await qrUrl();
    if (link !== spaceLink()) return;
    image.src = url;
    image.hidden = false;
    $("#save-space-qr").href = url;
    $("#save-space-qr").hidden = false;
    status.hidden = true;
  } catch (_) {
    status.hidden = false;
    status.textContent = "QR Code 暫時無法產生，請複製網址。";
  }
}

function shareCard(file) {
  const card = $("#share-template").content.firstElementChild.cloneNode(true);
  const kind = KIND[file.kind] || {badge: "分享", label: "位置"};
  $(".file-name", card).textContent = file.name;
  $(".file-name", card).title = file.name;
  $(".kind-badge", card).textContent = kind.badge;
  $(".kind-badge", card).dataset.kind = file.kind;
  $(".file-meta", card).textContent = `${bytes(file.size)} · 加入於 ${dateTime(file.created_at)}`;
  $(".location-label", card).textContent = kind.label;
  $(".location-path", card).textContent = file.location;
  $(".location-path", card).title = file.location;
  let note = file.expires_at ? `有效至 ${dateTime(file.expires_at)}` : "分享持續至程式關閉";
  if (file.kind === "direct") note += " · 原始檔案變更或移動後，需重新分享";
  if (file.kind === "upload") note += " · 停止分享或關閉程式時刪除暫存副本";
  if (file.kind === "saved") note += " · 停止分享後檔案仍保留";
  $(".expiry-note", card).textContent = note;
  $(".copy-link", card).addEventListener("click", () => {
    const link = fileLink(file.token);
    if (!link) return notice("請先連接區網。", true);
    copyText(link, "下載網址已複製。");
  });
  $(".copy-path", card).addEventListener("click", () => copyText(file.location, "檔案路徑已複製。"));
  $(".reveal", card).addEventListener("click", async () => {
    try { await api(`/api/host/files/${file.token}/reveal`, {method: "POST"}); }
    catch (error) { notice(error.message, true); }
  });
  $(".stop-button", card).addEventListener("click", async event => {
    event.currentTarget.disabled = true;
    try {
      await api(`/api/host/files/${file.token}`, {method: "DELETE"});
      notice(file.kind === "upload" ? "已停止分享並刪除暫存副本。" : "已停止分享，檔案仍保留在電腦中。");
      await refresh();
    } catch (error) { notice(error.message, true); event.target.disabled = false; }
  });
  const image = $(".qr-image", card);
  image.alt = `掃描開啟 ${file.name} 的下載頁`;
  if (state.address) {
    qrUrl(file.token).then(url => { image.src = url; $(".save-qr", card).href = url; })
      .catch(() => { $(".share-qr", card).hidden = true; });
  } else {
    $(".share-qr", card).hidden = true;
  }
  return card;
}

function renderShares() {
  const files = [...state.files].reverse();
  $("#shares").replaceChildren(...files.map(shareCard));
  $("#empty-state").hidden = files.length > 0;
  $("#share-count").textContent = `${files.length} 個分享`;
  $("#tab-file-count").textContent = files.length ? String(files.length) : "";
  forgetQr(new Set(files.map(file => file.token)));
}

function renderAddresses(addresses) {
  const select = $("#address");
  const previous = state.address;
  select.replaceChildren(...addresses.map(address => new Option(address, address)));
  if (addresses.includes(previous)) select.value = previous;
  if (!addresses.length) select.add(new Option("未偵測到區網 IP，請檢查網路後重新啟動", ""));
  state.address = select.value;
}

async function refresh(initial = false) {
  try {
    const data = await (await api("/api/host/state")).json();
    state.port = data.port;
    $("#upload-location").textContent = data.upload_directory;
    const previousAddress = state.address;
    renderAddresses(data.addresses);
    const signature = JSON.stringify(data.files);
    const addressChanged = previousAddress !== state.address;
    if (initial || addressChanged || signature !== state.signature) {
      state.files = data.files;
      state.signature = signature;
      renderShares();
    }
    if (initial || addressChanged) await renderDock();
    $("#connection").textContent = state.address ? "本機服務已就緒" : "尚未連接區網";
    $(".status").classList.toggle("offline", !state.address);
    if (initial && !state.address) notice("未偵測到區網 IP。請連上 Wi-Fi／網路線後重新啟動程式。", true);
  } catch (_) {
    $("#connection").textContent = "服務已離線";
    $(".status").classList.add("offline");
    if (initial) notice("無法連線到分享程式，請重新執行 start.bat／start.command／start.sh。", true);
  }
}

function setBusy(busy) {
  state.busy = busy;
  for (const id of ["#file-input", "#share-path", "#local-path"]) $(id).disabled = busy;
}

function showLargeHint(files, folders) {
  const hint = $("#large-hint");
  const large = files.filter(file => file.size > LARGE_FILE);
  const messages = [];
  if (folders.length) messages.push(`「${folders.join("」「")}」是資料夾，瀏覽器無法拖曳上傳；請貼上它的路徑，會自動打包為 ZIP。`);
  if (large.length) {
    const names = large.length === 1 ? `「${large[0].name}」（${bytes(large[0].size)}）` : `${large.length} 個檔案`;
    messages.push(`← ${names}超過 100 MB，拖曳會先完整複製一份到暫存區。貼上它的路徑可直接分享原檔，不必等待複製。`);
  }
  hint.textContent = messages.join(" ");
  hint.hidden = !messages.length;
}

async function upload(files, folders = []) {
  showLargeHint(files, folders);
  if (!files.length) return;
  if (state.busy) return notice("請等目前的檔案準備完成。", true);
  if (!state.address) return notice("請先連接區網，再重新啟動程式。", true);
  setBusy(true);
  $("#upload-status").hidden = false;
  let completed = 0;
  try {
    for (const file of files) {
      $("#upload-name").textContent = `${completed + 1} / ${files.length} · ${file.name}`;
      $("#upload-progress").value = 0;
      $("#upload-percent").textContent = "0%";
      const query = new URLSearchParams({name: file.name, hours: $("#expiry").value});
      state.upload = sendFile(`/api/host/files?${query}`, file, {"X-Admin-Token": adminToken}, ratio => {
        const percent = Math.round(ratio * 100);
        $("#upload-progress").value = percent;
        $("#upload-percent").textContent = percent === 100 ? "正在準備分享…" : `${percent}%`;
      });
      await state.upload.promise;
      completed++;
      await refresh();
    }
    notice(`${completed} 個檔案已可掃碼下載。`);
  } catch (error) { notice(error.message, true); }
  finally {
    state.upload = null;
    setBusy(false);
    $("#file-input").value = "";
    $("#upload-status").hidden = true;
  }
}

async function shareLocalPath() {
  if (state.busy) return notice("請等目前的檔案準備完成。", true);
  if (!state.address) return notice("請先連接區網，再重新啟動程式。", true);
  const path = $("#local-path").value.trim();
  if (!path) { $("#local-path").focus(); return notice("請先貼上完整的檔案或資料夾路徑。", true); }
  setBusy(true);
  $("#path-status").hidden = false;
  try {
    const response = await api("/api/host/path", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({path, hours: Number($("#expiry").value)})
    });
    const file = await response.json();
    $("#local-path").value = "";
    $("#large-hint").hidden = true;
    await refresh();
    notice(file.kind === "folder" ? "資料夾已打包為 ZIP，可以掃碼下載。" : "檔案已直接分享，可以掃碼下載。");
  } catch (error) { notice(error.message || "無法分享此路徑。", true); }
  finally {
    setBusy(false);
    $("#path-status").hidden = true;
  }
}

if (/Mac|iPhone|iPad/.test(navigator.platform)) $("#local-path").placeholder = "/Users/你的名字/Downloads/影片.mp4";
else if (!/Win/.test(navigator.platform)) $("#local-path").placeholder = "/home/你的名字/Downloads/影片.mp4";

setupTabs($(".host-tabs"));
setupDropzone($("#dropzone"), upload);
$("#file-input").addEventListener("change", event => upload([...event.target.files]));
$("#cancel-upload").addEventListener("click", () => state.upload?.abort());
$("#share-path").addEventListener("click", shareLocalPath);
$("#local-path").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); shareLocalPath(); }
});
$("#address").addEventListener("change", async event => {
  state.address = event.target.value;
  renderShares();
  await renderDock();
});
$("#copy-space").addEventListener("click", () => copyText(spaceLink(), "空間網址已複製。"));
refresh(true);
// Short interval so uploads from LAN devices show up quickly on the host.
setInterval(() => { if (!state.busy && !document.hidden) refresh(); }, 4000);
