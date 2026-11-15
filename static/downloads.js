"use strict";
const $ = selector => document.querySelector(selector);
let refreshing = false;
let refreshRequested = false;
let lastFiles = "";

function bytes(size) {
  if (!size) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const n = Math.min(Math.floor(Math.log(size) / Math.log(1024)), units.length - 1);
  return `${(size / 1024 ** n).toFixed(n ? 1 : 0)} ${units[n]}`;
}

async function refreshDownloads() {
  if (refreshing) { refreshRequested = true; return; }
  refreshing = true;
  $("#refresh-downloads").disabled = true;
  const status = $("#downloads-status");
  try {
    const response = await fetch("/api/downloads", {cache: "no-store"});
    if (!response.ok) throw new Error("Unable to load files");
    const {files} = await response.json();
    const signature = JSON.stringify(files);
    if (signature !== lastFiles) {
      const rows = files.slice().reverse().map(file => {
        const row = $("#download-template").content.firstElementChild.cloneNode(true);
        row.querySelector(".file-name").textContent = file.name;
        row.querySelector(".file-name").title = file.name;
        row.querySelector(".file-meta").textContent = `${bytes(file.size)}${file.kind === "folder" ? " · 資料夾 ZIP" : ""}`;
        row.querySelector(".expiry-note").textContent = file.expires_at
          ? `有效至 ${new Date(file.expires_at * 1000).toLocaleString("zh-TW", {hour12: false})}`
          : "有效至主機程式關閉";
        const link = row.querySelector("a");
        link.href = `/download/${encodeURIComponent(file.token)}`;
        link.setAttribute("aria-label", `下載 ${file.name}`);
        return row;
      });
      $("#downloads-list").replaceChildren(...rows);
      lastFiles = signature;
    }
    $("#download-count").textContent = `${files.length} 個檔案`;
    status.textContent = files.length ? "" : "目前沒有可下載的檔案，請稍後重新整理，或請主機新增分享。";
    status.hidden = files.length > 0;
  } catch (_) {
    // Hide stale links when the server cannot confirm they are still available.
    $("#downloads-list").replaceChildren();
    $("#download-count").textContent = "";
    lastFiles = "";
    status.textContent = "無法取得檔案清單。請確認與主機連上同一區網，並按重新整理。";
    status.hidden = false;
  } finally {
    refreshing = false;
    $("#refresh-downloads").disabled = false;
    if (refreshRequested) { refreshRequested = false; refreshDownloads(); }
  }
}

$("#refresh-downloads").addEventListener("click", refreshDownloads);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshDownloads(); });
refreshDownloads();
setInterval(() => { if (!document.hidden) refreshDownloads(); }, 15000);

const uploadToken = $('meta[name="upload-token"]').content;
let busy = false;
let activeRequest = null;
let cancelled = false;

function uploadOne(file) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    activeRequest = xhr;
    xhr.open("POST", `/api/uploads?name=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader("X-Upload-Token", uploadToken);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = event => {
      if (!event.lengthComputable) return;
      const percent = Math.round(event.loaded / event.total * 100);
      $("#upload-progress").value = percent;
      $("#upload-percent").textContent = percent === 100 ? "正在儲存…" : `${percent}%`;
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* Use the fallback message. */ }
      if (xhr.status === 201) resolve(data);
      else reject(new Error(data.error || "上傳失敗，請重新整理頁面後再試。"));
    };
    xhr.onerror = () => reject(new Error("連線中斷，請確認主機仍在執行並重新上傳。"));
    xhr.onabort = () => reject(new Error("已取消後續上傳；已完成的檔案會保留。"));
    xhr.send(file);
  });
}

async function upload(files) {
  if (!files.length || busy) return;
  busy = true;
  cancelled = false;
  $("#choose-upload").disabled = true;
  $("#file-input").disabled = true;
  $("#upload-status").hidden = false;
  $("#upload-message").hidden = false;
  $("#upload-message").textContent = "正在上傳，請保持此頁開啟。";
  let completed = 0;
  try {
    for (const file of files) {
      if (cancelled) break;
      $("#upload-name").textContent = `${completed + 1} / ${files.length} · ${file.name}`;
      $("#upload-progress").value = 0;
      $("#upload-percent").textContent = "0%";
      await uploadOne(file);
      completed++;
      await refreshDownloads();
    }
    $("#upload-message").textContent = cancelled
      ? `已停止上傳，${completed} 個已完成的檔案會保留。`
      : `${completed} 個檔案已保存，可在下方清單下載。`;
  } catch (error) {
    $("#upload-message").textContent = `${error.message}（本批已完成 ${completed} / ${files.length} 個）`;
  } finally {
    activeRequest = null;
    busy = false;
    $("#choose-upload").disabled = false;
    $("#file-input").disabled = false;
    $("#file-input").value = "";
    $("#upload-status").hidden = true;
  }
}

$("#choose-upload").addEventListener("click", () => $("#file-input").click());
$("#file-input").addEventListener("change", event => upload([...event.target.files]));
$("#cancel-upload").addEventListener("click", () => { cancelled = true; activeRequest?.abort(); });
window.addEventListener("beforeunload", event => { if (busy) { event.preventDefault(); event.returnValue = ""; } });
