from mangatl.order import reading_order


def test_koharus_reference_page():
    """A wide panel over a tall left one beside two stacked on the right, a title above, a credit below."""
    texts = [(500, 960, 780, 990), (300, 330, 380, 880), (700, 630, 780, 880), (790, 650, 840, 850), (700, 330, 780, 580),
             (100, 80, 200, 280), (350, 100, 450, 200), (600, 80, 700, 280), (500, 10, 700, 50)]
    panels = [(0, 310, 390, 900), (410, 610, 800, 900), (410, 310, 800, 600), (0, 60, 800, 300)]
    assert reading_order(texts, panels) == [8, 7, 6, 5, 4, 3, 2, 1, 0]


def test_right_bubble_first_without_panels():
    assert reading_order([(0, 0, 100, 100), (200, 10, 300, 110)], []) == [1, 0]


def test_upper_row_before_lower_row():
    assert reading_order([(200, 300, 300, 400), (0, 0, 100, 100)], []) == [1, 0]


def test_left_to_right_comics():
    assert reading_order([(0, 0, 100, 100), (200, 10, 300, 110)], [], right_to_left=False) == [0, 1]


def test_every_text_once_even_when_overlapping():
    t = [(i * 10, i * 7 % 50, i * 10 + 80, i * 7 % 50 + 80) for i in range(12)]
    assert sorted(reading_order(t, [(0, 0, 90, 90), (50, 40, 200, 200)])) == list(range(12))


def test_empty_page():
    assert reading_order([], [(0, 0, 10, 10)]) == []
