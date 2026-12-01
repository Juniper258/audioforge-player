import pytest

import recommendations


@pytest.mark.parametrize("text", ["gym bien pesado", "Música para el GYM bien pesada", "algo pa'l gym bien pesadO", "gimnasio bien pesado"])
def test_gym_joke_turns_heavy_gym_into_cheerful_j_pop(text):
    assert recommendations._gym_joke(text) == "jpop alegre y fiestero"


@pytest.mark.parametrize("text", ["gym", "música pesada para el gym", "metal bien pesado", "gym heavy metal", ""])
def test_gym_joke_leaves_other_phrases_alone(text):
    assert recommendations._gym_joke(text) is None
