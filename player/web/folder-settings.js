window.folderSettings = function (host, { title, folders, sources, t, save, pick, register, notify }) {
  const sourceLabels = {
    sidecar: "Lyrics beside the music",
    embedded: "Embedded lyrics",
    lrclib: "LRCLIB",
    tidal: "Tidal"
  };
  let ordered = sources && sources.map(source => ({ ...source }));
  host.innerHTML = `
    <details class="folder-settings">
      <summary></summary>
      <div class="folder-settings-body">
        <label><span class="muted"></span><textarea rows="3"></textarea></label>
        <div class="row2">
          <button type="button" class="secbtn" data-folder-add></button>
          <button type="button" class="btn" data-folder-save></button>
        </div>
        <div class="folder-settings-priority" role="group" hidden></div>
      </div>
    </details>`;
  const find = selector => host.querySelector(selector);
  const input = find("textarea");
  const add = find("[data-folder-add]");
  const submit = find("[data-folder-save]");
  const priority = find(".folder-settings-priority");
  find("summary").textContent = t(title);
  find("label span").textContent = t("(one per line)");
  add.textContent = t("Add folder");
  submit.textContent = t("Save folders");
  input.setAttribute("aria-label", t(title));
  input.value = folders.join("\n");
  const paths = () => [...new Set(input.value.split("\n").map(path => path.trim()).filter(Boolean))];
  const updatePaths = () => {
    const listed = paths();
    const previous = ordered.filter(source => source.kind === "folder");
    let index = 0;
    const rows = listed.map(path => previous.find(source => source.path === path)
      || { kind: "folder", path, enabled: true });
    ordered = ordered.flatMap(source => source.kind === "folder"
      ? rows.slice(index, ++index) : [source]);
    ordered.push(...rows.slice(index));
  };
  const showPaths = () => {
    input.value = ordered.filter(source => source.kind === "folder").map(source => source.path).join("\n");
  };
  const draw = () => {
    priority.replaceChildren();
    ordered.forEach((source, index) => {
      const row = document.createElement("div");
      row.className = "folder-settings-source";
      const label = document.createElement("label");
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      toggle.checked = source.enabled;
      toggle.onchange = () => { source.enabled = toggle.checked; };
      const name = document.createElement("span");
      name.textContent = source.kind === "folder" ? source.path : t(sourceLabels[source.kind]);
      label.append(toggle, name);
      row.append(label);
      const actions = document.createElement("div");
      actions.className = "row2";
      const button = (caption, accessibleName, disabled, act) => {
        const control = document.createElement("button");
        control.type = "button";
        control.className = "secbtn";
        control.textContent = caption;
        control.setAttribute("aria-label", t(accessibleName));
        control.disabled = disabled;
        control.onclick = () => {
          act();
          showPaths();
          draw();
          const position = ordered.indexOf(source);
          const next = priority.children[position < 0 ? Math.min(index, ordered.length - 1) : position];
          if (next) (Array.from(next.querySelectorAll("button:enabled"))
            .find(item => item.getAttribute("aria-label") === t(accessibleName)) || next.querySelector("input")).focus();
        };
        actions.append(control);
      };
      const move = offset => {
        const next = index + offset;
        [ordered[index], ordered[next]] = [ordered[next], ordered[index]];
      };
      button("↑", "Move up", index === 0, () => move(-1));
      button("↓", "Move down", index === ordered.length - 1, () => move(1));
      if (source.kind === "folder") button(t("Remove"), "Remove", false, () => ordered.splice(index, 1));
      row.append(actions);
      priority.append(row);
    });
  };
  const refresh = () => {
    if (ordered) {
      updatePaths();
      draw();
    }
  };
  input.addEventListener("input", refresh);
  add.onclick = async () => {
    const path = (await pick(paths().at(-1) || ""))?.trim();
    if (!path || !host.isConnected) return;
    add.disabled = submit.disabled = true;
    try {
      const selected = register ? await register(path) : path;
      input.value = [...new Set([...paths(), selected])].join("\n");
      refresh();
    } catch (error) {
      notify(error.message);
    } finally {
      add.disabled = submit.disabled = false;
    }
  };
  submit.onclick = async () => {
    refresh();
    add.disabled = submit.disabled = true;
    try {
      await save(ordered || paths());
      notify(t("Folders saved"));
    } catch (error) {
      notify(error.message);
    } finally {
      add.disabled = submit.disabled = false;
    }
  };
  if (ordered) {
    priority.hidden = false;
    priority.setAttribute("aria-label", t("Source priority"));
    draw();
  }
};
