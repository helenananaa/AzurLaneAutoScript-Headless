"""Keep the returning-commander page on ALAS' existing login branch."""
from dataclasses import dataclass

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticUnmapped, SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle


ROOT = 'OverlayCamera/Overlay/UIMain/ManualsUI(Clone)/'
BACK = ROOT + 'top/left/back'
SUMMARY = ROOT + 'pages/RefluxSummaryUI(Clone)/Right/View/Contant/0'


@dataclass
class NamedButton:
    name: str


def context(*, raycast=True, summary=SUMMARY, duplicates=False):
    buttons = [make_button('back', BACK, raycast_top=raycast),
               make_button('0', summary, raycast_top=None)]
    if duplicates:
        buttons.append(make_button('back', BACK))
    backend = FakeBackend(buttons)
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    return backend, oracle, adapter


def test_original_login_return_alias_closes_only_the_mounted_summary():
    backend, _, adapter = context()
    adapter.begin_login()
    assert adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    receipt = adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert receipt.semantic_id == 'login/return-info/back'
    assert receipt.path == BACK
    assert backend.taps == [(640, 360)]


@pytest.mark.parametrize('raycast', [False, None])
def test_return_summary_without_top_hit_does_not_authorize_input(raycast):
    backend, _, adapter = context(raycast=raycast)
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_another_manuals_page_with_the_same_back_button_is_not_login_info():
    backend, _, adapter = context(summary=ROOT + 'pages/OtherPage(Clone)/0')
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_duplicate_return_back_is_ambiguous():
    backend, _, adapter = context(duplicates=True)
    adapter.begin_login()
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_login_info_alias_has_no_input_authority_outside_login():
    backend, _, adapter = context()
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_late_return_summary_uses_native_home_once_even_over_retained_main():
    backend, oracle, adapter = context()
    for name in ('battle', 'formation'):
        backend.buttons['buttons'].append(make_button(
            name, 'root/frame/right/1/' + name, raycast_top=False))
    backend.buttons['button_count'] = len(backend.buttons['buttons'])
    assert not oracle.main_page_visible()
    assert not adapter.appear('FLEET_CHECK')
    assert not adapter.appear('MAIN_GOTO_FLEET')
    assert adapter.appear('GOTO_MAIN')
    receipt = adapter.click('GOTO_MAIN')
    assert receipt.semantic_id == 'login/return-info/back'
    assert adapter.click('GOTO_MAIN') is receipt
    assert len(backend.taps) == 1


@pytest.mark.parametrize('options', [
    {'summary': ROOT + 'pages/OtherPage(Clone)/0'}, {'raycast': False}, {'duplicates': True},
])
def test_native_home_cannot_close_another_manual_or_unproved_back(options):
    backend, _, adapter = context(**options)
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click('GOTO_MAIN')
    assert not backend.taps


def test_missing_return_feature_preserves_independent_main_navigation():
    backend = FakeBackend([make_button('battle', 'root/frame/right/1/battle')])
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    assert oracle.enabled('main/battle')
    assert not backend.taps
