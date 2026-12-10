from app.modules.images.query import core_place, geographic_candidates


def test_core_place_strips_picture_words():
    assert core_place("Offatedo skyline") == "Offatedo"
    assert core_place("Lagos city view, Nigeria") == "Lagos"
    assert core_place("Skyline") == "Skyline"          # never strips down to nothing


def test_ladder_goes_from_place_to_area_to_country_to_generic():
    ladder = geographic_candidates("Offatedo skyline", region="Osun", country="Nigeria")
    assert ladder == [
        ("Offatedo Nigeria", "area"),
        ("Osun Nigeria", "area"),
        ("Nigeria travel landscape", "country"),
        ("travel destination landscape", "generic"),
    ]


def test_ladder_without_a_geocode_still_ends_in_a_picture():
    assert geographic_candidates("Offatedo skyline", region=None, country=None) == [("travel destination landscape", "generic")]


def test_region_equal_to_place_is_not_repeated():
    ladder = geographic_candidates("Osun", region="Osun", country="Nigeria")
    assert ("Osun Nigeria", "area") in ladder and len([q for q, _ in ladder if q == "Osun Nigeria"]) == 1
