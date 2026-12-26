from pathlib import Path
from types import SimpleNamespace

import pytest
from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle


def test_empty_story_surface_is_a_typed_idle_boundary():
    backend = FakeBackend([])
    assert make_oracle(backend).event_story_surface_absent()
    assert backend.taps == []


def test_partial_or_upstream_story_family_does_not_become_idle():
    backend = FakeBackend([make_button('unknown',
        'OverlayCamera/Overlay/UIOverlay/UpdatedStoryUI(Clone)/unknown')])
    with pytest.raises(SemanticGateClosed, match='incomplete or unsupported'):
        make_oracle(backend).event_story_surface_absent()
    assert backend.taps == []


def test_story_collection_page_does_not_block_other_native_page_handlers():
    backend = FakeBackend([make_button('back',
        'OverlayCamera/Overlay/UIMain/EventStoryScene(Clone)/back')])
    assert make_oracle(backend).event_story_surface_absent()
    assert backend.taps == []


@pytest.mark.parametrize('unsupported', [False, True])
def test_original_story_handler_never_falls_through_to_pixels(unsupported):
    from tests.test_alas_config_branch_compatibility import method
    story_skip = method("module/handler/info_handler.py", "InfoHandler", "story_skip")

    def absent():
        if unsupported:
            raise SemanticGateClosed('mounted story surface is incomplete or unsupported')
        return True

    oracle = SimpleNamespace(event_story_skip_prompt_visible=lambda: False,
        event_story_dialogue_visible=lambda: False, event_story_surface_absent=absent)
    host = SimpleNamespace(device=SimpleNamespace(semantic_adapter=SimpleNamespace(
        open=lambda: SimpleNamespace(oracle=oracle, _frame_or_live_observation_oracle=lambda: oracle))))
    # No legacy timer, screenshot, OCR or template attributes are supplied.
    if unsupported:
        with pytest.raises(SemanticGateClosed, match='unsupported'):
            story_skip(host)
    else:
        assert story_skip(host) is False
