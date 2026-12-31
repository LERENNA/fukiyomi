import cv2, numpy as np, pytest
from mangatl.layout import fit, fit_or_spill, font, words_of


def ellipse(w, h, pad=20):
    m = np.zeros((h + 2 * pad, w + 2 * pad), np.uint8)
    cv2.ellipse(m, (w // 2 + pad, h // 2 + pad), (w // 2, h // 2), 0, 0, 360, 1, -1)
    return m > 0


def inside(f, room, face="Comic Neue"):
    fo = font(face, f.size)
    for i, line in enumerate(f.lines):
        w = fo.getlength(line)
        y0, y1 = int(f.top + i * f.line_height + f.size * .15), int(f.top + (i + 1) * f.line_height - f.size * .12)
        if not room[y0:y1, int(f.cx - w / 2 + 1):int(f.cx + w / 2 - 1)].all():
            return False
    return True


@pytest.mark.parametrize("text", ["Heal!", "Are you kidding me!?", "Whenever I try to remember that, I get a splitting headache.",
                                  "A “Sage” is a magic expert capable of attack, healing, and even support."])
@pytest.mark.parametrize("size", [(200, 260), (120, 300), (320, 150)])
def test_text_stays_inside_the_bubble(text, size):
    room = ellipse(*size)
    f = fit(text, room, (room.shape[1] / 2, room.shape[0] / 2), 8, 40)
    assert f and inside(f, room) and " ".join(f.lines).split() == text.split()


def test_bigger_bubble_means_bigger_text():
    a, b = (fit("Hey, Alice. Is someone glaring at me?", ellipse(*s), (s[0] / 2, s[1] / 2), 8, 60).size for s in ((120, 160), (300, 400)))
    assert b > a


def test_never_above_the_largest_size():
    assert fit("Hi", ellipse(500, 500), (250, 250), 10, 24).size == 24


def test_punctuation_never_starts_a_line():
    assert words_of("Letitia ... ?") == ["Letitia...?"]
    assert words_of("... I don't know") == ["...I", "don't", "know"]
    f = fit("Did I win ...?", ellipse(70, 200), (55, 120), 8, 30)
    assert all(l[0].isalnum() for l in f.lines)


def test_too_much_text_is_flagged_not_lost():
    text = "This is far too much text for such a tiny little bubble to ever hold neatly"
    f = fit_or_spill(text, ellipse(40, 40), (40, 40), 11, 20)
    assert f.overflow and " ".join(f.lines) == text


def test_empty_text():
    assert fit("", ellipse(100, 100), (50, 50), 8, 20) is None


def test_long_names_may_break_at_the_hyphen():
    assert words_of("Treiter-san!") == ["Treiter-", "\u200bsan!"] and words_of("I-I-I'm so-so") == ["I-I-I'm", "so-so"]
    f = fit("Treiter-san...", ellipse(80, 200), (60, 120), 8, 30)
    assert "".join(f.lines) == "Treiter-san..."


def test_stutters_break_only_when_they_must():
    f = fit_or_spill("S-S-S-S-Sorry!!", ellipse(62, 110), (51, 75), 13, 20)
    assert not f.overflow and len(f.lines) > 1 and "".join(f.lines) == "S-S-S-S-Sorry!!"
    assert fit_or_spill("S-S-S-S-Sorry!!", ellipse(300, 110), (170, 75), 13, 20).lines == ["S-S-S-S-Sorry!!"]
