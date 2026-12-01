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
