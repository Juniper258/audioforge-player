(function () {
  const accepts = name => /\.m3u8?$/i.test(name);
  const icons = {
    import: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/></svg>',
    export: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 16V4m-5 5 5-5 5 5M4 16v5h16v-5"/></svg>'
  };
  function attach({ api, base, t, refresh, notify, native }) {
    const picker = document.createElement("input");
    picker.type = "file";
    picker.accept = ".m3u,.m3u8";
    picker.hidden = true;
    document.body.appendChild(picker);
    async function upload(file) {
      try {
        const result = await api(base + "/import", file);
        await refresh(result.id);
        const dialog = document.createElement("dialog"), heading = document.createElement("p");
        heading.textContent = t("{matched} matched · {missing} unmatched", { matched: result.matched, missing: result.missing.length });
        dialog.append(heading);
        if (result.missing.length) {
          const list = document.createElement("pre");
          list.style.cssText = "max-height:45vh;max-width:75vw;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere";
          list.textContent = result.missing.join("\n");
          dialog.append(list);
        }
        const close = document.createElement("button");
        close.textContent = t("Close");
        close.onclick = () => dialog.close();
        dialog.addEventListener("close", () => dialog.remove(), { once: true });
        dialog.append(close);
        document.body.append(dialog);
        dialog.showModal();
        await new Promise(resolve => dialog.addEventListener("close", resolve, { once: true }));
      } catch (_) {
        notify(t("Could not import the playlist"));
      }
    }
    async function read(file, path = "") {
      if (!file || !accepts(file.name)) return;
      if (file.size > 4_000_000) return notify(t("Could not import the playlist"));
      try {
        const bytes = await file.arrayBuffer();
        let text;
        try { text = new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
        catch (error) {
          if (/\.m3u8$/i.test(file.name)) throw error;
          text = new TextDecoder("windows-1252").decode(bytes);
        }
        await upload({ name: file.name, text, path: path || file.path || "" });
      } catch (_) {
        notify(t("Could not import the playlist"));
      }
    }
    picker.onchange = () => { read(picker.files[0]); picker.value = ""; };
    window.addEventListener("dragover", event => {
      if ([...event.dataTransfer.types].includes("Files")) event.preventDefault();
    });
    let dropPaths = {}, lastDropPaths = 0;
    if (native) window.setM3uDropPaths = paths => { dropPaths = paths; lastDropPaths = Date.now(); };
    window.addEventListener("drop", event => {
      const files = [...event.dataTransfer.files].filter(file => accepts(file.name));
      if (!files.length) return;
      event.preventDefault();
      if (native && window.m3uNativeDrop && event.isTrusted) return;
      const paths = Date.now() - lastDropPaths < 3000 ? dropPaths : {};
      dropPaths = {};
      files.reduce((pending, file) => pending.then(() => read(file,
        Object.hasOwn(paths, file.name) ? paths[file.name] : ""
      )), Promise.resolve());
    });
    let nativeUploads = Promise.resolve();
    if (native) window.onM3uPicked = file => {
      if (!file) return;
      if (!file.name) return notify(t("Could not import the playlist"));
      nativeUploads = nativeUploads.then(() => upload(file));
    };
    return {
      pick() {
        const gtk = native && window.webkit?.messageHandlers?.m3uPicker;
        const bridge = native && window.pywebview?.api;
        if (gtk) gtk.postMessage("");
        else if (bridge?.pick_m3u) bridge.pick_m3u().then(window.onM3uPicked).catch(() => notify(t("Could not import the playlist")));
        else picker.click();
      },
      download(id) {
        const link = document.createElement("a");
        link.href = base + "/" + id + "/m3u8";
        link.download = "";
        document.body.append(link);
        link.click();
        link.remove();
      },
      button(button, action) {
        button.innerHTML = icons[action];
        const label = t(action === "import" ? "Import playlist" : "Download M3U8");
        button.title = label;
        button.setAttribute("aria-label", label);
        return button;
      }
    };
  }
  window.AudioForgeM3u = { accepts, attach };
})();
