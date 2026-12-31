"""CN official auto-search can announce its own switch back to fleet one."""
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.semantic.contracts import _CampaignFlowContext
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_text, make_ui,
)

LEVEL = 'LevelCamera/Canvas/LevelOrigin/top/LevelStageView(Clone)/'
MODAL = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
INFO = '当前选中舰队无法成型，将自动切换到<color=#92fc63>第一舰队</color>'


def fixture(drift=''):
    stage = [make_button('back_button', LEVEL+'top_stage/back_button', 63, 52, raycast_top=None),
             make_button('retreat_button', LEVEL+'bottom_stage/Normal/retreat_button', 720, 650, raycast_top=None),
             make_button('Off', LEVEL+'right_stage/event/collapse/LevelStageAutoFightPanel(Clone)/Off',
                         1200, 540, raycast_top=None)]
    if drift == 'no-owner':
        stage.pop()
    path = MODAL+'button_container/custom_button_1(Clone)'
    button = make_button('custom_button_1(Clone)', path, 640, 515, raycast_top=drift != 'covered')
    buttons = stage + [button]
    if drift == 'choice':
        buttons.append(make_button('other', MODAL+'button_container/other'))
    if drift == 'overlap':
        buttons.append(make_button('other', 'other/place', 640, 515))
    image = make_image(path, 'wrong' if drift == 'sprite' else 'btn_big_blue', button['adb_bounds'])
    image['raycast_target'] = True
    texts = [make_text('2' if drift == 'fleet' else '1', LEVEL+'top_stage/msg_panel/fleet_info/number'),
             make_text('信息', MODAL+'top/bg/infomation/title'),
             make_text('确 定' if drift != 'buy' else '购买', path+'/pic'),
             make_text('其他' if drift == 'text' else INFO, MODAL+'msg_panel/content')]
    if drift == 'duplicate':
        texts.append(dict(texts[-1]))
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts, images=[image])
    reader = make_oracle(backend)
    adapter = AlasSemanticAdapter(reader, lambda: None, frame_observation_oracle=lambda: reader,
                                 input_frame_refresher=lambda: None)
    context = _CampaignFlowContext('12-4')
    context.sortie_proof = NS(stage_code='12-4', prepared_fleets=(1, 2, 0), map_generation=8)
    context.sortie_receipt = NS(generation=7)
    context.auto_search_role_state = NS(fleet1_role='mob', fleet2_role='boss')
    adapter._campaign_context = context

    def done():
        backend.snapshot['generation'] = 11
        backend.buttons = make_buttons(stage, generation=11)
        backend.ui = make_ui(texts[:1], generation=11)
    backend.on_tap = done
    return backend, reader, adapter


def test_native_only_confirms_the_checked_notice_and_rechecks_the_map():
    b, reader, adapter = fixture()
    assert not adapter.appear('POPUP_CANCEL')
    assert adapter.appear('POPUP_CONFIRM_WHITE')
    result = adapter.click('POPUP_CONFIRM_WHITE')
    assert result.semantic_id == 'campaign/auto-search/fleet-notice'
    assert result.generation == 10 and reader.read_state().generation == 11
    assert len(b.taps) == 1 and not b.swipes
    assert adapter._campaign_context.fleet_notice_probe is None


@pytest.mark.parametrize('drift', ['choice', 'duplicate', 'sprite', 'covered', 'overlap',
                                   'fleet', 'no-owner', 'text', 'buy'])
def test_never_acknowledge_unproven_or_replaced_notices(drift):
    b, reader, adapter = fixture(drift)
    with pytest.raises(SemanticGateClosed):
        reader.acknowledge_campaign_fleet_notice(8)
    assert not b.taps


@pytest.mark.parametrize('drift', ['other-task', 'proof', 'sortie', 'dispatched', 'replaced', 'repeat'])
def test_notice_belongs_to_exactly_one_reviewed_sortie(drift):
    b, reader, adapter = fixture()
    ctx = adapter._campaign_context
    if drift == 'other-task':
        adapter._campaign_context = None
    if drift == 'proof':
        ctx.sortie_proof.prepared_fleets = (3, 4, 0)
    if drift == 'sortie':
        ctx.sortie_proof.map_generation = 11
    if drift in ('other-task', 'proof', 'sortie'):
        assert not adapter._probe_fleet_notice()
    elif drift == 'repeat':
        ctx.fleet_notice_receipt = NS(generation=9)
        with pytest.raises(SemanticGateClosed):
            adapter._probe_fleet_notice()
    else:
        assert adapter.appear('POPUP_CONFIRM_WHITE')
        if drift == 'dispatched':
            reader._mark_input_dispatched()
        else:
            b.ui['texts'][-1]['text'] = '其他'
        with pytest.raises(SemanticGateClosed):
            adapter.click('POPUP_CONFIRM_WHITE')
    assert not b.taps and not b.swipes
