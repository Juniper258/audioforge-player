window.AudioForgeInstalledUpdate = function (host, t, restart, text = "AudioForge was updated to {version}. Restart the app to see the changes.") {
  let rendered;
  const dismissKey = "af_dismissed_update";
  let dismissed = (() => { try { return localStorage.getItem(dismissKey); } catch { return null; } })();
  return function (version) {
    host.hidden = !version || version === dismissed;
    if (host.hidden) return;
    const action = restart ? restart() : null;
    const message = t(text, { version });
    if (message + !!action === rendered) return;
    rendered = message + !!action;
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    status.textContent = message;
    host.replaceChildren(status);
    function button(label, action) {
      const control = document.createElement("button");
      control.type = "button";
      control.textContent = t(label);
      control.onclick = action;
      host.append(" ", control);
    }
    if (action) button("Restart", action);
    button("Close", () => {
      dismissed = version;
      try { localStorage.setItem(dismissKey, version); } catch {}
      host.hidden = true;
    });
  };
};

window.AudioForgeUpdates = function (api, endpoint, t, notice) {
  let panel, state, timer;
  const modes = [
    ["notify", "Notify me about updates"],
    ["auto", "Install automatically"],
    ["off", "Don't check for updates"]
  ];

  function element(host, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    host.append(node);
    return node;
  }

  function renderNotice(host) {
    const result = element(host, "div", "");
    result.setAttribute("role", "status");
    if (state.pending) {
      result.textContent = t("Update ready. Restart the PC player to install.");
    } else if (state.error) {
      result.textContent = t("The update could not be prepared.");
    } else if (state.busy) {
      result.textContent = t("Checking for updates…");
    }
    if (!state.available || state.pending) return;
    element(host, "span", t("Update available: {version}", { version: state.available.version }) + " ");
    const changes = element(host, "a", t("See changes"));
    changes.href = state.available.changes;
    changes.target = "_blank";
    changes.rel = "noopener noreferrer";
    host.append(" ");
    if (state.installable) {
      const install = element(host, "button", t("Update now"));
      install.type = "button";
      install.disabled = state.busy;
      install.onclick = () => request(endpoint + "/install", {}, "POST");
    } else {
      element(host, "span", t("In-place updates require an installed release."));
    }
  }

  function render() {
    if (!state) return;
    notice.hidden = !(state.available || state.pending || state.error);
    notice.replaceChildren();
    if (!notice.hidden) renderNotice(notice);
    if (!panel || !panel.isConnected) return;
    panel.replaceChildren();
    element(panel, "p", t("Installed version: {version}", { version: state.version }));
    const label = element(panel, "label", t("Updates") + " ");
    const select = element(label, "select", "");
    for (const [value, title] of modes) {
      const option = element(select, "option", t(title));
      option.value = value;
    }
    select.value = state.mode;
    select.onchange = () => request(endpoint, { mode: select.value }, "PUT");
    renderNotice(panel);
  }

  async function request(path = endpoint, body, method) {
    clearTimeout(timer);
    try {
      state = await api(path, body, method);
      render();
      if (state.busy) timer = setTimeout(request, 1000);
    } catch {
      if (panel && panel.isConnected) panel.textContent = t("Update settings are unavailable.");
    }
  }

  request();
  return {
    settings(host) {
      panel = host;
      render();
      request();
    }
  };
};

window.AudioForgeDownloaderNotice = function (api, t, toast) {
  let release;
  const badge = document.getElementById("addonNew");
  const notice = document.getElementById("addonNotice");

  async function dismiss(item) {
    try {
      await api("/api/downloader-release/" + item, {});
    } catch (error) {
      toast(error.message);
    }
  }

  function link(host) {
    if (!release?.url || !/^https:\/\/drive\.google\.com\/drive\/folders\/[\w-]+(?:\?[^\s]*)?$/.test(release.url)) return;
    const a = document.createElement("a");
    a.href = release.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = t("Download here");
    host.append(a);
  }

  function settings(host) {
    if (!release || !host) return;
    const title = document.createElement("h4");
    title.textContent = t("Downloader");
    const text = document.createElement("span");
    text.textContent = release.outdated ? t("Downloader {version} is available.", release) : t("The downloader is up to date.");
    host.replaceChildren(title, text);
    link(host);
  }

  async function load() {
    release = await api("/api/downloader-release");
    badge.textContent = t("NEW");
    badge.hidden = !release.new;
    settings(document.getElementById("addonSettings"));
    if (!release.notify) return;
    const message = document.createElement("span");
    message.textContent = t("The downloader was updated to {version}.", release);
    const close = document.createElement("button");
    close.textContent = "×";
    close.title = t("Close");
    close.setAttribute("aria-label", t("Close"));
    close.onclick = () => { notice.hidden = true; dismiss("notice"); };
    notice.replaceChildren(message);
    link(notice);
    if (!notice.querySelector("a")) {
      const guideLink = document.createElement("a");
      guideLink.href = "#download";
      guideLink.textContent = t("Downloader");
      notice.append(guideLink);
    }
    notice.append(close);
    notice.hidden = false;
  }

  function open() {
    if (!badge.hidden) {
      badge.hidden = true;
      dismiss("badge");
    }
  }

  function guide(host) {
    const panel = document.createElement("div");
    panel.className = "view";
    panel.id = "addonGuide";
    for (const [tag, text] of [
      ["h1","Downloader"],
      ["p","Choose the ZIP for your system and read the installation guide in the same folder."],
      ["h2","First installation"],
      ["p","Quit AudioForge and extract the ZIP. Copy the downloader folder next to app, then reopen AudioForge."],
      ["h2","Updating the downloader"],
      ["p","Quit AudioForge, rename the old downloader folder as a backup and copy the new folder into its place."]
    ]) {
      const el = document.createElement(tag);
      el.textContent = t(text);
      panel.append(el);
    }
    link(panel);
    host.replaceChildren(panel);
  }
  return {load, open, settings, guide};
};
