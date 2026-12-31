"""A full stat can switch from 0/N to MAX between two recommendations."""
from dataclasses import replace

import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_oracle, set_enhancement_page


@pytest.mark.parametrize('case', ['settles', 'changed-name', 'changed-value', 'not-max', 'added',
                                   'has-exp', 'zero-cap', 'nonpositive', 'reverse', 'remounted', 'input',
                                   'frozen', 'same-generation', 'confirm', 'tip', 'permanent-tip'])
def test_only_equivalent_final_experience_labels_can_settle_before_recommendation(monkeypatch, case):
    b = FakeBackend([])
    set_enhancement_page(b, 50)
    r = make_oracle(b)
    button = next(v for v in b.buttons['buttons'] if v['name']=='select_btn')
    button['instance_id'] = -2055
    start = r.enhancement_preview()
    initial = replace(start.attributes[0], maximum=397, current=397, addition=0, exp_current=0, exp_total=15)
    final = replace(initial, exp_current=None, exp_total=None)
    if case == "changed-value":
        final = replace(final, current=396)
    if case == "not-max":
        initial, final = replace(initial, current=396), replace(final, current=396)
    if case == "has-exp":
        initial = replace(initial, exp_current=1)
    if case == "nonpositive":
        initial = replace(initial, exp_total=0)
    if case == "added":
        final = replace(final, addition=1)
    if case == "zero-cap":
        initial, final = replace(initial,current=0,maximum=0), replace(final,current=0,maximum=0)
    if case == "reverse":
        initial, final = final, initial
    start = replace(start, attributes=(initial,)+start.attributes[1:])
    actual = replace(start, attributes=(final,)+start.attributes[1:], generation=51)
    if case == 'changed-name':
        actual = replace(actual, target_name='unrelated')
    if 'tip' in case:
        actual = replace(start,generation=51)
    ticks = []

    def advance(_):
        assert not b.taps
        ticks.append(True)
        if case == 'remounted':
            button['instance_id'] -= 1
        if case == 'input':
            r._mark_input_dispatched()
        if case != 'frozen' and (case != 'same-generation' or len(ticks) > 1):
            for part in (b.snapshot,b.buttons,b.ui):
                part['generation'] += 1

    advance(0)
    r._sleep = advance
    monkeypatch.setattr(r, '_read_enhancement_order', lambda state, *args:
                        replace(actual,generation=state.generation))
    if 'tip' in case:
        monkeypatch.setattr('alas_headless.oracle.enhancement._enhancement_tips',
                            lambda ui: (object(),) if len(ticks)<3 or case=='permanent-tip' else ())

    def submit():
        return r._click_enhancement_control(
            'enhancement/confirm' if case=='confirm' else 'enhancement/recommend',
            'select_btn', 'recommand', expected=start)
    if case in ('settles','tip'):
        result=submit()
        assert result.generation>=52 and len(b.taps)==1
    else:
        with pytest.raises(SemanticGateClosed):
            submit()
        assert not b.taps
