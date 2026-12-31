"""English ALAS project item names and their Unity inventory sprites."""

import re

PART_SPRITES = {
    f"T{tier} {family} Part": str(base + tier)
    for tier in (1, 2, 3)
    for family, base in (("General", 17000), ("Main Gun", 17010), ("Torpedo", 17020),
                         ("Anti-Air Gun", 17030), ("Aircraft", 17040))
}


def shop_item_name(title: str, sprite: str) -> str:
    """Translate the ordinary EN shop card into ALAS' filter vocabulary.

    A translated title alone is not a product identity. This does not grant
    permission to open a card or confirm a price.
    """
    fixed = {
        ("Wisdom Cube", "20001"): "Cube",
        ("Universal Bulin", "gin"): "BulinT1",
        ("Prototype Bulin MKII", "kin"): "BulinT2",
        ("Echo", "huisheng"): "Echo",
        ("Royal Gourmet", "huangjialiaoli"): "FoodT5",
        ("Full Course", "manhanquanxi"): "FoodT6",
        ("Cognitive Chips", "15008"): "Chip",
        ("Cognitive Array", "15012"): "Array",
        ("Type 93 Pure Oxygen Torpedo", "2600"): "Type93PureOxygenTorpedo",
        ("Type 1 AP Shell", "600"): "Type1ArmorPiercingShell",
        ("Super Heavy Shell", "620"): "SuperHeavyShell",
        ("Specialized Core", "specialarmor_prt"): "SpecializedCore",
        ("Special General Blueprint - Series 8", "42076"): "DR",
        ("General Blueprint - Series 8", "42070"): "PR",
        ("Rare Cat Box", "20011"): "CatT1",
        ("Elite Cat Box", "20012"): "CatT2",
        ("Super Rare Cat Box", "20013"): "CatT3",
        ("T3 Tech Pack", "30003"): "BoxT3",
        ("T4 Tech Pack", "30004"): "BoxT4",
    }
    if (title, sprite) in fixed:
        return fixed[title, sprite]
    if sprite == "52001" and re.fullmatch(r"Blueprint - Series [1-3]", title):
        return "PR"
    # Guild cards denote a *choice* of items. Their 54xxx icon is not
    # interchangeable with a specific book colour or weapon part.
    choice = re.fullmatch(r"T([1-4]) (Gear Part|Skill Book|Retrofit Blueprint)", title)
    if choice:
        group, parent = {"Gear Part": ("Plate", "5401"), "Skill Book": ("Book", "5400"),
                         "Retrofit Blueprint": ("Retrofit", "5403")}[choice[2]]
        if sprite == parent + choice[1]:
            return group + "T" + choice[1]
    box = re.fullmatch(r"T([1-4]) (?:Eagle|Royal|Iron Blood|Sakura) Tech Pack", title)
    if box and sprite == "3000" + box[1]:
        return "BoxT" + box[1]
    book = re.fullmatch(r"T([1-4]) (Offensive|Defensive|Support) Skill Book", title)
    if book:
        genre, prefix = {"Offensive": ("Red", "1600"), "Defensive": ("Blue", "1601"),
                         "Support": ("Yellow", "1602")}[book[2]]
        if sprite == prefix + book[1]:
            return f"Book{genre}T{book[1]}"
    return "DefaultItem"
