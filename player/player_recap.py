from fastapi import APIRouter, HTTPException

import libtools
import player_state
from applications import app
from i18n_es import MONTHS_ES as _MONTHS_ES


router = APIRouter(dependency_overrides_provider=app)


@router.get("/api/wrapped", include_in_schema=False)
@router.get("/api/recap")
def get_recap(year: int | None = None, month: int | None = None):
    if year is not None and (year < 0 or year > 9999 or (year == 9999 and month not in range(1, 12))):
        raise HTTPException(400)
    w = libtools.recap(player_state.db, year, month)
    if player_state.settings().get("lang") == "es" and isinstance(w, dict) and w.get("period"):
        p = w["period"]
        for en, es in zip(libtools.MONTHS, _MONTHS_ES):
            p = p.replace(en, es)
        w["period"] = player_state.tr("All") if p == "All" else p
    return w
