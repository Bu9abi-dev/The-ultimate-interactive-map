from ultimap.tiles import TILE, tile_level, to_view, view_tiles


def test_level_matches_the_screen():
    assert tile_level(1, 6) == 6  # 1 map px per screen px: the finest tiles
    assert tile_level(0.5, 6) == 6  # zoomed in past the art: still the finest
    assert tile_level(1.4, 6) == 6  # never coarser than the screen
    assert tile_level(2, 6) == 5 and tile_level(4, 6) == 4
    assert tile_level(2 ** 10, 3) == 0


def test_tiles_cover_the_view():
    # 280 px at 1 map px per px around (1000, 1000): x and y 860..1140 -> tiles 3 and 4
    assert view_tiles(1000, 1000, 280, 280, 1, 6, 6, 10000, 10000) == [(3, 3), (4, 3), (3, 4), (4, 4)]
    # inside one tile: just that one
    assert view_tiles(128, 128, 100, 100, 1, 6, 6, 10000, 10000) == [(0, 0)]
    # one level coarser: a tile is 512 map px
    assert view_tiles(1000, 1000, 280, 280, 2, 5, 6, 10000, 10000) == [(1, 1), (2, 1), (1, 2), (2, 2)]


def test_tiles_stop_at_the_map_edge():
    assert view_tiles(0, 0, 280, 280, 1, 6, 6, 1000, 1000) == [(0, 0)]
    edge = view_tiles(1000, 1000, 600, 600, 1, 6, 6, 1000, 1000)
    assert max(x for x, _ in edge) == 3 and max(y for _, y in edge) == 3  # 4 tiles span 1000 px
    assert view_tiles(-5000, -5000, 280, 280, 1, 6, 6, 1000, 1000) == []


def test_every_view_pixel_has_a_tile():
    for cx, cy, scale in ((300, 700, 0.5), (2600, 1234.5, 1.4), (5000, 64, 2)):
        z = tile_level(scale, 6)
        k = TILE * 2 ** (6 - z)
        got = set(view_tiles(cx, cy, 320, 200, scale, z, 6, 10000, 10000))
        for px in range(0, 320, 7):
            for py in range(0, 200, 7):
                mx, my = cx + (px - 160) * scale, cy + (py - 100) * scale
                assert (int(mx // k), int(my // k)) in got or my < 0  # off the map's top edge: no tile


def test_map_to_view():
    assert to_view(500, 500, 500, 500, 1, 280, 200) == (140, 100)  # the centre is the middle
    assert to_view(600, 450, 500, 500, 2, 280, 200) == (190, 75)  # east is right, north is up
    assert to_view(500 - 140 * 0.5, 500, 500, 500, 0.5, 280, 200) == (0, 100)  # the left edge
