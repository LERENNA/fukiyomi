import json
import pytest
from mangatl.llm import CATALOGUE, Chat, ModelError
from mangatl.translate import find_terms, marks, problems, translate_page, used_terms

FAST = next(m for m in CATALOGUE if m.id == "gemma-fast")
CAREFUL = next(m for m in CATALOGUE if m.id == "gemma-careful")


class Fake(Chat):
    def __init__(self, model, answers):
        super().__init__(model, "x")
        self.answers, self.asked = list(answers), []

    def ask(self, system, text, image=None, schema=None, **k):
        self.asked.append((text, schema))
        a = self.answers.pop(0)
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)


def blocks(*ja):
    return [dict(kind="text", ja=j) for j in ja]


def pair(ja, en):
    return {"ja": ja, "en": en}


def test_whole_page_in_order():
    c = Fake(CAREFUL, [{"001": "Wait!", "002": "No."}])
    assert translate_page(c, blocks("待って", "いやだ")) == ["Wait!", "No."] and len(c.asked) == 1


def test_marks_never_reach_the_model():
    c = Fake(CAREFUL, [{"001": "Haru?"}])
    assert translate_page(c, blocks("……", "ハル？", "！？")) == ["...", "Haru?", "!?"]
    assert marks("？") == "?" and "……" not in c.asked[0][0]


def test_shifted_lines_are_caught_and_asked_again():
    """What Qwen did on page 4-2: merged two lines, so the rest moved up a bubble."""
    ja = ["情けないところを", "ありがとうございました", "お名前を伺っても", "ハル・トレイターです"]
    shifted = {"001": pair("情けない", "Sorry. Thank you."), "002": pair("お名前を", "May I ask your name?"), "003": pair("ハル・ト", "Haru."), "004": pair("ハル・ト", "Haru.")}
    right = {"001": pair("情けない", "Sorry."), "002": pair("ありがと", "Thank you."), "003": pair("お名前を", "Your name?"), "004": pair("ハル・ト", "I'm Haru.")}
    c = Fake(FAST, [shifted, right])
    assert translate_page(c, blocks(*ja)) == ["Sorry.", "Thank you.", "Your name?", "I'm Haru."] and len(c.asked) == 2


def test_only_missing_lines_are_asked_again():
    c = Fake(CAREFUL, [{"001": "A", "002": ""}, {"002": "B"}])
    assert translate_page(c, blocks("ああ、そう", "いいよ")) == ["A", "B"]
    assert list(c.asked[1][1]["properties"]) == ["002"]


def test_leftover_japanese_is_never_accepted():
    c = Fake(CAREFUL, [{"001": "ハル!"}] * 3 + [{"en": "Haru!"}])
    assert translate_page(c, blocks("ハル！")) == ["Haru!"]


def test_broken_answers_end_in_a_clear_message():
    with pytest.raises(ModelError, match="no usable translation"):
        translate_page(Fake(CAREFUL, ["not json"] * 4), blocks("待って"))


def test_glossary_and_history_are_sent_but_only_what_matters():
    c = Fake(CAREFUL, [{"001": "Traitor-san"}])
    translate_page(c, blocks("トレイターさん"), history=[[("前", "Before")]], glossary=[dict(ja="トレイター", en="Traitor", note="surname"), dict(ja="ナイン", en="Nine")])
    t = c.asked[0][0]
    assert "トレイター = Traitor (surname)" in t and "前 => Before" in t and "Nine" not in t


def test_sound_effects_are_marked_and_tidied():
    c = Fake(CAREFUL, [{"001": "*THROB*"}])
    assert translate_page(c, [dict(kind="sfx", ja="ズキン")]) == ["THROB"] and "[sound effect] ズキン" in c.asked[0][0]


def test_problems():
    assert problems({"1": "あ"}, {"1": "Ah"}, False) == {} and problems({"1": "あ"}, {}, False) == {"1": "missing"}


def test_terms_must_really_be_in_the_text():
    c = Fake(FAST, [{"terms": [dict(ja="ハル", en="Haru", note="male"), dict(ja="ナナ", en="Nana", note=""), dict(ja="アリス", en="アリス", note="")]}])
    assert find_terms(c, ["ハルとアリス"], []) == [dict(ja="ハル", en="Haru", note="male")]
    assert used_terms([dict(ja="ハル", en="Haru")], ["アリス"]) == []


def test_retranslating_never_returns_the_same_line():
    from mangatl.translate import translate_one
    c = Fake(FAST, [{"en": "Splash!"}, {"en": "Slump"}])
    assert translate_one(c, [dict(kind="sfx", ja="ズシャア", en="SPLASH")], 0) == "Slump" and "Already tried: SPLASH" in c.asked[1][0]
    with pytest.raises(ModelError, match="new translation"):
        translate_one(Fake(FAST, [{"en": "Splash"}] * 3), [dict(kind="sfx", ja="ズシャア", en="SPLASH")], 0)


def test_a_crowded_graphics_card_is_noticed():
    from mangatl.llm import crowded
    assert not crowded(20.0, 20743) and crowded(20.0, 19861)
    assert not crowded(20.0, 0) and not crowded(4.6, 7000)               # 0: no NVIDIA card to ask


def test_loading_falls_back_to_the_ordinary_way(monkeypatch):
    from mangatl import llm
    ran = []
    monkeypatch.setattr(llm, "_run", lambda a, *k: ran.append(a) or type("R", (), dict(returncode=0))())
    st = llm.LMStudio(base="http://127.0.0.1:9")                          # nothing answers there
    st._load("some-model", ["--gpu", "max", "-c", "8192", "--parallel", "1"])
    assert ran == [[st.exe, "load", "some-model", "--gpu", "max", "-c", "8192", "--parallel", "1", "--yes"]]


@pytest.mark.parametrize("echoed", ["[sound effect] ぽけー……", "ぽけー……", "ぽけ", "[Sound effect]ぽけー"])
def test_a_copied_label_or_short_copy_isnt_a_mistake(echoed):
    from mangatl.translate import problems
    assert not problems({"001": "ぽけー……", "002": "やっぱり俺見るに堪えない顔なんじゃ……"}, {"001": pair(echoed, "SPACE OUT"), "002": pair("やっぱり", "Maybe my face is hard to look at...")}, True)
    assert "001" in problems({"001": "ぽけー……"}, {"001": pair("やっぱり俺", "My face...")}, True)


def test_line_breaks_and_long_dots_are_tidied():
    from mangatl.translate import tidy
    assert tidy("......I don't\nreally get it……", "text") == "...I don't really get it..."


def test_half_a_sentence_is_asked_for_again():
    """What Gemma 12B did on page 5-1."""
    ja = "そのことを思い出そうとするといつもとんでもなく頭が痛くなる"
    c = Fake(FAST, [{"001": pair("そのことを", "Every time I try to remember"), "002": pair("どうして", "Why...?")}, {"001": pair("そのことを", "Every time I try to remember that, my head hurts terribly.")}])
    assert translate_page(c, blocks(ja, "どうして")) == ["Every time I try to remember that, my head hurts terribly.", "Why...?"] and len(c.asked) == 2


def test_the_cut_short_rule_spares_whole_lines():
    bad = lambda ja, en: problems({"001": ja}, {"001": pair(ja, en)}, True)
    assert bad("攻撃と回復さらに補助までこなせる魔法のエキスパート", "An expert in magic that covers")
    assert not bad("ハルがヒールを使える理由はわかったわ", "I see why Haru can use Heal now")
    assert not bad("本当にありがとうございました", "Thank you so much.")
    assert bad("ね……ねえアリス何だか俺睨まれてない？", "H-hey, Alice, don't you think")
    assert not bad("ね……ねえアリス何だか俺睨まれてない？", "H-hey, Alice, am I being glared at?")


@pytest.mark.parametrize("said", ["SOUND] STING", "[sound effect] STING", "[SOUND] STING", "[SFX] STING", "STING"])
def test_no_piece_of_our_label_is_ever_lettered(said):
    from mangatl.translate import tidy
    assert tidy(said, "sfx") == "STING" and tidy("Sound the alarm!", "text") == "Sound the alarm!"
