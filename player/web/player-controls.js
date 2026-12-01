(function () {
  const labels = {
    seek_back: "Skip backward", seek_forward: "Skip forward",
    zoom_in: "Zoom in", zoom_out: "Zoom out", zoom_reset: "Reset zoom"
  };
  const icons = {
    back: 'M3 11a9 9 0 1 1 2 7M3 5v6h6m2 1-2 2 2 2m-2-2h7',
    forward: 'M21 11a9 9 0 1 0-2 7m2-13v6h-6m-2 1 2 2-2 2m2-2H8',
    clear: 'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7'
  };
  function code(event) {
    let { code, shiftKey } = event;
    if (event.ctrlKey && !event.altKey && !event.metaKey) {
      if (code === "NumpadAdd" || event.key === "+") { code = "Equal"; shiftKey = false; }
      if (code === "NumpadSubtract" || event.key === "-") { code = "Minus"; shiftKey = false; }
      if (code === "Numpad0") code = "Digit0";
    }
    return [event.ctrlKey && "Ctrl", event.altKey && "Alt", shiftKey && "Shift", event.metaKey && "Meta", code].filter(Boolean).join("+");
  }
  function zoom() {
    let percent = 100;
    try { percent = Math.max(60, Math.min(150, Number(localStorage.getItem("af_ui_zoom")) || 100)); } catch (_) {}
    const apply = () => { document.documentElement.style.zoom = percent === 100 ? "" : String(percent / 100); };
    apply();
    return direction => {
      percent = direction ? Math.max(60, Math.min(150, percent + 10 * direction)) : 100;
      apply();
      try { localStorage.setItem("af_ui_zoom", String(percent)); } catch (_) {}
    };
  }
  function button(element, icon, label, action) {
    element.innerHTML = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' + icons[icon] + '"/></svg>';
    element.title = label;
    element.setAttribute("aria-label", label);
    element.onclick = action;
  }
  function fade(audio, base) {
    let timer = null, prepared = false;
    function cancel() {
      if (timer === null && !prepared) return;
      clearTimeout(timer);
      timer = null;
      prepared = false;
      audio.volume = base();
    }
    function prepare() {
      cancel();
      audio.volume = 0;
      if (audio.volume === 0) { prepared = true; return true; }
      audio.volume = base();
      return false;
    }
    function ramp(target, done) {
      if (prepared) prepared = false; else cancel();
      const from = audio.volume, started = performance.now();
      if (from === target) { done?.(); return; }
      function tick() {
        const progress = Math.min(1, (performance.now() - started) / 250);
        audio.volume = from + (target - from) * progress;
        if (progress < 1 && (audio.volume !== from || progress === 0)) {
          timer = setTimeout(tick, 25);
        } else {
          timer = null;
          done?.();
          audio.volume = base();
        }
      }
      timer = setTimeout(tick, 25);
    }
    return { cancel, prepare, ramp, active: () => prepared || timer !== null };
  }
  function systemWakeLock(api) {
    let wanted = false, pending = false, lock = null, unavailable = false;
    return async function sync(active) {
      wanted = active;
      if (!active && lock) {
        const previous = lock;
        lock = null;
        try { await previous.release(); } catch (_) {}
      }
      if (!active || !api || unavailable || pending || (lock && !lock.released)) return;
      pending = true;
      try {
        const acquired = await api.request("system");
        if (wanted && acquired.type === "system") lock = acquired;
        else {
          if (acquired.type !== "system") unavailable = true;
          await acquired.release();
        }
      } catch (error) {
        if (error?.name === "TypeError" || error?.name === "NotSupportedError") unavailable = true;
      } finally {
        pending = false;
      }
    };
  }
  window.AudioForgeControls = { labels, code, zoom, button, fade, systemWakeLock };
})();
