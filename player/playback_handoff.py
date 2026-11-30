import re


class PlaybackHandoff:
    FRESH = 15
    MAX_IDS = 3000
    MAX_DEVS = 8

    def __init__(self):
        self.devs: dict[str, dict] = {}

    @staticmethod
    def _dev(dev) -> str:
        return re.sub(r"[^A-Za-z0-9_-]", "", str(dev or ""))[:32] or "web"

    def report(self, dev, name, tid, pos, playing, ids=None, qi=0, now=0.0) -> dict:
        dev = self._dev(dev)
        d = self.devs.pop(dev, None) or {"ids": None}
        self.devs[dev] = d
        stop = d.pop("stop", False)
        if ids is not None:
            d["ids"] = [int(x) for x in ids][:self.MAX_IDS]
        d.update(name=str(name or "")[:32], id=int(tid or 0), pos=max(0.0, float(pos or 0)),
                 playing=bool(playing) and not stop, qi=max(0, int(qi or 0)), ts=now)
        while len(self.devs) > self.MAX_DEVS:
            self.devs.pop(next(iter(self.devs)))
        return {"stop": stop, "needq": d["playing"] and d["ids"] is None}

    def _pos(self, d, now):
        return d["pos"] + (now - d["ts"] if d["playing"] else 0)

    def active(self, now):
        live = [(k, d) for k, d in self.devs.items() if d["playing"] and now - d["ts"] < self.FRESH]
        if not live:
            return None
        k, d = max(live, key=lambda x: x[1]["ts"])
        return {"dev": k, "name": d["name"], "id": d["id"], "pos": self._pos(d, now)}

    def take(self, dev, now):
        d = self.devs.get(self._dev(dev))
        if not d or not d["playing"] or now - d["ts"] >= self.FRESH:
            return None
        ids, qi = d["ids"] or [d["id"]], d["qi"]
        if not (qi < len(ids) and ids[qi] == d["id"]):
            qi = ids.index(d["id"]) if d["id"] in ids else None
        out = (ids[qi:] if qi is not None else [d["id"]]), self._pos(d, now)
        d.update(playing=False, stop=True)
        return out
