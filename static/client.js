// LAN client page: download space (with drag/click upload) and the shared text tab.
import {$, meta, bytes, dateTime, setupTabs, setupDropzone, sendFile} from "/static/common.js";

const token = meta("client-token");
let refreshing = false;
let refreshAgain = false;
let lastFiles = "";
let busy = false;
let cancelled = false;
let active = null;

async function refreshDownloads() {
  if (refreshing) { refreshAgain = true; return; }
  refreshing = true;
  $("#refresh-downloads").disabled = true;
  const status = $("#downloads-status");
  try {
    const response = await fetch("/api/files", {cache: "no-store"});
    if (!response.ok) throw new Error("Unable to load files");
    const {files} = await response.json();
    const signature = JSON.stringify(files);
    if (signature !== lastFiles) {
      $("#downloads-list").replaceChildren(...files.slice().reverse().map(file => {
        const row = $("#download-template").content.firstElementChild.cloneNode(true);
        $(".file-name", row).textContent = file.name;
        const parts = [bytes(file.size)];
        if (file.kind === "folder") parts.push("資料夾 ZIP");
        if (file.kind === "saved") parts.push("區網上傳");
        parts.push(file.expires_at ? `有效至 ${dateTime(file.expires_at)}` : "有效至主機程式關閉");
        $(".file-meta", row).textContent = parts.join(" · ");
        const link = $("a", row);
        link.href = `/download/${encodeURIComponent(file.token)}`;
        link.setAttribute("aria-label", `下載 ${file.name}`);
        return row;
      }));
      lastFiles = signature;
    }
    $("#download-count").textContent = `${files.length} 個檔案`;
    status.textContent = "目前沒有可下載的檔案。可以先上傳，或請主機新增分享。";
    status.hidden = files.length > 0;
  } catch (_) {
    // Hide stale links when the server cannot confirm they still exist.
    $("#downloads-list").replaceChildren();
    $("#download-count").textContent = "";
    lastFiles = "";
    status.textContent = "無法取得檔案清單。請確認與主機連上同一區網，並按重新整理。";
    status.hidden = false;
  } finally {
    refreshing = false;
    $("#refresh-downloads").disabled = false;
    if (refreshAgain) { refreshAgain = false; refreshDownloads(); }
  }
}

async function upload(files, folders = []) {
  const message = $("#upload-message");
  if (folders.length) {
    message.hidden = false;
    message.textContent = `已略過資料夾「${folders.join("」「")}」，請改選資料夾內的檔案。`;
  }
  if (!files.length || busy) return;
  busy = true;
  cancelled = false;
  $("#file-input").disabled = true;
  $("#dropzone").classList.add("disabled");
  $("#upload-status").hidden = false;
  message.hidden = false;
  message.textContent = "正在上傳，請保持此頁開啟。";
  let completed = 0;
  try {
    for (const file of files) {
      if (cancelled) break;
      $("#upload-name").textContent = `${completed + 1} / ${files.length} · ${file.name}`;
      $("#upload-progress").value = 0;
      $("#upload-percent").textContent = "0%";
      active = sendFile(`/api/files?name=${encodeURIComponent(file.name)}`, file, {"X-Client-Token": token}, ratio => {
        const percent = Math.round(ratio * 100);
        $("#upload-progress").value = percent;
        $("#upload-percent").textContent = percent === 100 ? "正在儲存…" : `${percent}%`;
      });
      await active.promise;
      completed++;
      await refreshDownloads();
    }
    message.textContent = cancelled
      ? `已停止上傳，${completed} 個已完成的檔案會保留。`
      : `${completed} 個檔案已上傳到主機，可在下方清單下載。`;
  } catch (error) {
    message.textContent = `${error.message}（本批已完成 ${completed} / ${files.length} 個）`;
  } finally {
    active = null;
    busy = false;
    $("#file-input").disabled = false;
    $("#file-input").value = "";
    $("#dropzone").classList.remove("disabled");
    $("#upload-status").hidden = true;
  }
}

setupTabs($(".host-tabs"));
setupDropzone($("#dropzone"), upload);
$("#file-input").addEventListener("change", event => upload([...event.target.files]));
$("#cancel-upload").addEventListener("click", () => { cancelled = true; active?.abort(); });
$("#refresh-downloads").addEventListener("click", refreshDownloads);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshDownloads(); });
document.addEventListener("lan-drop:tab", event => { if (event.detail === "file-transfer") refreshDownloads(); });
window.addEventListener("beforeunload", event => { if (busy) { event.preventDefault(); event.returnValue = ""; } });
refreshDownloads();
setInterval(() => { if (!document.hidden) refreshDownloads(); }, 10000);
