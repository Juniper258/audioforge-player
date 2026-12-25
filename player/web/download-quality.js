window.downloadQualityForm = (_t, c) => `<form class="dlcard set" id="dlQualityForm"><b>${_t("Download options")}</b>
    ${c.extensions_error ? `<p role="alert" class="err">${_t("Download extensions unavailable. Reinstall the downloader with Mornye or check the extensions folder.")}</p>` : ""}
    ${typeof c.provider_order === "string" ? `<b>${_t("Download sources")}</b>
      <small>${_t("Drag a source by its handle to change the order. The first one is tried first.")}</small>
      <input type="hidden" name="provider_order" value="${c.provider_order.replace(/[^a-zA-Z0-9,:_-]/g, "")}">` : ""}
    <label>${_t("Quality with a connected account")}<select name="quality">
      <option value="HI_RES_LOSSLESS"${c.quality === "LOSSLESS" ? "" : " selected"}>${_t("FLAC Hi-Res up to 24-bit / 192 kHz")}</option>
      <option value="LOSSLESS"${c.quality === "LOSSLESS" ? " selected" : ""}>FLAC 16-bit / 44.1 kHz (CD)</option></select></label>
    <small role="note">${_t("YouTube is always enabled as the last resort. Audio may be lossy.")}</small>
    <label>${_t("Fallback audio format")}<select name="youtube_format">
      <option value="original"${!["mp3", "m4a", "opus"].includes(c.youtube_format) ? " selected" : ""}>${_t("Original audio, usually Opus (least quality loss)")}</option>
      <option value="mp3"${c.youtube_format === "mp3" ? " selected" : ""}>${_t("MP3 (wider compatibility)")}</option>
      <option value="m4a"${c.youtube_format === "m4a" ? " selected" : ""}>AAC (.m4a)</option>
      <option value="opus"${c.youtube_format === "opus" ? " selected" : ""}>Opus (.opus)</option></select></label>
    <button class="btn" type="submit">${_t("Save")}</button></form>`;

window.bindDownloadProviders = (form, _t, options = {}) => {
  const field = form.elements.provider_order;
  if (!field) return;
  const names = {account: _t("Connected account")};
  if (options.netease_available || field.value.split(",").includes("netease")) names.netease = "NetEase (FLAC / MP3)";
  const extensions = options.extensions || {};
  for (const [key, spec] of Object.entries(extensions)) {
    if (/^ext:[a-zA-Z0-9_-]+$/.test(key)) names[key] = spec.name;
  }
  const active = field.value.split(",").filter(key => Object.hasOwn(names, key));
  if (!active.length) active.push("account");
  const keys = [...new Set([...active, ...Object.keys(names)])].filter(key => Object.hasOwn(names, key));
  const list = document.createElement("div");
  list.className = "srcList";
  field.after(list);
  function sync() {
    const rows = Array.from(list.children);
    const checked = rows.map(row => row.querySelector("input")).filter(box => box.checked);
    field.value = checked.map(box => box.value).join(",");
    rows.forEach((row, i) => {
      const box = row.querySelector("input");
      box.disabled = box.checked && checked.length === 1;
      for (const extra of row.querySelectorAll("[data-search-prefix], [data-extension-quality]")) {
        extra.hidden = !box.checked;
      }
      const handle = row.querySelector("[data-handle]");
      handle.setAttribute("aria-label", `${_t("Move")} ${names[row.dataset.key]}`);
      handle.setAttribute("aria-disabled", rows.length < 2 ? "true" : "false");
    });
  }
  function move(row, up) {
    const sibling = up ? row.previousElementSibling : row.nextElementSibling;
    if (!sibling) return;
    if (up) sibling.before(row); else sibling.after(row);
    sync();
    row.querySelector("[data-handle]").focus();
  }
  for (const key of keys) {
    const row = document.createElement("div");
    row.dataset.key = key;
    const handle = document.createElement("span");
    handle.dataset.handle = "";
    handle.tabIndex = 0;
    handle.setAttribute("role", "button");
    handle.textContent = "⠿";
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = key;
    label.append(box, document.createTextNode(names[key]));
    row.append(handle, label);
    box.checked = active.includes(key);
    box.onchange = sync;
    const spec = extensions[key];
    if (spec) {
      const prefix = document.createElement("small");
      prefix.dataset.searchPrefix = key.slice(4);
      prefix.textContent = _t("Search") + " · " + key.slice(4) + ": " + _t("Artist or song");
      row.append(prefix);
    }
    if (spec && Object.keys(spec.qualities).length) {
      const quality = document.createElement("select");
      quality.dataset.extensionQuality = key;
      quality.setAttribute("aria-label", names[key]);
      quality.add(new Option(_t("Automatic"), ""));
      for (const [id, qlabel] of Object.entries(spec.qualities)) {
        quality.add(new Option(qlabel, id, false, options.extension_quality?.[key] === id));
      }
      row.append(quality);
    }
    handle.onkeydown = event => {
      if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        move(row, event.key === "ArrowUp");
      }
    };
    list.append(row);
  }
  let dragged = null, pointer = null;
  list.addEventListener("pointerdown", event => {
    const handle = event.target.closest("[data-handle]");
    if (!handle || dragged || event.button !== 0 || list.children.length < 2) return;
    event.preventDefault();
    dragged = handle.closest("[data-key]");
    dragged.style.opacity = ".55";
    pointer = event.pointerId;
    list.setPointerCapture(pointer);
    handle.style.cursor = "grabbing";
  });
  list.addEventListener("pointermove", event => {
    if (!dragged || event.pointerId !== pointer) return;
    const y = event.clientY;
    for (const row of list.children) {
      if (row === dragged) continue;
      const box = row.getBoundingClientRect();
      if (y < box.top + box.height / 2) { if (row !== dragged.nextElementSibling) { row.before(dragged); sync(); } break; }
      if (row === list.lastElementChild && y > box.top + box.height / 2) { list.append(dragged); sync(); }
    }
  });
  const drop = event => {
    if (!dragged || event.pointerId !== pointer) return;
    dragged.style.opacity = "";
    const handle = dragged.querySelector("[data-handle]");
    handle.style.cursor = "grab";
    dragged = pointer = null;
    sync();
  };
  list.addEventListener("pointerup", drop);
  list.addEventListener("pointercancel", drop);
  list.addEventListener("lostpointercapture", drop);
  sync();
};

window.downloadOptionsData = form => {
  const data = Object.fromEntries(new FormData(form));
  const fields = [...form.querySelectorAll("[data-extension-quality]")];
  if (fields.length) {
    data.extension_quality = Object.fromEntries(fields.filter(field => field.value)
      .map(field => [field.dataset.extensionQuality, field.value]));
  }
  return data;
};
