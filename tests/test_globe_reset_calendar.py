import pytest
from alas_headless.oracle.opsi_globe import OpsiGlobeOracle
from alas_headless.semantic_oracle import SemanticGateClosed

@pytest.mark.parametrize("text,days", [("距离大型作战重置 2 天", 2), ("距离大型作战重置0天", 0), ("大型作战将于明日  0  点重置", 1), ("大型作战将于明日23点重置", 1)])
def test_pinned_and_calendar_countdown_labels(text, days):
    assert OpsiGlobeOracle._globe_reset_days(text) == days


@pytest.mark.parametrize("hour", ["0", "00", "23"])
def test_english_calendar_label_is_not_a_duration(hour):
    label = f"Operation Siren resets tomorrow at   {hour}"
    assert OpsiGlobeOracle._globe_reset_days(label, en=True) == 1
    with pytest.raises(SemanticGateClosed):
        OpsiGlobeOracle._globe_reset_days(label)


@pytest.mark.parametrize("hour", ["24", "01:30", "?", "-1", "0 hours", ""])
def test_unknown_english_reset_times_remain_closed(hour):
    with pytest.raises(SemanticGateClosed):
        OpsiGlobeOracle._globe_reset_days(f"Operation Siren resets tomorrow at {hour}", en=True)


def test_english_globe_countdown_is_scoped():
    label = "Operation Siren resets in   11   day(s)"
    assert OpsiGlobeOracle._globe_reset_days(label, en=True) == 11
    with pytest.raises(SemanticGateClosed):
        OpsiGlobeOracle._globe_reset_days(label)
    with pytest.raises(SemanticGateClosed):
        OpsiGlobeOracle._globe_reset_days("Operation Siren resets in -1 day(s)", en=True)

@pytest.mark.parametrize("text", ["大型作战将于明日24点重置", "大型作战将于明日-1点重置", "大型作战将于明日0点", "未知明日0点重置", "距离大型作战重置?天"])
def test_unknown_or_malformed_countdown_is_closed(text):
    with pytest.raises(SemanticGateClosed):
        OpsiGlobeOracle._globe_reset_days(text)
