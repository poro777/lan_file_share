"use strict";
const $ = selector => document.querySelector(selector);
let refreshing = false;
let lastFiles = "";

function bytes(size) {
  if (!size) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const n = Math.min(Math.floor(Math.log(size) / Math.log(1024)), units.length - 1);
  return `${(size / 1024 ** n).toFixed(n ? 1 : 0)} ${units[n]}`;
}

async function refreshDownloads() {
  if (refreshing) return;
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
  }
}

$("#refresh-downloads").addEventListener("click", refreshDownloads);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshDownloads(); });
refreshDownloads();
setInterval(() => { if (!document.hidden) refreshDownloads(); }, 15000);
