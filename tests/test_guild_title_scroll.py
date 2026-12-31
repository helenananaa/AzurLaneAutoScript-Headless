"""Clipped names scroll while the item buttons and name panels stay fixed."""
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.oracle.guild_shop import LIST
from tests.semantic_support.observer_fixtures import make_image
from tests.test_shop_en_guild import chooser
from tests.test_shop_cn_guild import advance


def moving(boxes=False):
    if boxes:
        choices = [(f'T4 {nation} Tech Pack', '30004') for nation in ('Royal', 'Iron Blood', 'Sakura', 'Eagle')]
        title, sprite = 'T4 Tech Pack', '30004'
    else:
        choices = [(f'T2 {ship} Retrofit Blueprint', f'180{i}2')
                   for i, ship in enumerate(('Destroyer', 'Cruiser', 'Battleship', 'Carrier'))]
        title, sprite = 'T2 Retrofit Blueprint', '54032'
    b, o = chooser(choices)
    next(t for t in b.ui['texts'] if t['path'].endswith('/content/3/name_mask/name'))['text'] = title
    next(i for i in b.ui['images'] if i['sprite'] == '54014')['sprite'] = sprite
    labels, masks = [], []
    for i, (name, _) in enumerate(choices):
        left = 100 + 175 * i
        label = next(t for t in b.ui['texts'] if t['text'] == name)
        # An adjacent heading also spans the last icon. Its own icon can
        # only be owned by that heading, leaving a single full assignment.
        label['adb_bounds'].update(left=left+1, right=left+(305 if i == 2 else 265))
        area = dict(left=left+2, right=left+118, top=340, bottom=370)
        mask = make_image(label['path'][:-5], 'name_bg', bounds=area)
        b.ui['images'].append(mask)
        masks.append(mask)
        labels.append(label)
    b.ui['image_count'] = len(b.ui['images'])
    return b, o, labels, masks


@pytest.mark.parametrize('boxes', [False, True])
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('offset', [-147, -76, -4, 0])
def test_ownership_must_survive_name_motion_and_clone_reordering(boxes, reverse, offset):
    b, o, labels, masks = moving(boxes)
    choice = 'ironblood' if boxes else 'cl'
    item = o.general_shop_items()[3]
    initial = o.guild_shop_choice(item, choice, 1200)
    for label in labels:
        label['adb_bounds']['left'] += offset
        label['adb_bounds']['right'] += offset
    if reverse:
        b.ui['texts'].reverse()
        b.buttons['buttons'].reverse()
        b.ui['images'].reverse()
    advance(b)
    opened = NS(generation=initial.generation-1, semantic_id=f'shop/item/3/{item.canonical_name}')
    r = o.choose_guild_shop_item(item, choice, 1200, opened, initial)
    assert r.semantic_id == 'shop/guild/choose' and r.point == initial.target.point
    assert b.taps == [(335, 300)]


@pytest.mark.parametrize('case', ['ambiguous', 'missing', 'wrong-row', 'wrong-name', 'mismatched-icon', 'narrow',
                                  'duplicate', 'wrong-path', 'no-panel', 'hidden', 'truncated', 'moved', 'sprite'])
def test_no_selection_on_incomplete_or_ambiguous_scrolling_titles(case):
    b, o, labels, masks = moving()
    item = o.general_shop_items()[3]
    initial = o.guild_shop_choice(item, 'cl', 1200)
    if case == 'ambiguous':
        # Both titles now span both cloned targets. The catalogue may not
        # break this tie, even if both names are known and distinct.
        labels[3]['adb_bounds'] = dict(labels[2]['adb_bounds'])
    elif case == 'missing':
        labels[1]['active_in_hierarchy'] = False
    elif case == 'wrong-row':
        labels[1]['adb_bounds']['bottom'] -= 1
    elif case == 'wrong-name':
        labels[1]['text'], labels[2]['text'] = labels[2]['text'], labels[1]['text']
    elif case == 'mismatched-icon':
        next(v for v in b.ui['images'] if v['sprite'] == '18012')['sprite'] = '18022'
    elif case == 'narrow':
        labels[1]['adb_bounds']['right'] = 280
    elif case == 'duplicate':
        b.ui['texts'].append(dict(labels[1]))
        b.ui['text_count'] += 1
    elif case == 'wrong-path':
        labels[1]['path'] = LIST + 'tpl/other/Text'
    elif case == 'no-panel':
        masks[1]['active_in_hierarchy'] = False
    elif case == 'hidden':
        masks[1]['active_and_enabled'] = False
    elif case == 'truncated':
        masks[1]['flags'] |= 0x10
    elif case == 'moved':
        masks[1]['adb_bounds']['right'] += 30
    elif case == 'sprite':
        masks[1]['sprite'] = 'other'
    advance(b)
    with pytest.raises(SemanticGateClosed):
        o.choose_guild_shop_item(item, 'cl', 1200, NS(generation=9, semantic_id='shop/item/3/RetrofitT2'), initial)
    assert not b.taps
