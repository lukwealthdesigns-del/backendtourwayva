"""Interface-translation rules: nothing the model returns is trusted until it keeps every placeholder. No model, no database."""
from app.modules.i18n import translator as tr
from app.modules.i18n.languages import BUNDLED, REMOTE_LANGUAGES, is_remote_language


def test_flatten_and_unflatten_round_trip():
    d = {"common": {"cancel": "Cancel", "ok": "OK"}, "nav": {"home": "Home"}, "n": 3}
    flat = tr.flatten(d)
    assert flat == {"common.cancel": "Cancel", "common.ok": "OK", "nav.home": "Home"}      # numbers are not text
    assert tr.unflatten(flat) == {"common": {"cancel": "Cancel", "ok": "OK"}, "nav": {"home": "Home"}}


def test_a_translation_must_keep_every_placeholder():
    assert tr.valid_translation("Hello {{name}}", "Habari {{name}}")
    assert tr.valid_translation("Hello {{ name }}", "Habari {{name}}")                      # spacing inside the braces does not matter
    assert not tr.valid_translation("Hello {{name}}", "Habari")                              # lost
    assert not tr.valid_translation("Hello {{name}}", "Habari {{jina}}")                     # renamed
    assert not tr.valid_translation("Hello {{name}}", "Habari {{name}} {{name}}")            # duplicated
    assert not tr.valid_translation("Cancel", "   ")
    assert not tr.valid_translation("OK", "x" * 500)                                          # absurdly long


def test_accept_keeps_good_strings_and_reports_bad_ones():
    batch = {"a": "Hi {{n}}", "b": "Bye", "c": "Go"}
    ok, bad = tr.accept(batch, {"a": "Salut {{n}}", "b": "", "c": "Aller"})
    assert ok == {"a": "Salut {{n}}", "c": "Aller"} and bad == ["b"]
    assert tr.accept(batch, {})[1] == ["a", "b", "c"]


def test_model_json_is_parsed_even_with_code_fences_and_chatter():
    assert tr.parse_model_json('```json\n{"a": "x"}\n```') == {"a": "x"}
    assert tr.parse_model_json('Here you go: {"a": "x", "b": 5}') == {"a": "x"}               # non-strings dropped
    for bad in ("", "no json", "[1,2]"):
        try:
            tr.parse_model_json(bad)
            raise AssertionError("should have raised")
        except ValueError:
            pass


def test_only_new_or_changed_english_is_translated():
    src = {"a": "One", "b": "Two", "c": "Three"}
    done = {"a": tr.text_hash("One"), "b": tr.text_hash("Two OLD")}
    assert tr.needs_translation(src, done) == {"b": "Two", "c": "Three"}


def test_batches_respect_key_and_size_limits():
    items = {f"k{i}": "x" * 100 for i in range(25)}
    out = list(tr.batches(items, max_keys=10, max_chars=100000))
    assert [len(b) for b in out] == [10, 10, 5]
    assert all(sum(len(v) for v in b.values()) <= 1500 for b in tr.batches(items, max_keys=100, max_chars=1500))
    assert sum(len(b) for b in tr.batches(items, 100, 1500)) == 25


def test_plural_categories_a_language_needs_fall_back_to_the_other_form():
    flat = tr.with_plural_aliases({"days_one": "{{count}} dia", "days_other": "{{count}} dias"})
    assert flat["days_few"] == flat["days_many"] == flat["days_two"] == flat["days_zero"] == "{{count}} dias"
    assert flat["days_one"] == "{{count}} dia"


def test_an_editors_correction_always_wins():
    b = tr.final_bundle({"common.cancel": "Machine", "nav.home": "Nyumbani"}, {"common.cancel": "Ghairi"})
    assert b["common"]["cancel"] == "Ghairi" and b["nav"]["home"] == "Nyumbani"


def test_the_prompt_protects_placeholders_and_brand_names():
    p = tr.system_prompt("Swahili", "sw")
    assert "Swahili" in p and "{{placeholder}}" in p and "TourWayva" in p


def test_hash_changes_when_content_changes():
    assert tr.bundle_hash({"a": {"b": "x"}}) != tr.bundle_hash({"a": {"b": "y"}}) and tr.bundle_hash({"a": 1, "b": 2}) == tr.bundle_hash({"b": 2, "a": 1})


def test_language_allowlist_has_100_plus_languages_and_never_overlaps_the_bundled_ones():
    assert len(REMOTE_LANGUAGES) + len(BUNDLED) >= 100
    assert not (set(REMOTE_LANGUAGES) & BUNDLED)
    assert is_remote_language("sw") and is_remote_language("pcm") and not is_remote_language("xx") and not is_remote_language("fr")
