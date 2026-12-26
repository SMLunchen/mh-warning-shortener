# mh-warning-shortener

Kürzt amtliche Warntexte für Funknachrichten – mit einer Tabelle, **ohne Sprachmodell**.
Läuft als AUX-Processor am MeshHessen DAB+ Warning Gateway (Schnittstelle
`POST /api/v1/process`), rein lokal, nur Python-Standardbibliothek.

Eine Meshtastic-Nachricht fasst rund 200 Bytes. Eine amtliche Warnung ist im Mittel 700 Bytes
lang. Dieser Dienst macht daraus eine Folge von Nachrichten, die jede für sich ins Budget
passt, die wichtigste zuerst.

## Was er tut

1. **Passt der Text in eine Nachricht, bleibt er, wie er ist.**
2. **Standardsätze werden durch Kurzformen ersetzt.** Amtliche Warnungen bestehen bei den
   Handlungsanweisungen fast nur aus festen Bausteinen mit immer gleichem Wortlaut.
   „Schließen Sie Fenster und Türen und schalten Sie Lüftungen und Klimaanlagen ab." wird zu
   „Fenster/Türen zu, Lüftung/Klima aus". Die Tabelle steht in
   [shortener/data/blocks.json](shortener/data/blocks.json): 80 amtliche Bausteine und 20
   häufige Sätze, die Behörden selbst schreiben. Bausteine ohne Anweisung („Wir informieren
   Sie, wenn die Gefahr vorüber ist.") entfallen; von mehreren Verweisen auf die Medien
   bleibt einer.
3. **Feste Vorspänne entfallen:** „Es folgt eine Information der Leitstelle …:", Hinweise für
   Redaktionen („Redaktioneller Hinweis: … Text:"), bloße Verweise auf weitere Informationen
   (nicht, wenn eine Telefonnummer darin steht).
4. **Eine Entwarnung behält ihre Überschrift** und Beruhigendes („keine Gefahr"). Die
   Anweisungen und die Beschreibung der beendeten Warnung werden nicht wiederholt – im
   ausgewerteten Material schleppen 71 % der Entwarnungen die alten Anweisungen mit, und bei
   drei von vier ist der freie Text wortgleich die alte Beschreibung.
5. **Reihenfolge und Aufteilung:** Überschrift, dann die Anweisungen, dann alles Übrige im
   Wortlaut; geschnitten wird an Satzgrenzen, ein überlanger Satz an Wortgrenzen.

**Text in Stücken:** Kommt ein Text über DAB als Folge dynamischer Labels (das Gateway meldet
`text_origin = dls`), besteht er aus Stücken von höchstens 128 Bytes mit einem Zeilenumbruch
dazwischen – auch mitten im Satz. Der Dienst setzt solche Zeilen wieder zusammen: Hätte das
erste Wort der nächsten Zeile nicht mehr in das Stück gepasst, war das Stück voll und der
Satz geht weiter. Im Testmaterial ergibt das bei 96,8 % der Texte dasselbe Ergebnis wie ohne
Zerlegung; beim Rest fällt ein gemeinter Umbruch zufällig auf ein volles Stück, dann steht
ein Leerzeichen statt eines Strichpunkts oder die Überschrift läuft in den ersten Satz. Text
geht dabei nie verloren. Wie ein Sender wirklich umbricht, ist am Signal noch zu sehen.

Alles, was nicht in der Tabelle steht, bleibt **Wort für Wort**. Es wird nichts umformuliert,
also auch nichts erfunden, keine Verneinung verloren und kein Ortsname verändert. Derselbe
Text ergibt immer dasselbe Ergebnis. Jedes Stück der Ausgabe nennt die Stelle im Original,
von der es stammt, und alles Weggelassene wird mit Grund und Wortlaut gemeldet
(`diagnostics.notes`, auf Deutsch, für den, der das Ergebnis in der Oberfläche des Gateways liest).

```
$ python -m shortener try < warnung.txt
(1/2) [169 B] Großbrand in Kassel-Bettenhausen - Stadt Kassel: Fenster/Türen zu, Lüftung/Klima aus; Gebiet meiden; Lokalradio hören. In Kassel-Bettenhausen brennt eine Lagerhalle.
(2/2) [60 B] Es kommt zu starker Rauchentwicklung in Richtung Innenstadt.
```

## Was er nicht kann

Den **frei formulierten Teil** (die Beschreibung) verdichtet er nicht – der kommt im Wortlaut
mit und kostet Nachrichten. Gemessen an 2 062 echten Warnungen von 2021 bis 2026
(`python tools/evaluate.py`, Budget 180 Bytes):

| | 1 Nachricht | bis 2 | bis 3 | bis 4 | Mittel |
|---|---|---|---|---|---|
| ohne Kürzen, nur aufgeteilt | 1 % | 10 % | 24 % | 42 % | 5 |
| **mit diesem Dienst** (1 639 Warnungen und Aktualisierungen) | 3 % | 20 % | 40 % | 56 % | 4 |
| davon hohe Warnstufen (321) | 2 % | 17 % | 33 % | 50 % | 4 |
| Entwarnungen (423) | 100 % | | | | 1 |

Zwei Nachrichten reichen also nur bei jeder fünften Warnung. Wer die Beschreibung mitnehmen
und trotzdem bei zwei Nachrichten bleiben will, braucht für diesen Teil eine inhaltliche
Verdichtung (lokales Sprachmodell mit festem Prüfer dahinter) – das ist hier nicht gebaut.
Einzelne Warnungen sind Verordnungstexte mit mehreren tausend Zeichen; die brauchen Dutzende
Nachrichten, und der Bot muss begrenzen, wie viele er sendet.

## Starten

```sh
python -m shortener                       # Dienst auf Port 8080
python -m shortener try 180 < text.txt    # einen Text ausprobieren (dritte Zahl 128: Text kam in Labels)
docker build -t mh-warning-shortener:0.1.0 .
```

| Umgebungsvariable | Vorgabe | Bedeutung |
|---|---|---|
| `PROCESSOR_PORT`, `PROCESSOR_BIND` | `8080`, `0.0.0.0` | wie beim Beispiel-Processor des Gateways |
| `SHORTENER_MEDIA` | `keep` | `drop`: Verweise auf Radio und Medien ganz weglassen |
| `SHORTENER_CANCEL` | `lead` | `all`: bei Entwarnungen auch den freien Text mitnehmen |

Der Dienst hat keinen Zustand, baut keine Verbindungen auf und protokolliert weder Anfragen
noch Warntexte. Der Warntext ist nicht vertrauenswürdige Eingabe: Er wird nur mit festen
Sätzen und Mustern verglichen.

## Am Gateway anschließen

`aux.url` auf `http://<host>:8080/api/v1/process` setzen, `aux.mode` zunächst auf
`enabled_shadow` (Ergebnisse werden geprüft und angezeigt, aber nicht an den Bot gegeben).
Im Compose-Stack des Gateways ersetzt das Image den Dienst `processor`.

**Mehrere Nachrichten:** Die Schnittstelle des Gateways (API v1) kennt einen Text je Antwort
(`summary`). Dieser Dienst liefert zusätzlich `parts` (die Nachrichten in Sendereihenfolge)
und `parts_needed`.

- Erlaubt die Anfrage mehrere Nachrichten (`constraints.max_parts` ≥ 2) und reicht das:
  `status = candidate`, `summary` ist die erste Nachricht, `parts` sind alle.
- Braucht das Ergebnis mehr als erlaubt – auch, solange das Gateway `max_parts` nicht
  mitschickt und es bei einer Nachricht bleibt: `status = over_budget`, `incomplete = true`,
  `summary` ist die erste Nachricht, `critical_omissions` nennt, was fehlt. Still gekürzt wird
  nie.

Das Gateway schickt beides mit, sobald es die Processor-Schnittstelle 1.1 spricht:
`aux.max_parts` (Voreinstellung 4) und `aux.target_parts` (2). Es prüft jede Nachricht auf das
Budget und gibt `parts` im Ereignis `warning.enriched` an den Bot weiter. Das Ziel kennt
dieser Dienst, erreichen kann er es beim freien Text nicht – verfehlt er es, steht das in
`diagnostics.notes`. Ein älteres Gateway schickt `max_parts` nicht; dann bleibt es bei einer
Nachricht und `over_budget`.

Die Teilnummerierung („1/2") gehört dem Bot; dafür und für sein Präfix ist die Reserve
(`reserved_utf8_bytes`) da.

## Tabelle pflegen

Jeder Eintrag in `blocks.json` hat `id`, `kind`, `text` (der Wortlaut, exakt) und `short`:

| `kind` | Bedeutung |
|---|---|
| `action` | Handlungsanweisung; entfällt bei einer Entwarnung |
| `calm` | Beruhigendes („keine Gefahr"); bleibt auch bei einer Entwarnung |
| `media` | Verweis auf Radio und Medien; einer bleibt, mit `SHORTENER_MEDIA=drop` keiner |
| `info` | sagt nichts zu tun; entfällt, `short` ist leer |

Verglichen wird Satz für Satz; nur Typografie zählt nicht (Leerraum, Aufzählungszeichen,
Groß-/Kleinschreibung, Anführungszeichen, Strichformen). Ein Satz, der einem Baustein nur
ähnelt, bleibt unberührt. **Die Kurzformen sind ein Entwurf und vor dem Echtbetrieb zu
prüfen.** `tests/test_blocks.py` passt auf, dass eine Kurzform keine Verneinung, kein „nur"
und keine Zahl ihres Bausteins verliert. Nach einer Änderung die Version in der Datei
erhöhen – sie steht als `ruleset_version` in jeder Antwort.

## Testmaterial

`corpus/mowas-2021-2026.jsonl`: 2 062 verschiedene Texte aus 1 660 amtlichen Warnungen
(Überschrift, Beschreibung, Handlungsanweisung, Art, Stufe). Gesammelt mit
`tools/collect_corpus.py`: Kennungen aus Archivständen der Liste aktiver Warnungen
(web.archive.org), Texte aus dem amtlichen Archiv von warnung.bund.de. Es ist eine Stichprobe:
lang laufende Warnungen sind überrepräsentiert, 81 % haben die niedrigste Stufe. Die Datei ist
von der Versionsverwaltung ausgenommen; vor einer Veröffentlichung die Bedingungen der Quelle
prüfen.

In welcher Form ein Text über DAB ankommt, ist offen – bisher kam dort nur der Funktionstest
ohne Text. Die Auswertung rechnet deshalb zwei Formen durch (Felder auf eigenen Zeilen, alles
als ein Absatz); die Ergebnisse unterscheiden sich kaum.

## Tests

```sh
python -m pytest        # braucht pytest; jsonschema für die Prüfung gegen das Gateway-Schema
```

23 Tests, darunter jeder Text des Testmaterials in beiden Formen: Jede Nachricht hält das
Budget, und kein Satz verschwindet, ohne dass er behalten oder als weggelassen gemeldet ist.
