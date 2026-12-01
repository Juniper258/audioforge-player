window.bindChangelog = function (button, api, changelogUrl, settingsUrl, translate, notify) {
  const dot = button.querySelector(".changelog-dot");
  let generation = 0;
  async function load() {
    const request = ++generation;
    const data = await api(changelogUrl);
    if (request === generation) dot.hidden = !data.unread;
    return data;
  }
  load().catch(() => {});
  button.onclick = async () => {
    if (button.disabled || document.querySelector(".changelog-dialog[open]")) return;
    button.disabled = true;
    try {
      const { versions, unread } = await load();
      const dialog = document.createElement("dialog");
      dialog.className = "changelog-dialog";
      const heading = document.createElement("h2"), close = document.createElement("button");
      heading.id = "changelogHeading";
      heading.textContent = translate("What's new");
      dialog.setAttribute("aria-labelledby", heading.id);
      close.textContent = translate("Close");
      close.className = "secbtn";
      close.onclick = () => dialog.close();
      dialog.append(heading, close);
      if (!versions.length) {
        const empty = document.createElement("p");
        empty.textContent = translate("No release notes available");
        dialog.append(empty);
      }
      for (const { version, changes } of versions) {
        const title = document.createElement("h3"), list = document.createElement("ul");
        title.textContent = version;
        for (const change of changes) {
          const item = document.createElement("li");
          item.textContent = change;
          list.append(item);
        }
        dialog.append(title, list);
      }
      dialog.addEventListener("close", () => { dialog.remove(); button.focus(); }, { once: true });
      close.autofocus = true;
      document.body.append(dialog);
      dialog.showModal();
      if (unread && versions.length) {
        await api(settingsUrl, { changelog_seen: versions[0].version }, "PUT");
        document.querySelectorAll(".changelog-dot").forEach(item => { item.hidden = true; });
      }
    } catch {
      notify(translate("Couldn't load release notes"));
    } finally {
      button.disabled = false;
    }
  };
};
