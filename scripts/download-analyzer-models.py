#!/usr/bin/env python3
import sys
from pathlib import Path
from urllib.request import urlretrieve

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "player"))

import store

BASE = "https://essentia.upf.edu/models"
MODELS = (
    "music-style-classification/discogs-effnet/discogs-effnet-bs64-1.pb",
    *(
        f"classification-heads/{name.removesuffix('_regression')}/{name}-discogs-effnet-1.{extension}"
        for name in (
            "genre_discogs400", "mood_happy", "mood_sad", "mood_aggressive",
            "mood_relaxed", "mood_party", "danceability", "voice_instrumental",
            "gender", "approachability_regression", "engagement_regression",
        )
        for extension in ("pb", "json")
    ),
)


def main():
    target = store.models_dir()
    print("Essentia models © Universitat Pompeu Fabra, Music Technology Group")
    print("Model repository license: CC BY-NC-ND 4.0")
    print(f"Read the distributor's terms: {BASE}/LICENSE")
    if input(f"Download the models to {target}? [y/N] ").strip().lower() != "y":
        return
    target.mkdir(parents=True, exist_ok=True)
    for resource in ("LICENSE", *MODELS):
        path = target / Path(resource).name
        if path.exists():
            continue
        partial = path.with_suffix(path.suffix + ".partial")
        try:
            urlretrieve(f"{BASE}/{resource}", partial)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
