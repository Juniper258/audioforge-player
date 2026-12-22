function savedList(key) {
  try {
    const items = JSON.parse(localStorage.getItem(key));
    return Array.isArray(items) ? items : [];
  } catch { return []; }
}

async function membership(id) {
  const t = byId.get(id);
  if (!t) return;
  try {
    const [counts] = await Promise.all([api("/api/membership/" + id), loadPlaylists()]);
    const row = (pid, label, checked, cover) => `<label><input type="checkbox" data-list="${pid}" ${checked ? "checked" : ""}>${img(cover)}<span>${esc(label)}</span></label>`;
    const dialog = modal(`<h3>${esc(t.title)}</h3>
      <div class="lst memberships">${row(0, _t("Liked songs"), t.fav, t.cover)}
      ${PLAYLISTS.map(p => row(p.id, p.name, counts[p.id], p.cover)).join("")}</div>
      <div class="row2"><button class="secbtn" data-cancel>${_t("Cancel")}</button>
      <button class="secbtn" id="saveMembership">${_t("Save")}</button></div>`);
    dialog.querySelector("[data-cancel]").onclick = () => dialog.remove();
    $("#saveMembership").onclick = async e => {
      e.target.disabled = true;
      const changes = [...dialog.querySelectorAll("[data-list]")].filter(c => c.defaultChecked !== c.checked);
      const add = changes.filter(c => c.checked && +c.dataset.list).map(c => +c.dataset.list);
      try {
        if (add.length) await api("/api/playlists/add", {ids:[id], pids:add, mode:Object.fromEntries(add.map(pid => [pid,"new"]))});
        for (const c of changes) {
          const pid = +c.dataset.list;
          if (!pid) await toggleFav(id);
          else if (!c.checked) {
            for (let i = 0; i < counts[pid]; i++) await plRemove(pid, [id]);
          }
        }
        await loadPlaylists();
        renderSide();
        if (changes.length) toast(_t("Saved"));
      } catch (err) { toast(err.message); }
      finally { dialog.remove(); }
    };
  } catch (err) { toast(err.message); }
}

function listKey(e) {
  if (!curList || lyr.fs || menuEl || e.ctrlKey || e.metaKey || e.altKey) return false;
  const box = document.getElementById(curList.id);
  if (!box) return false;
  if (e.shiftKey && ["KeyQ","KeyN"].includes(e.code)) {
    const ids = selIds();
    if (!ids.length) return false;
    if (!e.repeat) api("/api/queue/add", {ids, next:e.code === "KeyN"})
      .then(() => toast(e.code === "KeyN" ? _t("Will play next") : _t("Added to queue")))
      .catch(err => toast(err.message));
    return true;
  }
  if (!["ArrowUp","ArrowDown"].includes(e.key)) return false;
  const step = e.key === "ArrowUp" ? -1 : 1;
  const ids = curList.ids;
  let i = SELL === curList.id && SEL.size ? curList.cursor ?? SEL_ANCHOR : null;
  if (i == null) i = step > 0 ? -1 : ids.length;
  do { i += step; } while (i >= 0 && i < ids.length && !ids[i]);
  if (!ids[i]) return true;
  if (!e.shiftKey || SELL !== curList.id || SEL_ANCHOR == null) SEL_ANCHOR = i;
  curList.cursor = i;
  SELL = curList.id;
  SEL.clear();
  for (const id of ids.slice(Math.min(i, SEL_ANCHOR), Math.max(i, SEL_ANCHOR)+1)) if (id) SEL.add(id);
  const main = $("#main"), y = box.getBoundingClientRect().top - main.getBoundingClientRect().top + i * RH;
  if (y < 56) main.scrollTop += y - 56;
  else if (y + RH > main.clientHeight) main.scrollTop += y + RH - main.clientHeight;
  drawList();
  selPaint();
  return true;
}

function descriptionLinks(text) {
  return text.split(/(https?:\/\/[^\s<>"']+)/ig).map((part,i) => {
    if (!(i % 2)) return esc(part);
    const url = part.replace(/[.,;)]+$/, "");
    return `<button class="descLink" data-web-link="${esc(url)}">${esc(url)}</button>${esc(part.slice(url.length))}`;
  }).join("");
}

const hiddenRecs = new Set(savedList("hiddenRecs"));
document.addEventListener("click", e => {
  const hide = e.target.closest("[data-hide-rec]");
  if (hide) {
    hiddenRecs.add(+hide.dataset.hideRec);
    lsSet("hiddenRecs", JSON.stringify([...hiddenRecs]));
    hide.closest(".recrow").remove();
    toast(_t("Hidden from recommendations"));
  }
  const link = e.target.closest("[data-web-link]");
  if (!link) return;
  const url = link.dataset.webLink;
  if (!/^https?:\/\//i.test(url)) return;
  actionMenu(e.clientX, e.clientY, [
    [_t("Open in browser"), () => window.open(url, "_blank", "noopener,noreferrer")],
    [_t("Copy link"), () => copyText(url)]
  ]);
});

function skeleton() {
  return '<div class="placeholderRows" aria-busy="true">' + '<div><i></i><span></span></div>'.repeat(5) + '</div>';
}

function releaseLabel(date) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return esc(date || "");
  const when = new Date(date + "T00:00:00");
  const days = Math.ceil((when - Date.now()) / 86400000);
  return `<span title="${esc(when.toLocaleDateString(LANG, {dateStyle:"long"}))}">${days > 0 ? _t("In {n} days", {n:days}) : date.slice(0,4)}</span>`;
}

async function showPreview(url) {
  const box = modal('<div id="previewBody">' + skeleton() + '</div>');
  const host = box.querySelector("#previewBody");
  try {
    let data;
    if (downloaderAvailable) {
      try { data = await af("resolve", {url}); }
      catch (err) { clog("Catalog lookup: " + err.message); }
    }
    if (!data?.tracks?.length) data = await api("/api/catalog-preview?url="+encodeURIComponent(url));
    if (!host.isConnected) return;
    const rows = data.tracks.map((t,i) => {
      const artist = t.artists?.join(", ") || t.artist || "";
      const own = T.find(x => norm(x.title) === norm(t.title) && norm(x.artist) === norm(artist));
      return `<div class="previewRow"><span>${i+1}</span><div>${esc(t.title)}<div class="muted">${esc(artist)}</div></div>
        ${own ? `<button data-playone="${own.id}">${IC.play}</button>` : ""}${fmt((t.duration_ms || t.duration || 0)/1000)}</div>`;
    });
    host.innerHTML = `<div class="row2">${/^https:\/\//.test(data.cover) ? `<img width="80" src="${esc(data.cover)}">` : ""}<h3>${esc(data.name || "")}</h3></div>
      <div class="previewList">${rows.join("")}</div>`;
  } catch (err) { host.textContent = _t("Preview unavailable"); }
  if (downloaderAvailable) {
    const b = document.createElement("button");
    b.className = "secbtn"; b.textContent = _t("Download");
    b.onclick = () => { box.remove(); DLWANT = url; go("download"); };
    host.appendChild(b);
  }
  const close = document.createElement("button");
  close.className = "secbtn"; close.textContent = _t("Close");
  close.onclick = () => box.remove();
  host.appendChild(close);
}

function copyTags(t,x,y) {
  const fields = [["title","Title"],["artist","Artist"],["album","Album"],["albumartist","Album artist"],["genre","Genre"],["year","Year"],["track","Track"],["disc","Disc"],["isrc","ISRC"]];
  actionMenu(x,y,fields.filter(([k]) => t[k]).map(([k,label]) => [
    _t(label) + " · " + t[k], () => copyText(String(t[k]))
  ]));
}

function presetButtons(s,send) {
  const box = $("#userPresets");
  const all = savedList("eqPresets");
  function save() {
    lsSet("eqPresets", JSON.stringify(all));
    presetButtons(s,send);
  }
  box.replaceChildren();
  for (const preset of all) {
    const btn = document.createElement("button");
    btn.className = "secbtn"; btn.textContent = preset.name;
    btn.onclick = () => {
      drawEq({...s,eq_preamp_db:preset.pre,eq_bands_db:preset.bands});
      send();
    };
    const del = document.createElement("button");
    del.textContent = "×"; del.title = _t("Remove") + " " + preset.name;
    del.onclick = () => { if (confirm(del.title + "?")) { all.splice(all.indexOf(preset),1); save(); } };
    box.append(btn,del);
  }
  $("#savePreset").onclick = () => {
    const name = prompt(_t("Preset name"))?.trim();
    if (!name) return;
    const preset = {name,pre:+$("#eqpre").value,bands:EQ_FREQS.map((_,i)=>+$("#eqb"+i).value)};
    const i = all.findIndex(p => p.name === name);
    if (i < 0) all.push(preset);
    else if (confirm(_t("Replace preset?"))) all[i] = preset;
    save();
  };
}

async function batchTags(ids) {
  const keys = [["artist","Artist"],["album","Album"],["albumartist","Album artist"],["genre","Genre"],["date","Release date"],["composer","Composer"],["copyright","Copyright"],["disc","Disc"]];
  const dialog = modal(`<h3>${_t("Edit tags…")} · ${ids.length}</h3><div class="tags2">
    ${keys.map(([k,l])=>`<label>${_t(l)}<input data-batch="${k}" placeholder="${_t("Keep existing")}"></label>`).join("")}
    <label><input type="checkbox" id="renumber"> ${_t("Number tracks in selection order")}</label></div>
    <div class="row2"><button class="secbtn" id="batchCancel">${_t("Cancel")}</button><button class="secbtn" id="batchSave">${_t("Save")}</button></div>`);
  $("#batchCancel").onclick = () => dialog.remove();
  $("#batchSave").onclick = async e => {
    const body = {};
    for (const input of dialog.querySelectorAll("[data-batch]")) if (input.value.trim()) body[input.dataset.batch] = input.value.trim();
    const number = $("#renumber").checked;
    if (!number && !Object.keys(body).length) return;
    if (!confirm(_t("Apply changes to {n} tracks?",{n:ids.length}))) return;
    e.target.disabled = true;
    try {
      for (const [i,id] of ids.entries()) {
        e.target.textContent = (i+1)+" / "+ids.length;
        await api("/api/tags/"+id,number ? {...body,track:i+1} : body,"PUT");
      }
      toast(_t("Tags saved"));
    } catch (err) { toast(err.message); }
    finally { dialog.remove(); await loadLibrary(); }
  };
}

function setupOptions(settings) {
  const clear = $("#clearMedia");
  const update = data => {
    $("#cacheSize").textContent = (data.bytes / 1048576).toFixed(1) + " MB";
    clear.disabled = !data.count;
  };
  api("/api/cache/media").then(data => { if (clear.isConnected) update(data); }).catch(e => toast(e.message));
  clear.onclick = async () => {
    if (!confirm(_t("Clear cached streams and waveforms?"))) return;
    try { update(await api("/api/cache/media/clear", {})); } catch (err) { toast(err.message); }
  };
  $("#resetHidden").onclick = () => {
    hiddenRecs.clear();
    lsSet("hiddenRecs","[]");
    toast(_t("Saved"));
  };
  const tray = $("#trayColor");
  tray.value = settings.tray_color || "default";
  tray.onchange = async () => {
    try {
      await api("/api/settings", {tray_color:tray.value},"PUT");
      toast(_t("Applies on next launch"));
    } catch (e) { toast(e.message); }
  };
  miniGallery();
  $("#skinFile").onchange = async e => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const r = await fetch("/api/mini/skin",{method:"POST",body:f,headers:{"Content-Type":"application/octet-stream"}});
      if (!r.ok) throw new Error(_t("Unsupported skin"));
      const skins = savedList("miniSkins");
      const skin = {...await r.json(),name:f.name,id:crypto.randomUUID()};
      skins.push(skin);
      localStorage.setItem("miniSkins",JSON.stringify(skins));
      miniGallery();
    } catch(err) { toast(err.message); }
  };
}

function miniImage(skin) { return "data:" + "image/png;base64," + skin.png; }
function miniStyles() {
  return [{id:"wide",layout:"wide",name:_t("Horizontal")},{id:"tall",layout:"tall",name:_t("Vertical")},...savedList("miniSkins")];
}
function miniGallery() {
  const gallery = $("#miniGallery");
  gallery.replaceChildren();
  for (const skin of miniStyles()) {
    const button = document.createElement("button");
    button.className = "secbtn";
    button.setAttribute("aria-pressed",skin.id === (LOOK.miniSkin || "wide"));
    const sample = document.createElement("span");
    sample.className = "miniSample " + skin.layout;
    if (skin.png) sample.style.backgroundImage = "url("+miniImage(skin)+")";
    sample.innerHTML = `<i></i><span>${IC.play}</span>`;
    button.append(sample,skin.name);
    button.onclick = () => { LOOK.miniSkin = skin.id; saveLook(); miniGallery(); };
    gallery.appendChild(button);
    if (skin.png) {
      const del = document.createElement("button");
      del.title = _t("Remove"); del.textContent = "×";
      del.onclick = () => {
        if (!confirm(_t("Remove")+" "+skin.name+"?")) return;
        localStorage.setItem("miniSkins",JSON.stringify(savedList("miniSkins").filter(x => x.id !== skin.id)));
        if (LOOK.miniSkin === skin.id) { LOOK.miniSkin = "wide"; saveLook(); }
        miniGallery();
      };
      gallery.appendChild(del);
    }
  }
}

function styleMini() {
  const style = miniStyles().find(x => x.id === LOOK.miniSkin);
  const tall = style?.layout === "tall";
  const mini = $("#mini");
  mini.classList.toggle("tall", tall);
  mini.classList.toggle("skinned", !!style?.png);
  mini.style.backgroundImage = style?.png ? "linear-gradient(#0007,#0009),url("+miniImage(style)+")" : "";
  return tall;
}

function lyricsControls(open) {
  document.body.classList.toggle("lyricsOpen",open);
  const host = open ? $("#lyControls") : $(".pbar");
  host.append($(".ctr"), $(".extra"));
  const menu = $("#playOptions");
  if (open) {
    $("#bmore").before(...menu.children);
  } else {
    menu.append($("#bminibar"), $("#bsleep"), $("#bspeed"), $("#boutput"));
  }
  paintPlaybackModes();
  requestAnimationFrame(() => { tick(); setSlider("#vol",Math.min(1,(S.volume || 0)/100)); });
}

const SETTINGS_ICONS = {
  updates: '<rect width="20" height="14" x="2" y="3" rx="2"/><line x1="8" x2="16" y1="21" y2="21"/><line x1="12" x2="12" y1="17" y2="21"/>',
  lang: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
  play: '<path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"/>',
  look: '<circle cx="13.5" cy="6.5" r=".5"/><circle cx="17.5" cy="10.5" r=".5"/><circle cx="8.5" cy="7.5" r=".5"/><circle cx="6.5" cy="12.5" r=".5"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
  lib: '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>',
  acc: '<circle cx="12" cy="8" r="4.5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
  ext: '<path d="M2 10v3"/><path d="M6 6v11"/><path d="M10 3v18"/><path d="M14 8v7"/><path d="M18 5v13"/><path d="M22 10v3"/>',
  data: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
  next: '<path d="m9 18 6-6-6-6"/>',
  keys: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8"/>',
  tools: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.6-3.6a6 6 0 0 1-7.7 7.7l-7.2 7.2a2.1 2.1 0 0 1-3-3l7.2-7.2a6 6 0 0 1 7.7-7.7Z"/>',
  back: '<path d="m15 18-6-6 6-6"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>'
};

function settingsIcon(key, kind = "") {
  return `<svg class="lu ${kind}" viewBox="0 0 24 24" aria-hidden="true">${SETTINGS_ICONS[key]}</svg>`;
}

function settingsCategory(id, title) {
  const descriptions = {
    lang: [_t("App language")],
    updates: ["AudioForge Player", _t("Downloader")],
    look: [_t("Color"), _t("Background"), _t("Corners"), _t("Mini player")],
    play: [_t("Audio output device"), _t("Crossfade between songs"), _t("Equalizer")],
    lib: [_t("Music folders"), _t("Lyrics"), _t("Blocked artists")],
    acc: ["Last.fm", "ListenBrainz", "Discord"],
    ext: [_t("Phone remote"), _t("Check dependencies")],
    data: [_t("Export data"), _t("Import data")],
    keys: [_t("Playback"), _t("Volume"), _t("Search")],
    tools: [_t("Library"), _t("Playlists"), _t("Lyrics")]
  };
  return `${settingsIcon(id, "categoryIcon")}${settingsIcon("back", "categoryBack")}
    <span class="categoryText"><b>${esc(title)}</b><small>${esc(descriptions[id].join(" · "))}</small></span>
    ${settingsIcon("next", "categoryNext")}`;
}

function bindSettingsNavigation(initial) {
  const page = $(".settingsPage");
  const sections = [...page.querySelectorAll(".set > details")];
  const tools = page.querySelector(".settingsTools");
  const search = $("#settingsFilter"), toggle = $("#settingsSearchToggle");
  const normalize = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const filter = () => {
    const query = normalize(search.value.trim());
    const active = sections.find(section => section.open);
    page.classList.toggle("hasSection", !!active);
    let matches = 0;
    for (const section of [...sections, tools]) {
      section.hidden = active ? section !== active : !!query && !normalize(section.textContent).includes(query);
      if (!section.hidden) matches++;
    }
    $("#noSettings").hidden = matches > 0;
  };
  $("#settingsBack").onclick = () => history.back();
  toggle.onclick = () => {
    search.hidden = !search.hidden;
    toggle.setAttribute("aria-expanded", String(!search.hidden));
    if (search.hidden) { search.value = ""; filter(); }
    else search.focus();
  };
  search.oninput = filter;
  search.onkeydown = event => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      toggle.click();
      toggle.focus();
    }
  };
  const main = $("#main");
  let position = 0;
  for (const section of sections) {
    const summary = section.querySelector("summary");
    summary.onclick = event => {
      event.preventDefault();
      if (!section.open) position = main.scrollTop;
      section.open = !section.open;
      if (section.open) summary.setAttribute("aria-label", _t("Back"));
      else summary.removeAttribute("aria-label");
      filter();
      main.scrollTop = section.open ? 0 : position;
    };
  }
  const target = sections.find(section => section.id === "sg-" + initial);
  if (target) target.querySelector("summary").click();
}
