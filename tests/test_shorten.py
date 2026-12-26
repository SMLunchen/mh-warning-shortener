from shortener.shorten import ACTION, CALM, FREE, LEAD, shorten
from shortener.text import normalise, utf8_len

FIRE = (
    "Großbrand in Kassel-Bettenhausen - Stadt Kassel\n"
    "In Kassel-Bettenhausen brennt eine Lagerhalle. Es kommt zu starker Rauchentwicklung in Richtung Innenstadt.\n"
    "Schließen Sie Fenster und Türen und schalten Sie Lüftungen und Klimaanlagen ab.\n"
    "Meiden Sie das betroffene Gebiet.\n"
    "Informieren Sie sich in den Medien, zum Beispiel im Lokalradio.\n"
    "Wir informieren Sie, wenn die Gefahr vorüber ist.\n"
)


def test_a_text_that_fits_stays_word_for_word():
    text = "Stromausfall in Musterstadt\nMeiden Sie das betroffene Gebiet."
    outcome = shorten(text, 180)
    assert outcome.parts == ["Stromausfall in Musterstadt: Meiden Sie das betroffene Gebiet."] and outcome.rules == ["R-FITS-UNCHANGED"]


def test_standard_sentences_become_short_forms_and_instructions_come_first():
    outcome = shorten(FIRE, 180)
    assert outcome.parts == [
        "Großbrand in Kassel-Bettenhausen - Stadt Kassel: Fenster/Türen zu, Lüftung/Klima aus; Gebiet meiden; Lokalradio hören. "
        "In Kassel-Bettenhausen brennt eine Lagerhalle.",
        "Es kommt zu starker Rauchentwicklung in Richtung Innenstadt.",
    ]
    assert all(utf8_len(part) <= 180 for part in outcome.parts)
    assert [piece.label for piece in outcome.pieces[0]] == [LEAD, ACTION, ACTION, "MEDIA", FREE]
    assert {"BBK-ISC-087", "BBK-ISC-001", "BBK-ISC-009", "R-INFO-DROPPED", "R-INSTRUCTIONS-FIRST", "R-SPLIT-INTO-PARTS"} <= set(outcome.rules)
    # Every piece says where in the original it comes from.
    for pieces in outcome.pieces:
        for piece in pieces:
            assert 0 <= piece.start < piece.end <= len(FIRE)
            if piece.label in (LEAD, FREE):
                assert FIRE[piece.start : piece.end] == piece.text
    # Twenty-odd instructions are still instructions first.
    # The pointer to the media is a matter of policy.
    assert "Lokalradio" not in " ".join(shorten(FIRE, 180, media="drop").parts)


def wrapped(text: str, limit: int = 128) -> str:
    """The text as the gateway hands it over when it came in dynamic labels: pieces of at
    most ``limit`` bytes, cut at word borders, a line break between them."""
    labels = []
    for paragraph in text.splitlines():
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if len(candidate.encode("utf-8")) <= limit:
                current = candidate
            else:
                labels.append(current)
                current = word
        if current:
            labels.append(current)
    return "\n".join(labels)


def test_a_line_break_in_the_middle_of_a_sentence_is_not_the_end_of_it():
    text = (
        "Bombenfund in Dresden - Evakuierung erforderlich - Dresden\n"
        "Bei Abrissarbeiten an der Carolabrücke wurde gestern Vormittag eine 250-kg-Fliegerbombe britischer Bauart aus dem Zweiten "
        "Weltkrieg gefunden. Alle Personen im festgelegten Evakuierungsbereich müssen ihre Wohnungen heute bis 09:00 Uhr verlassen.\n"
        "Umfahren Sie das betroffene Gebiet weiträumig.\nMeiden Sie das betroffene Gebiet.\n"
        "Schließen Sie Fenster und Türen und schalten Sie Lüftungen und Klimaanlagen ab.\n"
    )
    pieces = wrapped(text)
    assert "aus dem Zweiten\nWeltkrieg" in pieces and pieces != text  # a sentence is cut by the transport
    assert "Schließen Sie Fenster und Türen und schalten Sie Lüftungen und Klimaanlagen ab." in pieces
    told = shorten(pieces, 180, wrap_bytes=128)
    assert told.parts == shorten(text, 180).parts
    assert "aus dem Zweiten Weltkrieg gefunden." in " ".join(told.parts)
    # Not told about the pieces, the break is taken as meant - visible, and never silently glued.
    assert "Zweiten; Weltkrieg" in " ".join(shorten(pieces, 180).parts)
    # A standard sentence that was cut in two by the transport is still found.
    long = "Lage - Ort\n" + "Sehr " * 9 + "große Vorsicht ist geboten. Schließen Sie Fenster und Türen und schalten Sie Lüftungen und Klimaanlagen ab. " + "Text " * 30
    assert "\n" in wrapped(long).split("Schließen Sie")[1].split("ab.")[0]
    assert "Fenster/Türen zu, Lüftung/Klima aus" in " ".join(shorten(wrapped(long), 180, wrap_bytes=128).parts)
    # A short heading stays a heading: the next word would have fitted, so the break is meant.
    assert shorten(pieces, 180, wrap_bytes=128).parts[0].startswith("Bombenfund in Dresden - Evakuierung erforderlich - Dresden: ")


def test_the_same_result_without_line_breaks():
    flat = " ".join(FIRE.split("\n")).strip()
    outcome = shorten(flat, 180)
    joined = " ".join(outcome.parts)
    assert "Fenster/Türen zu, Lüftung/Klima aus" in joined and "Gebiet meiden" in joined and "Lagerhalle" in joined
    assert "Wir informieren Sie" not in joined


def test_nothing_of_the_free_text_is_lost_or_changed():
    text = FIRE + "Die Sammelstelle ist die Turnhalle in der Schulstraße 12, Bürgertelefon 0561 1234567.\n"
    outcome = shorten(text, 180)
    joined = normalise(" ".join(outcome.parts))
    for sentence in ("In Kassel-Bettenhausen brennt eine Lagerhalle.", "Es kommt zu starker Rauchentwicklung in Richtung Innenstadt.",
                     "Die Sammelstelle ist die Turnhalle in der Schulstraße 12, Bürgertelefon 0561 1234567."):  # fmt: skip
        assert normalise(sentence) in joined
    # A sentence that only resembles a standard one is not touched.
    odd = shorten("Lage in Musterstadt\n" + "x" * 150 + ".\nMeiden Sie das betroffene Gebiet nicht.", 180)
    assert "Meiden Sie das betroffene Gebiet nicht." in " ".join(odd.parts)


def test_an_all_clear_does_not_repeat_the_warning():
    text = (
        "Entwarnung: Großbrand in Kassel-Bettenhausen - Stadt Kassel\n"
        'Dies ist die Entwarnung zur Warnung "Großbrand in Kassel-Bettenhausen - Stadt Kassel" vom 11.09.2025 10:59:55 '
        "gesendet durch LS Kassel (DEU, HE, Kassel). Die Warnung ist aufgehoben.\n"
        "In Kassel-Bettenhausen brennt eine Lagerhalle.\nEs besteht keine Gefahr.\nMeiden Sie das betroffene Gebiet.\n"
    )
    outcome = shorten(text, 180)
    assert outcome.cancel and outcome.parts == ["Entwarnung: Großbrand in Kassel-Bettenhausen - Stadt Kassel: keine Gefahr"]
    assert [piece.label for piece in outcome.pieces[0]] == [LEAD, CALM]
    assert {"R-CANCEL-OPENING-DROPPED", "R-CANCEL-ACTIONS-DROPPED", "R-CANCEL-TEXT-DROPPED"} <= set(outcome.rules)
    # On request the free text stays - the instructions of the ended warning never do.
    kept = shorten(text, 180, cancel="all")
    assert "brennt eine Lagerhalle" in " ".join(kept.parts) and "meiden" not in " ".join(kept.parts).lower()
    # The same without line breaks: the heading has no full stop and runs into the opening.
    assert shorten(" ".join(text.split("\n")).strip(), 180).parts == outcome.parts
    # Without a heading of its own the all-clear is named after the warning it ends.
    bare = shorten(text.split("\n", 1)[1], 180)
    assert bare.parts[0].startswith("Entwarnung: Großbrand in Kassel-Bettenhausen - Stadt Kassel")


def test_openings_without_content_are_left_out_but_a_telephone_number_stays():
    text = (
        "Es folgt eine wichtige Information der Leitstelle Musterkreis:\n"
        "Trinkwasser in Musterdorf verunreinigt\n"
        + "Das Leitungswasser in Musterdorf, Oberdorf und Unterdorf ist nach einem Rohrbruch mit Keimen belastet und darf nicht getrunken werden. " * 2
        + "\nWeitere Informationen finden Sie auf der Internetseite des Kreises.\n"
        "Weitere Informationen unter Telefon 06123 456789.\n"
    )
    outcome = shorten(text, 180)
    joined = " ".join(outcome.parts)
    assert outcome.parts[0].startswith("Trinkwasser in Musterdorf verunreinigt")
    assert "Es folgt eine" not in joined and "Internetseite" not in joined and "06123 456789" in joined
    notes = (
        "Gefahrendurchsage Musterstadt\nRedaktioneller Hinweis:\nDer Text ist als Sofortmeldung zu senden.\nBei Rückfragen Tel. 040 1234.\nText:\n"
        + "In der Innenstadt besteht Gefahr durch herabfallende Dachziegel, bleiben Sie zu Hause und halten Sie Abstand zu Gebäuden. " * 2
    )
    joined = " ".join(shorten(notes, 180).parts)
    assert "Sofortmeldung" not in joined and "040 1234" not in joined and "Dachziegel" in joined


def test_messages_respect_the_budget_in_bytes_and_long_sentences_are_cut_at_words():
    long = "Lage\n" + " ".join(["Überschwemmungsgefährdete"] * 30) + "."
    outcome = shorten(long, 100)
    assert len(outcome.parts) > 3 and all(utf8_len(part) <= 100 for part in outcome.parts)
    assert " ".join(outcome.parts).count("Überschwemmungsgefährdete") == 30
    assert shorten("", 180).parts == [] and shorten("Text", 0).parts == []
    # Several pointers to the media become one.
    media = shorten("Lage in Musterstadt\n" + "y" * 160 + ".\nInformieren Sie sich in den Medien, zum Beispiel im Lokalradio.\n"
                    "Schalten Sie Rundfunk und Fernsehen an.\nInformieren Sie sich über alle verfügbaren Medien.", 180)
    assert "Lokalradio hören" in " ".join(media.parts) and "Radio/TV" not in " ".join(media.parts) and "R-MEDIA-POINTER-ONCE" in media.rules
    # Twice the same instruction is said once.
    twice = shorten("Lage in Musterstadt\n" + "y" * 160 + ".\nMeiden Sie das betroffene Gebiet.\nMeiden Sie das betroffene Gebiet.", 180)
    assert " ".join(twice.parts).count("Gebiet meiden") == 1
