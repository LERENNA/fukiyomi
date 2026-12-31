import numpy as np
from mangatl.clean import clean_page
from mangatl.render import polish, render


def page(h=1400, w=1000):
    img = np.full((h, w, 3), 255, np.uint8)
    bubble = np.zeros((h, w), bool)
    bubble[200:600, 200:500] = True
    text = np.zeros((h, w), bool)
    text[300:500, 300:330] = True
    img[text] = 0
    return img, bubble, text


def item(mask, label="text", bubble=None):
    ys, xs = np.where(mask)
    return dict(label=label, box=[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], mask=mask, bubble=bubble, score=.9)


def test_plain_text_is_removed_completely():
    img, bubble, text = page()
    out, _, how = clean_page(img, [item(text, bubble=0)], [bubble], None)
    assert (out == 255).all() and how == ["fill"] and (img[text] == 0).all()     # and the original isn't touched


def test_bubble_outline_survives():
    img, bubble, text = page()
    img[200:600, 200:203] = 0
    out, _, _ = clean_page(img, [item(text, bubble=0)], [bubble], None)
    assert (out[200:600, 200:203] == 0).all()


def block(**k):
    return dict(kind="text", box=[300, 300, 330, 500], bubble=0, ja="x", en="Hello there, how are you?", **k)


def test_english_lands_inside_its_bubble():
    img, bubble, text = page()
    clean = np.full_like(img, 255)
    im, info = render(img, clean, np.array([text]), np.array([bubble]), [block()])
    ink = np.asarray(im)[..., 0] < 128
    assert ink.any() and not (ink & ~bubble).any() and not info[0]["overflow"]


def test_untranslated_and_hidden_text_shows_the_original():
    img, bubble, text = page()
    clean = np.full_like(img, 255)
    for b in ({**block(), "en": ""}, {**block(), "hidden": True}):
        im, _ = render(img, clean, np.array([text]), np.array([bubble]), [b])
        assert (np.asarray(im) == img).all()


def test_moved_frame_is_respected():
    img, bubble, text = page()
    im, info = render(img, np.full_like(img, 255), np.array([text]), np.array([bubble]), [block(frame=[600, 900, 300, 200])])
    x, y, w, h = info[0]["area"]
    assert x >= 600 and y >= 900 and x + w <= 900 and y + h <= 1100


def test_sound_effect_keep_or_replace_and_never_over_a_bubble():
    img, bubble, _ = page()
    sfx = np.zeros(bubble.shape, bool)
    sfx[250:550, 420:760] = True
    sfx &= ~bubble
    img[sfx] = 90
    b = dict(kind="sfx", box=[420, 250, 760, 550], bubble=None, ja="ドン", en="Boom")
    clean = np.full_like(img, 255)
    im, info = render(img, clean, np.array([sfx]), np.array([bubble]), [b])
    x, y, w, h = map(int, info[0]["area"])
    assert bubble[y:y + h, x:x + w].mean() < .03
    kept, _ = render(img, clean, np.array([sfx]), np.array([bubble]), [{**b, "sfx": "keep"}])
    assert (np.asarray(kept)[300:500, 550:700] == 90).mean() > .95


def test_polish():
    assert polish("“Wait”… what!?", True) == '"WAIT"... WHAT?!' and polish("Hi", False) == "Hi"
