(function (root) {
  var CMDS = {
    nombre: "title", titulo: "title", cancion: "title", name: "title", title: "title", song: "title",
    artista: "artist", artist: "artist",
    album: "album", disco: "album",
    playlist: "playlist", lista: "playlist"
  };
  function norm(x) { return String(x || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase(); }
  function parse(text) {
    var input = String(text || "").trim();
    var m = /^\/([^\s:]+)(?::|\s+|$)([\s\S]*)$/.exec(input);
    var key = m && norm(m[1]);
    var cmd = key && Object.prototype.hasOwnProperty.call(CMDS, key) ? CMDS[key] : null;
    if (!cmd) return { cmd: null, words: norm(input).split(/\s+/).filter(Boolean) };
    return { cmd: cmd, words: norm(m[2]).split(/\s+/).filter(Boolean) };
  }
  var normalized = new WeakMap();
  function match(p, rec) {
    if (!p.words.length) return true;
    var field = p.cmd === "title" || p.cmd === "artist" || p.cmd === "album" ? p.cmd : "";
    var raw = field ? rec[field] : [rec.title, rec.artist, rec.album].join(" ");
    var cached = normalized.get(rec);
    if (!cached || cached.raw !== raw) {
      cached = { raw: raw, text: norm(raw) };
      normalized.set(rec, cached);
    }
    return p.words.every(function (w) { return cached.text.indexOf(w) >= 0; });
  }
  var SCOPES = { songs: [null, "title", "artist", "album"], album: [null, "album", "artist"], artist: [null, "artist"], playlist: [null, "playlist"] };
  function scope(p, kind) { return SCOPES[kind].indexOf(p.cmd) >= 0; }
  var api = { parse: parse, match: match, scope: scope, norm: norm };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.searchCmd = api;
})(this);
