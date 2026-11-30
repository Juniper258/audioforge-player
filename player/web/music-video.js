(function () {
  "use strict";

  function embedUrl(id) {
    if (typeof id !== "string" || id.length !== 11 || !/^[A-Za-z0-9_-]+$/.test(id)) return null;
    return "https://www.youtube-nocookie.com/embed/" + id + "?autoplay=1&playsinline=1&rel=0&enablejsapi=1&origin=" + encodeURIComponent(location.origin);
  }

  function create({ api, endpoint, translate, pause, notify }) {
    let view, menu, selection = Promise.resolve();
    function entry(text, run, disabled) {
      const el = document.createElement("button");
      el.type = "button";
      el.className = "mi";
      el.disabled = !!disabled;
      const label = document.createElement("span");
      label.textContent = translate(text);
      el.append(label);
      if (run) el.onclick = e => { e.stopPropagation(); run(); };
      return el;
    }
    function paint(v) {
      v.art.classList.toggle("video-active", !!v.frame);
      renderMenu();
    }
    function close() {
      if (!view) return;
      view.opening = null;
      if (view.frame) view.frame.remove();
      view.frame = null;
      view.choices = false;
      paint(view);
    }
    function detach() {
      if (!view) return;
      close();
      view.search.abort();
      view = null;
      renderMenu();
    }
    function show(v) {
      const item = v.videos[v.index];
      const src = item && embedUrl(item.id);
      if (!src) return;
      const frame = document.createElement("iframe");
      frame.className = "music-video-frame";
      frame.title = item.title;
      frame.referrerPolicy = "strict-origin-when-cross-origin";
      frame.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
      frame.allowFullscreen = true;
      frame.src = src;
      frame.onload = () => frame.contentWindow && frame.contentWindow.postMessage(JSON.stringify({ event: "listening", id: 1 }), "https://www.youtube-nocookie.com");
      if (v.frame) v.frame.replaceWith(frame);
      else v.art.append(frame);
      v.frame = frame;
      v.tried.add(item.id);
      paint(v);
    }
    function fail(v) {
      const next = v.videos.findIndex(item => !v.tried.has(item.id));
      if (next >= 0) { v.index = next; show(v); return; }
      close();
      notify(translate("YouTube does not allow this video here"));
    }
    function onMessage(e) {
      if (!view || !view.frame || e.source !== view.frame.contentWindow || !/^https:\/\/www\.youtube(-nocookie)?\.com$/.test(e.origin)) return;
      let data;
      try { data = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
      if (data && data.event === "onError") fail(view);
    }
    async function start(v) {
      if (v.frame || v.opening) return;
      const opening = v.opening = {};
      try {
        const pending = pause(v.id);
        if (pending) await pending;
        if (view === v && v.opening === opening && v.art.isConnected) show(v);
      } catch (err) {
        if (view === v && v.opening === opening) notify(err.message);
      } finally {
        if (v.opening === opening) v.opening = null;
      }
    }
    function select(v, index) {
      v.index = index;
      v.tried.delete(v.videos[index].id);
      v.choices = false;
      show(v);
      const { id } = v.videos[index];
      selection = selection.then(() => api(endpoint + v.id, { id }, "PUT"))
        .catch(err => notify(err.message));
    }
    function choiceButton(v, item, index) {
      const el = entry("");
      el.classList.add("music-video-choice");
      el.setAttribute("aria-pressed", String(index === v.index));
      const img = document.createElement("img");
      img.alt = "";
      img.referrerPolicy = "no-referrer";
      img.src = "https://i.ytimg.com/vi/" + item.id + "/default.jpg";
      const text = document.createElement("span");
      const title = document.createElement("strong"), channel = document.createElement("small");
      title.textContent = item.title;
      channel.textContent = item.channel;
      text.append(title, channel);
      el.replaceChildren(img, text);
      el.onclick = () => { select(v, index); menu.done(); };
      return el;
    }
    function renderMenu() {
      if (!menu) return;
      if (!menu.box.isConnected) { menu = null; return; }
      const v = view, box = menu.box, done = menu.done, list = [];
      if (!v) { box.replaceChildren(); return; }
      if (v.state === "loading") list.push(entry("Searching music video…", null, true));
      else if (v.state === "error") list.push(entry("Music video search is unavailable", null, true));
      else if (!v.videos.length) list.push(entry("No official music video found", null, true));
      else if (!v.frame) list.push(entry("Watch music video", () => { start(v); done(); }));
      else {
        list.push(entry("Back to the song", () => { close(); done(); }));
        if (v.videos.length > 1) {
          list.push(entry("Another video", () => { select(v, (v.index + 1) % v.videos.length); done(); }));
          const choose = entry("Choose video", () => { v.choices = !v.choices; renderMenu(); });
          choose.setAttribute("aria-expanded", String(!!v.choices));
          list.push(choose);
          if (v.choices) v.videos.forEach((item, index) => list.push(choiceButton(v, item, index)));
        }
      }
      box.replaceChildren(...list);
    }
    function bindMenu(box, done) {
      menu = { box, done };
      renderMenu();
    }
    function sync(art, id, enabled) {
      if (!art || !id || !enabled) { detach(); return; }
      if (view && view.art === art && view.id === id) return;
      detach();
      const v = view = {
        art, id, state: "loading", choices: false, tried: new Set(), search: new AbortController(), videos: [],
      };
      renderMenu();
      api(endpoint + id, undefined, undefined, v.search.signal).then(result => {
        if (view !== v) return;
        v.videos = result.videos.filter(item => item && embedUrl(item.id));
        v.state = "ready";
        v.index = Math.max(0, v.videos.findIndex(item => item.id === result.selected));
        paint(v);
      }).catch(() => {
        if (view === v) { v.state = "error"; renderMenu(); }
      });
    }
    window.addEventListener("message", onMessage);
    window.addEventListener("pagehide", close);
    document.addEventListener("visibilitychange", () => { if (document.hidden) close(); });
    return { sync, close, detach, bindMenu, available: () => !!view, active: () => !!(view && (view.frame || view.opening)) };
  }

  window.MusicVideo = { create, embedUrl };
})();
