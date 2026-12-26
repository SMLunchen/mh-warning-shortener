from shortener.text import normalise, split, utf8_len


def sentences(text):
    return [segment.of(text) for segment in split(text)]


def test_sentences_end_at_marks_and_line_breaks():
    text = "Großbrand in Kassel\nMeiden Sie das Gebiet. Schließen Sie Fenster!  Wirklich?\n\n- Erster Punkt\n• Zweiter Punkt"
    assert sentences(text) == ["Großbrand in Kassel", "Meiden Sie das Gebiet.", "Schließen Sie Fenster!", "Wirklich?",
                               "Erster Punkt", "Zweiter Punkt"]  # fmt: skip
    assert [segment.line for segment in split(text)] == [0, 1, 1, 1, 3, 4]
    assert sentences("-Patienten mit Mukoviszidose\n-5 Grad sind gemessen\n+++ Eilmeldung +++") == [
        "Patienten mit Mukoviszidose", "-5 Grad sind gemessen", "Eilmeldung +++"]  # fmt: skip


def test_abbreviations_dates_and_lower_case_do_not_end_a_sentence():
    assert sentences("Rufen Sie z. B. die Stadt an. Danke.") == ["Rufen Sie z. B. die Stadt an.", "Danke."]
    assert sentences("Am 22. Dezember ab 14.30 Uhr gesperrt. Bitte umfahren.") == ["Am 22. Dezember ab 14.30 Uhr gesperrt.", "Bitte umfahren."]
    assert sentences("Neuenstadt a.K. (ohne Stein a.K. und Cleversulzbach) - Neuenstadt a.K. mit Bürg") == [
        "Neuenstadt a.K. (ohne Stein a.K. und Cleversulzbach) - Neuenstadt a.K. mit Bürg"]  # fmt: skip
    assert sentences("Notruf 110 (Polizei) und 112 (Feuerwehr). Ende!") == ["Notruf 110 (Polizei) und 112 (Feuerwehr).", "Ende!"]


def test_positions_point_into_the_text_as_received():
    text = "  Erster Satz.\r\n - Zweiter Satz mit Ä."
    for segment in split(text):
        assert text[segment.start : segment.end] == segment.of(text) and segment.of(text) == segment.of(text).strip()
    assert sentences(text) == ["Erster Satz.", "Zweiter Satz mit Ä."]


def test_comparison_ignores_typography_only():
    assert normalise("  Meiden   Sie das\u00a0betroffene Gebiet. ") == normalise("meiden sie das betroffene gebiet.")
    assert normalise("- Meiden Sie das Gebiet.") == normalise("Meiden Sie das Gebiet.")
    assert normalise("Lüftungs– und Klimaanlagen") == normalise("Lüftungs- und Klimaanlagen")
    assert normalise("Meiden Sie das Gebiet.") != normalise("Meiden Sie das Gebiet nicht.")
    assert utf8_len("Türen") == 6
