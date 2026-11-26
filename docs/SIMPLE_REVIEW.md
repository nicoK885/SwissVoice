# SwissVoice: einfacher Ablauf

## Auf dem Handy

1. SwissVoice öffnen. Der PC muss eingeschaltet sein und SwissVoice muss dort laufen.
2. **Aufnehmen** antippen, normal Schweizerdeutsch sprechen, dann **Stopp**.
3. SwissVoice schickt die Aufnahme an deinen PC und startet dort automatisch Local Whisper. Das Ergebnis erscheint als Text.
4. **Passt** übernimmt den angezeigten Text. **Ändern** öffnet die Bearbeitung. **Später** legt die Aufgabe im Verlauf ab.
5. Mit **Text kopieren** kannst du das Ergebnis in anderen Apps verwenden.

Misslungene Aufnahme? Tippe während des Sprechens auf **Aufnahme abbrechen**: Es wird nichts hochgeladen. Nach dem Stoppen kannst du **Verwerfen** wählen; wenn der PC bereits transkribiert, bleibt die App bis zum Abschluss der Löschung geöffnet. Beim fertigen Text löscht **Aufnahme löschen** den gesamten betreffenden Verlaufseintrag samt aufbewahrtem Audio und Korrekturen. Bereits an einen externen Anbieter gesendete Daten können damit nicht zurückgerufen werden.

Dateien, Manifeste und Referenztexte musst du für diesen Alltagsablauf nicht von Hand anlegen. Technische Auswahlmöglichkeiten und der bisherige Vergleich befinden sich unter **Erweitert**.

## Zwei getrennte Einstellungen

- **Claude-Korrekturhilfe:** Nach deiner Zustimmung darf der erkannte Text an Claude geschickt werden. Der Vorschlag wird angezeigt und Änderungen sind sichtbar. Du entscheidest, welchen Text du übernimmst. Claude bekommt die Aufnahme nicht und kann akustische Missverständnisse deshalb nicht zuverlässig auflösen. Die Hilfe ist auf Hochdeutsch ausgerichtet.
- **Audio aufbewahren:** Die Aufnahme bleibt auf dem PC, damit du sie später erneut anhören kannst. Ohne diese Option wird sie nach der Verarbeitung entfernt; der Text bleibt im Verlauf. Das Löschen des Verlaufseintrags entfernt auch die zugehörigen gespeicherten Daten.

Beide Einstellungen sind zunächst aus. Ihre Auswahl wird in diesem Browser gemerkt. Auf einem anderen Gerät oder nach dem Löschen der Browserdaten musst du sie erneut wählen. Die App speichert keine Aufnahme und keinen Transkripttext in localStorage.

## Claude über das bestehende Abo

Einmalige Einrichtung auf dem PC:

- Die native Claude-Code-Anwendung muss installiert und mit deinem Claude-Konto angemeldet sein.
- In `.env` muss `SWISSVOICE_CLAUDE_ENABLED=true` stehen. Der Beispielwert bleibt für neue Installationen `false`.
- SwissVoice nach einer Änderung der Serverkonfiguration neu starten.

Die Anbindung verwendet den angemeldeten Claude-Code-Aufruf und keine API-Schlüssel. Es gibt keinen automatischen Wechsel zu API-Abrechnung. Die Nutzung zählt gegen die verfügbaren Claude-Nutzungslimits; SwissVoice ändert keine Abrechnungs- oder Extra-Usage-Einstellung deines Kontos. Ohne Anmeldung, bei einem Limit oder nach einem Timeout bleibt der lokale Text verfügbar.

Der Kindprozess bekommt nur den Transkripttext über die Standardeingabe, keine Audio-Datei. Dateiwerkzeuge, MCP-Werkzeuge und projektspezifische Anweisungen sind für diesen Aufruf ausgeschaltet. Rohantworten und Transkripte werden nicht in Anwendungslogs ausgegeben.

## Übernommen ist nicht automatisch eine geprüfte Referenz

SwissVoice hält drei Inhalte getrennt:

| Inhalt | Bedeutung |
| --- | --- |
| Original | Unveränderter Text der Spracherkennung |
| Übernommener Text | Von dir mit **Passt** oder nach Bearbeitung gespeicherter Text |
| Geprüfte Referenz | Text, den du ausdrücklich mit der aufbewahrten Aufnahme abgeglichen und einer Sprache zugeordnet hast |

Der normale **Passt**-Knopf erzeugt keine Auswertungsreferenz. Unter **Original und Qualitätsprüfung** kannst du die separate Prüfung bestätigen. Dafür muss die Aufnahme aufbewahrt sein. Wähle die Sprache des tatsächlich geprüften Textes: Hochdeutsch oder Schweizerdeutsch. Ein später geänderter Text muss neu geprüft werden.

Diese Unterscheidung verhindert, dass ein KI-Vorschlag sich selbst als korrekte Vergleichsgrundlage bestätigt. Die Erkennungsqualität für echte Schweizerdeutsch-Aufnahmen muss weiterhin mit unabhängig geprüften Aufnahmen gemessen werden. Das Speichern von Korrekturen trainiert Whisper nicht automatisch neu.

## Wenn etwas nicht klappt

- **PC nicht erreichbar:** Prüfen, ob er läuft, SwissVoice gestartet ist und die Geräte über Tailscale verbunden sind.
- **Kein lokales Modell verfügbar:** Der einfache Ablauf nennt den fehlenden Provider. Er lädt kein Modell automatisch und wechselt nicht in die Cloud.
- **Claude nicht verfügbar:** Den lokalen Text direkt übernehmen oder selbst ändern; den Vorschlag später nochmals versuchen.
- **Speichern fehlgeschlagen:** Der bearbeitete Text bleibt in der geöffneten Ansicht. Erneut speichern. Die Seite vor erfolgreichem Speichern nicht schliessen.
- **Alte Oberfläche:** Die Seite neu laden. Eine bereits geöffnete Home-Screen-App gegebenenfalls schliessen und erneut öffnen.

## Automatisierte Prüfungen

`scripts/verify.ps1` prüft Backend, Frontend, Typen, Formatierung, Build und Browserabläufe. Die Browserprüfungen verwenden Testprovider und simuliertes Audio. Die mobile Ansicht wird in Chromium emuliert; dies ersetzt keinen Test auf einem echten iPhone mit Safari und echter Schweizerdeutsch-Sprache.
