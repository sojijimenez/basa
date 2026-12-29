"""Which words get marked for checking."""
from basa import marks


def marked(text):
    return " | ".join(text[a:b] for a, b in marks.number_spans(text))


def test_numbers_carry_their_units():
    assert marked("takes 12.5 mg twice, TSH 0.4 mIU/L on 11/02/2026.") == "12.5 mg | 0.4 mIU/L | 11/02/2026."


def test_misread_units_and_symbols_are_marked():
    for text, bad in (("TSH 0.41 mlU/L", "mlU/L"), ("TSH 0.41 miUL", "miUL"), ("levo 75 meg daily", "75 meg"),
                      ("5 pg; 1/2 tab; '* tab", "'* tab"), ("SpO; = 95%", "SpO;"), ("SpO; = 95%", "="),
                      ("temp 37.8 °C", "°C"), ("give lO mg now", "lO mg"), ("Potassium 3.55.0 mmo!/L", "mmo!/L")):
        assert bad in marked(text), (text, bad, marked(text))


def test_plain_words_are_not_marked():
    assert marked("Dear Doctor, thank you for seeing her.\nShe is well.") == ""


def test_unit_on_the_next_line_is_not_joined():
    assert marked("Room 12\nPatient") == "12"


def test_words_read_two_ways_are_doubtful():
    text = "Seen by Dr. Gell today"
    assert [text[a:b] for a, b in marks.doubt_spans(text, "Seen by Dr. Güell today")] == ["Gell"]
    assert marks.doubt_spans(text, text) == []


def test_ordinary_words_after_a_number_are_not_marked():
    assert marked("on 11/02/2026. She is well") == "11/02/2026."
    assert marked("15 de enero") == "15"
    assert marked("PAGE 1 OF 1") == "1 | 1"
