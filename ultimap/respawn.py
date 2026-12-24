"""When what you farmed is back.

Times from the Genshin wiki (Reset, Local Specialty and the ores' own pages). Where sources disagree or don't say, the
shorter time: going to an empty spot once is better than missing one.
"""
from __future__ import annotations

from datetime import datetime

HOUR = 3600
# Hours after you took it, by panel group (importer.ROUTE_GROUPS) or by HoYoLAB label id. 0: nothing to wait for
AFTER = {
    "Specialties": 46, "Animals": 12, "Fishing": 72,
    "Wood": 0,  # a tree is back after ten others
    **dict.fromkeys((90, 121, 116, 122, 254, 123, 94, 82, 91, 115, 153, 195, 463), 12),  # materials from animals: crystalflies, meat, crabs...
    **dict.fromkeys((63, 61, 62, 140), 48),  # Electro Crystal, Mist Flower, Flaming Flower, Strange Tooth
    **dict.fromkeys((15, 139, 507, 702), 48),  # White Iron, Starsilver, Condessence and Rainbowdrop Crystal
    **dict.fromkeys((16, 202), 72),  # Crystal Chunk, Amethyst Lump
    142: 0,  # Scarlet Quartz: 15 seconds
    # common enemies, Hilichurls to Oprichniki
    **dict.fromkeys((55, 56, 57, 58, 59, 209, 229, 54, 47, 221, 389, 493, 494, 603, 606, 738, 739, 844, 845), 12),
}
# Everything else comes back for everyone at once, at this hour of the server's day
DAILY = {"Materials": 0, "Ores": 0, 80: 6, "Enemies": 4}  # cooking ingredients, iron; 80: mining outcrops; elites
SERVERS = (-5, 1, 8)  # America, Europe, Asia: hours from UTC, no summer time


def server(local: float | None = None) -> int:
    """shortcut: the server closest to this PC's time zone, make it a setting if someone plays far from home."""
    if local is None:
        local = datetime.now().astimezone().utcoffset().total_seconds() / HOUR
    return min(SERVERS, key=lambda h: abs(h - local))


def back_at(item: dict, now: float, utc: int | None = None) -> float:
    """When a spot of this route item (see importer.route_items), taken now, is back. now itself: right away."""
    if item["group"] == "Enemies" and item["count"] < 2:  # a boss
        return now
    for key in (item["id"], item["group"]):
        if key in AFTER:
            return now + AFTER[key] * HOUR
        if key in DAILY:
            shift = (DAILY[key] - (server() if utc is None else utc)) * HOUR
            return ((now - shift) // (24 * HOUR) + 1) * 24 * HOUR + shift
    return now
