# Pilot: echte Schweizerdeutsch-Aufnahmen testen

Diese Anleitung führt dich durch einen ersten, kleinen Test mit deiner eigenen Sprache:
8–10 kurze Aufnahmen, lokal ausgewertet mit Whisper `small`. Alles bleibt auf deinem PC.

**Was der Pilot zeigt:** wie gut das lokale Modell *deine* Aufnahmen versteht, gemessen
an deinen eigenen, geprüften Referenztexten.
**Was er nicht zeigt:** eine allgemeine Qualität für Schweizerdeutsch. 10 Aufnahmen
einer Person sind ein erster Eindruck, kein Benchmark.

Alle Befehle unten sind PowerShell-Befehle. `$env:USERPROFILE` ist dein Benutzerordner;
passe den Pfad an, falls das Repository woanders liegt.

## 0. Einmalige Vorbereitung

```powershell
cd $env:USERPROFILE\repos\SwissVoice\backend
uv sync --extra local                      # lokale Whisper-Abhängigkeiten
uv run swissvoice download-model small     # einmalig ca. 486 MB nach models\ (nicht in Git)
uv run swissvoice providers                # Zeile whisper_local: faster-whisper/small ... available
cd ..
New-Item -ItemType Directory -Force dataset\private\audio | Out-Null
```

- Das Modell wird **nur** durch `download-model` heruntergeladen, nie automatisch.
- `small` ist die Standardeinstellung; du musst nichts konfigurieren. Falls in deiner
  `.env` eine andere `SWISSVOICE_WHISPER_MODEL`-Zeile steht, zeigt `providers` das an.
- `tiny` ist bereits vorhanden, dient aber nur als Funktionstest der Technik. Ergebnisse
  mit `tiny` sagen nichts über die Qualität für Schweizerdeutsch aus.
- `dataset\private\` und `eval-results\` sind von Git ausgeschlossen. Deine Aufnahmen,
  Referenzen und Ergebnisse landen nie in einem Commit.

## 1. Aufnahmeplan (8–10 Aufnahmen)

Sprich frei und natürlich in deinem Dialekt, so wie im Alltag. Die Themen sind
Gesprächsanlässe, keine Sätze zum Vorlesen. Jede Aufnahme 10–40 Sekunden. Erfinde
Namen, Nummern und Details; verwende keine vertraulichen Arbeits- oder Kundendaten.

| Nr. | Thema | Darauf achten |
|---|---|---|
| pilot-01 | Erzähl, was du am letzten Wochenende gemacht hast (darf erfunden sein) | Alltagssprache |
| pilot-02 | Plane laut das Znacht für morgen und was du noch einkaufen musst | Alltagssprache, Mengen |
| pilot-03 | Status-Update zu einem erfundenen Softwareprojekt «Projekt Murmeli» | Fachbegriffe, z. B. Pull-Request, Deployment, Datenbank, API |
| pilot-04 | Erkläre jemandem, wie man SwissVoice startet | Fachbegriffe, Produktnamen (Whisper, Browser, Mikrofon) |
| pilot-05 | Plane eine Zugreise mit 3–5 Orten, z. B. Winterthur, Olten, Brig, Chur, Rapperswil, Bellinzona | Schweizer Ortsnamen |
| pilot-06 | Vereinbare einen Termin: Datum, Uhrzeit, eine erfundene Bestellnummer, ein Betrag in Franken | Zahlen, Uhrzeiten |
| pilot-07 | Erkläre, was du an einem Anlass *nicht* möchtest oder *nicht* kannst | Verneinungen (nicht, kein, nie, weder … noch) |
| pilot-08 | Nachricht an eine erfundene Kollegin: Sitzung verschieben, wer fehlt, neue Zeit, Raum | Namen, Zeiten, Verneinung |
| pilot-09 | Thema frei wählen, während leise Radio oder Musik läuft | normales Hintergrundgeräusch |
| pilot-10 | In der Küche (Wasserkocher, Abwasch) über Wetter und Pläne für morgen erzählen | normales Hintergrundgeräusch |

## 2. Aufnehmen und bewusst lokal speichern

Standardmässig löscht SwissVoice die Audiodatei sofort nach der Transkription. Für den
Pilot schaltest du das Aufbewahren **nur für diese Sitzung** ein; deine `.env` bleibt
unverändert.

**Fenster 1, Server mit Aufbewahrung starten:**

```powershell
cd $env:USERPROFILE\repos\SwissVoice
$env:SWISSVOICE_RETAIN_AUDIO = "true"
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Öffne <http://127.0.0.1:8000> in Chrome oder Edge auf dem PC. Kontrolle: Unten auf der
Seite steht «Audio is retained on the server.» Wenn dort «Audio is deleted after
transcription.» steht, ist die Aufbewahrung nicht aktiv.

**Pro Aufnahme:**

1. Provider **Local · Local Whisper (small)**, Ausgabe **Standard German**.
   Das Feld «Context hint» bleibt **leer** (sonst gibst du dem Modell die Antwort vor).
2. Mikrofon antippen, sprechen, wieder antippen.
3. Die Vorschau anhören und **jetzt** die Referenz schreiben (siehe Schritt 3), bevor
   du ein Transkript siehst. Notiere sie vorerst in `dataset\private\referenzen.txt`
   (z. B. mit `notepad dataset\private\referenzen.txt`) unter der geplanten Nummer;
   ins Manifest kommt sie in Schritt 4.
4. **Transcribe** drücken. Erst danach wird die Datei aufbewahrt. Mit dem lokalen
   Provider verlässt nichts deinen PC. Schlägt die Transkription fehl, wird nichts
   gespeichert: einfach nochmals aufnehmen.

**Fenster 2, die neueste Aufnahme in den privaten Datensatz kopieren** (Nummer
jedes Mal anpassen):

```powershell
cd $env:USERPROFILE\repos\SwissVoice
$f = Get-ChildItem data\audio | Sort-Object LastWriteTime | Select-Object -Last 1
Copy-Item $f.FullName "dataset\private\audio\pilot-01$($f.Extension)"
```

Aus Chrome/Edge entstehen `.webm`-Dateien. Die Kopie in `dataset\private\audio\` bleibt
erhalten, auch wenn du den Eintrag später in der App löschst.

Wenn du fertig bist: Fenster 1 mit `Ctrl+C` beenden. Die Einstellung gilt nur für dieses
Fenster; beim nächsten normalen Start wird wieder nichts aufbewahrt.

## 3. Anhören und eine treue Referenz schreiben

Die Referenz ist der Massstab für alles Weitere. Sie muss aus dem **Anhören** entstehen,
nicht aus dem Ergebnis der Erkennung.

- Schreibe in Schweizer Hochdeutsch, was du gesagt hast: möglichst wortgetreu übertragen,
  nicht zusammenfassen und nicht «schöner» machen.
- Dialektwörter mit der üblichen hochdeutschen Entsprechung («poschte» → «einkaufen»);
  Eigennamen, Ortsnamen und Fachbegriffe unverändert.
- Füllwörter («äh», «ähm») weglassen. Bei Selbstkorrekturen die gemeinte Fassung schreiben.
- Zahlen einheitlich: Uhrzeiten, Beträge und Nummern in Ziffern («8.15 Uhr», «38 Franken»).
- `ss` statt `ß`. Gross-/Kleinschreibung und Satzzeichen beeinflussen die Fehlerquote nicht.
- Kopiere nie den erkannten Text als Referenz. Falls du später einen Fehler in deiner
  Referenz bemerkst: nochmals anhören, dann korrigieren.

Eine wörtliche Dialekt-Referenz (`reference_swiss_german`) ist optional und für diesen
Pilot nicht nötig.

## 4. Ins private Manifest eintragen

Öffne das Manifest mit dem Editor (er speichert UTF-8, Umlaute bleiben korrekt):

```powershell
notepad dataset\private\manifest.jsonl
```

Pro Aufnahme **eine Zeile**, zum Beispiel:

```json
{"id": "pilot-05", "audio_path": "audio/pilot-05.webm", "dialect_region": "<deine Region>", "recording_conditions": "PC, Headset, ruhiges Zimmer", "reference_standard_german": "Ich fahre zuerst nach Olten und steige dort in den Zug nach Brig um.", "technical_terms": ["Olten", "Brig"], "speaker_id": "s1", "synthetic": false, "notes": "Thema Zugreise"}
```

- `id` = Dateiname ohne Endung; `audio_path` relativ zum Manifest (also `audio/...`).
- `technical_terms`: Namen und Begriffe, die vorkommen. Sie werden nur zur Auswertung
  verwendet (wurden sie erkannt?) und **nicht** an das Modell weitergegeben.
- `speaker_id` als Kürzel (`s1`), kein echter Name.
- Bei Hintergrundgeräusch in `recording_conditions` vermerken, z. B. «Küche, Wasserkocher».
- Erlaubte Felder und Bedeutung: [dataset/README.md](../dataset/README.md). Unbekannte
  oder falsch geschriebene Feldnamen werden mit Zeilennummer gemeldet.
- Schreibe Manifest-Zeilen nicht mit PowerShell-Befehlen wie `Set-Content`; in Windows
  PowerShell 5.1 gehen dabei je nach Weg Umlaute kaputt.

## 5. Lokale Auswertung starten

```powershell
cd $env:USERPROFILE\repos\SwissVoice\backend
uv run swissvoice evaluate --manifest ..\dataset\private\manifest.jsonl --providers whisper_local --out ..\eval-results\pilot-small
```

- Fehler im Manifest erscheinen sofort, z. B. `error: manifest.jsonl:3: ...`; die Zahl
  ist die Zeilennummer.
- Verwende für den Pilot **nicht** `--use-term-hints`: Diese Option gibt dem Modell die
  Fachbegriffe aus dem Manifest vor und verfälscht den Vergleich.

**Optional: Vergleich mit `tiny` auf denselben Dateien** (nur zur Einordnung, nicht als
Qualitätsaussage):

```powershell
$env:SWISSVOICE_WHISPER_MODEL = "tiny"
uv run swissvoice evaluate --manifest ..\dataset\private\manifest.jsonl --providers whisper_local --out ..\eval-results\pilot-tiny
Remove-Item Env:SWISSVOICE_WHISPER_MODEL
```

Für faire Vergleiche: dieselben Audiodateien verwenden, Dateien zwischen den Läufen nicht
verändern oder neu aufnehmen, Referenzen nicht nur für einen Lauf anpassen.

## 6. Ergebnisse ansehen

Im Ordner `eval-results\pilot-small\`:

- `report.md`: Zusammenfassung, verwendetes Modell und Einstellungen (Abschnitt «Run
  settings»), Rechner, Fehlerquoten, Fehlschläge und Rohtexte pro Aufnahme.
- `results.csv`: pro Aufnahme Dauer (`audio_duration_seconds`), Verarbeitungszeit
  (`processing_seconds`), Echtzeitfaktor, Fehlercode bei Fehlschlägen und Rohtext.

**WER** (Wortfehlerrate) und **CER** (Zeichenfehlerrate) messen, wie stark der erkannte
Text *wörtlich* von deiner Referenz abweicht. Eine korrekte hochdeutsche Umformulierung
(«Wir gehen einkaufen» statt «Wir gehen posten») zählt dort als Fehler, ebenso «9» statt
«neun». Deshalb gibt es zusätzlich die Bewertung von Hand.

## 7. Manuelle Bewertung festhalten

Lege `dataset\private\bewertung.md` an (bleibt ausserhalb von Git) und fülle pro
Aufnahme und Modell eine Zeile aus. Beurteile den **Sinn**, nicht den Wortlaut: Eine
gültige Umformulierung ist kein Sinnfehler.

```markdown
| Aufnahme | Modell | Sinn erhalten? (ja/teilweise/nein) | Zahlen & Zeiten korrekt? | Namen & Fachbegriffe korrekt? | Verneinungen erhalten? | Wichtiges weggelassen oder erfunden? | Brauchbarkeit (A/B/C) | Notiz |
|---|---|---|---|---|---|---|---|---|
| pilot-01 | small | | | | | | | |
```

Brauchbarkeit: **A** = ohne Korrektur brauchbar, **B** = mit kleinen Korrekturen,
**C** = nur nach starker Überarbeitung. Halte WER/CER und diese Bewertung getrennt; sie
messen verschiedene Dinge.

Korrekturen in der App («Save correction») sind praktisch zum Ausprobieren, werden aber
von der Auswertung nicht verwendet. Massgebend ist die Referenz im Manifest.

## 8. Datenschutz und Aufräumen

```powershell
cd $env:USERPROFILE\repos\SwissVoice
git status --short                                   # darf nichts aus dataset\private oder eval-results zeigen
git check-ignore -v dataset/private/manifest.jsonl   # zeigt die .gitignore-Regel
```

- App-Verlauf und die App-Kopien in `data\audio\` löschen: in der App «Delete», oder
  alles auf einmal mit `cd backend; uv run swissvoice purge --yes`. Die Dateien in
  `dataset\private\` bleiben dabei erhalten.
- Wenn du den Pilot ganz entfernen willst, lösche zusätzlich `dataset\private\` und
  `eval-results\` von Hand.

## 9. Später und nur nach ausdrücklicher Freigabe: Cloud-Vergleich

Ein Vergleich mit OpenAI ist **nicht** Teil dieses Pilots. Er kostet Geld und sendet deine
Aufnahmen an OpenAI. Wenn du ihn später bewusst machen willst:

- Trage den API-Schlüssel selbst in `.env` ein (`OPENAI_API_KEY=...`). Gib ihn nie in
  einem Chat, einem Ticket oder einer Datei im Repository weiter.
- Erst dann mit ausdrücklicher Bestätigung `--allow-cloud`:
  `uv run swissvoice evaluate --manifest ..\dataset\private\manifest.jsonl --providers whisper_local,openai --allow-cloud --out ..\eval-results\pilot-cloud`

## 10. Was danach offen bleibt

- Aussagen zur Qualität erst nach Auswertung echter Aufnahmen, und nur für diese Aufnahmen.
- Für belastbarere Ergebnisse: mehr Aufnahmen, mehrere Sprecherinnen und Sprecher,
  weitere Dialekte (Ziel laut Projekt: rund 30 Aufnahmen).
- Tests auf dem iPhone sind separat und noch ausstehend:
  [IPHONE_CHECKLIST.md](IPHONE_CHECKLIST.md).
