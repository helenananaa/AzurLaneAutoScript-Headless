"""EN Operation Siren labels shared by the globe and local map readers."""

import re

from .errors import SemanticGateClosed


# The selector uses gametip.area_* labels, while the title uses names from
# world_chapter_random. In particular, a Stronghold is a Siren-Controlled Zone.
EN_MARKINGS = {
    "Secured": "安全海域",
    "Explorable": "普通海域",
    "File Zones": "档案海域",
    "Stronghold": "塞壬要塞",
    "Hidden": "隐秘海域",
    "Abyssal": "深渊海域",
    "Unknown Sector": "未知海域",
}
EN_SPECIAL_ZONES = frozenset(("塞壬要塞", "隐秘海域", "深渊海域"))
EN_FILE_BOUNDARY = 'Unable to leave through this zone. Confirm?'
EN_ABYSSAL_WARNING = (
    "A high-difficulty battle has been unlocked. Be careful - you’ll only get to challenge "
    "this enemy once, so make sure you’re prepared."
)
_DECORATIONS = {
    "Safe Zone": "安全海域",
    "Siren-Controlled Zone": "塞壬要塞",
    "Obscured Zone": "隐秘海域",
    "Abyssal Zone": "深渊海域",
}

_ZONE_SEPARATOR = re.compile(r"\s*[-—–－]\s*")


def en_zone_row(title: str, *, marking=None):
    """Resolve exactly one installed ALAS zone, without inventing a zone for a bare type."""
    from module.os.map_data import DIC_OS_MAP

    parts = _ZONE_SEPARATOR.split(title.strip(), maxsplit=1)
    kind = None
    if len(parts) == 2:
        kind = _DECORATIONS.get(parts[1])
        if kind is None or (marking is not None and marking != kind):
            raise SemanticGateClosed("EN zone title and marking are inconsistent")
    if marking in EN_SPECIAL_ZONES and kind != marking:
        raise SemanticGateClosed("EN special zone title is incomplete")
    # ALAS maps the accented client spelling of Méditerranée to Mediterranee.
    name = parts[0].replace("é", "e")
    rows = [row for row in DIC_OS_MAP.values() if row["en"] == name]
    if not name or len(rows) != 1:
        raise SemanticGateClosed("unrecognized or ambiguous EN zone")
    if marking == "未知海域" and (name != "Forward Base" or rows[0] is not DIC_OS_MAP.get(154)
                             or rows[0]["cn"] != "核心区前哨站"):
        raise SemanticGateClosed("EN unknown sector is not the Arbiter forward base")
    return rows[0]


def en_special_title(title: str, *, marking=None) -> bool:
    """A map exit or loot overlay needs the named zone and a known special suffix."""
    parts = _ZONE_SEPARATOR.split(title.strip(), maxsplit=1)
    kind = _DECORATIONS.get(parts[1]) if len(parts) == 2 else None
    if kind not in EN_SPECIAL_ZONES or (marking is not None and kind != marking):
        return False
    try:
        en_zone_row(title, marking=kind)
    except SemanticGateClosed:
        return False
    return True
