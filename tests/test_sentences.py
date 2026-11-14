from app.llm import SentenceSplitter


def stream(text: str, piece: int = 3) -> list[str]:
    """Feed text in small pieces, like Claude's stream, and collect the sentences."""
    s = SentenceSplitter()
    out = []
    for i in range(0, len(text), piece):
        out += s.feed(text[i:i + piece])
    return out + s.flush()


def test_two_sentences():
    assert stream("Das klingt spannend. Wie viele Kunden haben Sie?") == [
        "Das klingt spannend.", "Wie viele Kunden haben Sie?"]


def test_first_sentence_is_released_before_the_rest_arrives():
    s = SentenceSplitter()
    assert s.feed("Danke! Wie gro") == ["Danke!"]
    assert s.feed("ß ist das Team?") == []
    assert s.flush() == ["Wie groß ist das Team?"]


def test_long_first_sentence_is_released_at_a_comma():
    assert stream("Ein Team aus Informatik und Gastronomie, das passt gut. Wie viele Kunden, ungefähr?") == [
        "Ein Team aus Informatik und Gastronomie,", "das passt gut.", "Wie viele Kunden, ungefähr?"]


def test_short_first_clause_is_not_split():
    assert stream("Danke, Green Loop. Weiter?") == ["Danke, Green Loop.", "Weiter?"]


def test_abbreviations_do_not_end_a_sentence():
    assert stream("Zum Beispiel z. B. Kantinen im 3. Quartal. Und dann?") == [
        "Zum Beispiel z. B. Kantinen im 3. Quartal.", "Und dann?"]


def test_year_at_sentence_end_does_end_it():
    assert stream("Sie sind seit 2023. Wie viel Umsatz?") == ["Sie sind seit 2023.", "Wie viel Umsatz?"]
