// LAN client page: download space (with drag/click upload) and the shared text tab.
import {$, meta, t, bytes, dateTime, setupTabs, setupDropzone, sendFile} from "/static/common.js";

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
        if (file.kind === "folder") parts.push(t("kind_folder_badge"));
        if (file.kind === "saved") parts.push(t("kind_saved_badge"));
        parts.push(file.expires_at ? t("valid_until", {time: dateTime(file.expires_at)}) : t("until_host_close"));
        $(".file-meta", row).textContent = parts.join(" · ");
        const link = $("a", row);
        link.href = `/download/${encodeURIComponent(file.token)}`;
        link.setAttribute("aria-label", t("download_label", {name: file.name}));
        return row;
      }));
      lastFiles = signature;
    }
    $("#download-count").textContent = t("file_count", {n: files.length});
    status.textContent = t("no_files");
    status.hidden = files.length > 0;
  } catch (_) {
    // Hide stale links when the server cannot confirm they still exist.
    $("#downloads-list").replaceChildren();
    $("#download-count").textContent = "";
    lastFiles = "";
    status.textContent = t("list_failed");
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
    message.textContent = t("skipped_folders", {names: folders.join(t("name_separator"))});
  }
  if (!files.length || busy) return;
  busy = true;
  cancelled = false;
  $("#file-input").disabled = true;
  $("#dropzone").classList.add("disabled");
  $("#upload-status").hidden = false;
  message.hidden = false;
  message.textContent = t("uploading");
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
        $("#upload-percent").textContent = percent === 100 ? t("saving") : `${percent}%`;
      });
      await active.promise;
      completed++;
      await refreshDownloads();
    }
    message.textContent = cancelled
      ? t("upload_stopped", {n: completed})
      : t("uploaded_client", {n: completed});
  } catch (error) {
    message.textContent = t("upload_partial", {message: error.message, n: completed, total: files.length});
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
