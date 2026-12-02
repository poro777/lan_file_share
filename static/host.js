// Host (localhost) page: persistent space QR, file shares with per-file QR and location, path sharing.
import {$, meta, t, bytes, dateTime, notice, copyText, setupTabs, setupDropzone, sendFile, LARGE_FILE} from "/static/common.js";

const adminToken = meta("admin-token");
const state = {files: [], port: 0, address: "", signature: "", busy: false, upload: null};
const qrCache = new Map(); // `${address}|${token}` -> object URL
const KINDS = new Set(["direct", "folder", "upload", "saved"]);

async function api(path, options = {}) {
  const response = await fetch(path, {cache: "no-store", ...options, headers: {"X-Admin-Token": adminToken, ...options.headers}});
  if (!response.ok) {
    let message = t("op_failed");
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
  $("#space-link").value = link || t("no_lan_short");
  $("#copy-space").disabled = !link;
  $("#open-space").hidden = !link;
  if (link) $("#open-space").href = link;
  const image = $("#space-qr");
  const status = $("#space-qr-status");
  if (!link) {
    image.hidden = true;
    $("#save-space-qr").hidden = true;
    status.hidden = false;
    status.textContent = t("qr_need_lan");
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
    status.textContent = t("qr_failed");
  }
}

function shareCard(file) {
  const card = $("#share-template").content.firstElementChild.cloneNode(true);
  const kind = KINDS.has(file.kind) ? file.kind : "other";
  $(".file-name", card).textContent = file.name;
  $(".file-name", card).title = file.name;
  $(".kind-badge", card).textContent = t(`kind_${kind}_badge`);
  $(".kind-badge", card).dataset.kind = file.kind;
  $(".file-meta", card).textContent = `${bytes(file.size)} · ${t("added_at", {time: dateTime(file.created_at)})}`;
  $(".location-label", card).textContent = t(`kind_${kind}_label`);
  $(".location-path", card).textContent = file.location;
  $(".location-path", card).title = file.location;
  let note = file.expires_at ? t("valid_until", {time: dateTime(file.expires_at)}) : t("until_close");
  if (file.kind === "direct") note += t("note_direct");
  if (file.kind === "upload") note += t("note_upload");
  if (file.kind === "saved") note += t("note_saved");
  $(".expiry-note", card).textContent = note;
  $(".copy-link", card).addEventListener("click", () => {
    const link = fileLink(file.token);
    if (!link) return notice(t("need_lan"), true);
    copyText(link, t("link_copied"));
  });
  $(".copy-path", card).addEventListener("click", () => copyText(file.location, t("path_copied")));
  $(".reveal", card).addEventListener("click", async () => {
    try { await api(`/api/host/files/${file.token}/reveal`, {method: "POST"}); }
    catch (error) { notice(error.message, true); }
  });
  $(".stop-button", card).addEventListener("click", async event => {
    event.currentTarget.disabled = true;
    try {
      await api(`/api/host/files/${file.token}`, {method: "DELETE"});
      notice(file.kind === "upload" ? t("stopped_upload") : t("stopped_keep"));
      await refresh();
    } catch (error) { notice(error.message, true); event.target.disabled = false; }
  });
  const image = $(".qr-image", card);
  image.alt = t("file_qr_alt", {name: file.name});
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
  $("#share-count").textContent = t("share_count", {n: files.length});
  $("#tab-file-count").textContent = files.length ? String(files.length) : "";
  forgetQr(new Set(files.map(file => file.token)));
}

function renderAddresses(addresses) {
  const select = $("#address");
  const previous = state.address;
  select.replaceChildren(...addresses.map(address => new Option(address, address)));
  if (addresses.includes(previous)) select.value = previous;
  if (!addresses.length) select.add(new Option(t("no_ip_option"), ""));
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
    $("#connection").textContent = state.address ? t("status_ready") : t("status_no_lan");
    $(".status").classList.toggle("offline", !state.address);
    if (initial && !state.address) notice(t("no_ip_notice"), true);
  } catch (_) {
    $("#connection").textContent = t("status_offline");
    $(".status").classList.add("offline");
    if (initial) notice(t("server_unreachable"), true);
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
  if (folders.length) messages.push(t("hint_folders", {names: folders.join(t("name_separator"))}));
  if (large.length) {
    const names = large.length === 1
      ? t("hint_large_one", {name: large[0].name, size: bytes(large[0].size)})
      : t("hint_large_many", {n: large.length});
    messages.push(t("hint_large", {names}));
  }
  hint.textContent = messages.join(" ");
  hint.hidden = !messages.length;
}

async function upload(files, folders = []) {
  showLargeHint(files, folders);
  if (!files.length) return;
  if (state.busy) return notice(t("busy"), true);
  if (!state.address) return notice(t("need_lan_restart"), true);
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
        $("#upload-percent").textContent = percent === 100 ? t("preparing") : `${percent}%`;
      });
      await state.upload.promise;
      completed++;
      await refresh();
    }
    notice(t("uploaded_host", {n: completed}));
  } catch (error) { notice(error.message, true); }
  finally {
    state.upload = null;
    setBusy(false);
    $("#file-input").value = "";
    $("#upload-status").hidden = true;
  }
}

async function shareLocalPath() {
  if (state.busy) return notice(t("busy"), true);
  if (!state.address) return notice(t("need_lan_restart"), true);
  const path = $("#local-path").value.trim();
  if (!path) { $("#local-path").focus(); return notice(t("path_empty"), true); }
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
    notice(file.kind === "folder" ? t("folder_shared") : t("file_shared"));
  } catch (error) { notice(error.message || t("path_failed"), true); }
  finally {
    setBusy(false);
    $("#path-status").hidden = true;
  }
}

if (/Mac|iPhone|iPad/.test(navigator.platform)) $("#local-path").placeholder = t("path_placeholder_mac");
else if (!/Win/.test(navigator.platform)) $("#local-path").placeholder = t("path_placeholder_linux");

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
$("#copy-space").addEventListener("click", () => copyText(spaceLink(), t("space_copied")));
refresh(true);
// Short interval so uploads from LAN devices show up quickly on the host.
setInterval(() => { if (!state.busy && !document.hidden) refresh(); }, 4000);
