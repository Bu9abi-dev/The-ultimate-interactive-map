from datetime import datetime, timezone

from ultimap.respawn import HOUR, back_at, server

NOW = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc).timestamp()


def hours(item_id, group, count=9, utc=1, now=NOW):
    return (back_at({"id": item_id, "group": group, "count": count}, now, utc) - now) / HOUR


def test_each_kind_has_its_own_time():
    assert hours(35, "Specialties") == 46
    assert hours(15, "Ores") == 48 and hours(16, "Ores") == 72
    assert hours(90, "Materials") == 12 and hours(63, "Materials") == 48
    assert hours(55, "Enemies") == 12
    assert hours(174, "Wood") == 0 and hours(132, "Enemies", count=1) == 0  # trees and bosses: right away


def test_daily_ones_follow_the_server():
    assert hours(27, "Enemies") == 12  # Europe: 16:00 there, back at 4:00
    assert hours(172, "Ores") == hours(161, "Materials") == 8  # midnight
    assert hours(27, "Enemies", utc=8) == 5 and hours(27, "Enemies", utc=-5) == 18
    assert hours(27, "Enemies", now=NOW + 12 * HOUR) == 24  # at the reset itself: the next one


def test_server_is_the_one_closest_to_your_clock():
    assert [server(h) for h in (-8, -5, 0, 1, 2, 4, 5.5, 8, 9)] == [-5, -5, 1, 1, 1, 1, 8, 8, 8]
