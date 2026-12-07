"""How build_assets levels the UI sounds: by loudness per role, never past the peak ceiling."""

from skyward.launcher.build_assets import LOUDNESS, LOUDNESS_DEFAULT, PEAK_CEILING, SHORT_PEAK, sound_gain


def test_a_sound_is_brought_to_its_roles_loudness():
    assert sound_gain("focus3", -34.0, -12.0) == LOUDNESS["focus"] + 34.0
    assert sound_gain("start", -12.0, -3.0) == LOUDNESS["start"] + 12.0  # turned down
    assert sound_gain("ok", -25.0, -10.0) == LOUDNESS_DEFAULT + 25.0


def test_a_faint_sound_with_a_sharp_click_stops_at_the_peak_ceiling():
    # one loud click and a faint tail: raising it all the way would clip
    assert sound_gain("quest_focus", -37.0, -8.0) == PEAK_CEILING + 8.0


def test_a_sound_too_short_to_measure_is_levelled_by_its_peak():
    assert sound_gain("prevnext", None, -18.0) == SHORT_PEAK + 18.0
