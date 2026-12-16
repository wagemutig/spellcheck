# Änderungsprotokoll

Alle wichtigen Änderungen an der Rechtschreibprüfung. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionen nach [SemVer](https://semver.org/lang/de/).

## [1.5.0] – 2026-12-16
### Neu
- **Fortschrittsanzeige**: Während der Prüfung zeigt ein Balken, was gerade passiert – Hochladen (in %), Texterkennung «Seite 2 von 5», Rechtschreibung & Grammatik, KI-Prüfung und Ergebnis.
- **Zeitschätzung**: «noch ca. 20 s» – berechnet aus den bisherigen Prüfungen und laufend angepasst, z. B. an die tatsächliche Dauer pro gescannter Seite.
- Ist die KI-Prüfung gerade nicht erreichbar, wird sie übersprungen, statt die Prüfung aufzuhalten.
### Verbessert
- Schnellerer Start nach einem Neustart des Servers: Die Prüfprogramme werden für alle Sprachen und Einstellungen vorgewärmt.

## [1.4.0] – 2026-12-16
### Neu
- **Schweizer Typografie**: Die Prüfung achtet auf Schweizer Regeln – Anführungszeichen «…» und ‹…› statt „…“ oder "…", ss statt ß, Halbgeviertstrich – als Gedanken- und Bis-Strich (10–12), typografischer Apostroph ’, Auslassungspunkte …, Tausender mit Apostroph (10’000), Leerzeichen zwischen Zahl und Einheit (5 %, 10 km) sowie CHF vor dem Betrag (CHF 20.–).
- Typografie-Hinweise haben eine eigene Farbe und heissen **Typografie**.
- **Ein- und ausschaltbar**: Mit «Typografie prüfen (Schweizer Regeln)» unter dem Formular. Die Einstellung merkt sich Ihr Browser.
### Hinweis
- Adressen (URLs), E-Mail-Adressen und Code werden bei der Typografie nicht geprüft.

## [1.3.0] – 2026-12-16
### Neu
- **Auswertung zur Verbesserung der Prüfung**: Pro Prüfung werden jetzt Ihre E-Mail-Adresse, Zeitpunkt, Dateityp, Länge, Dauer und die gefundenen Fehler mit kurzem Textausschnitt (bis 5 Wörter davor und danach) gespeichert.
- **Text freiwillig spenden**: Mit dem neuen Häkchen «Text für die Weiterentwicklung speichern» können Sie den ganzen Text zur Verfügung stellen – standardmässig aus, bitte vorher Namen entfernen.
### Datenschutz
- Hochgeladene Dateien werden weiterhin sofort gelöscht. Fundstellen und gespeicherte Texte werden nach **90 Tagen** gelöscht, die Statistik ohne Text nach **12 Monaten**.
- Die Daten liegen nur auf dem eigenen Server; Zugriff hat nur der Betreiber. Auf Wunsch werden alle Ihre Daten gelöscht.

## [1.2.1] – 2026-12-16
### Intern
- Projektdokumentation (README mit Architektur- und Datenschutzübersicht) überarbeitet.

## [1.2.0] – 2026-12-16
### Neu
- **Was ist neu**: Nach einem Update zeigt die Seite beim ersten Besuch kurz die Neuerungen an.
- **Versionshistorie**: Alle Änderungen sind jederzeit über den Link unten auf der Seite abrufbar.

## [1.1.0] – 2026-12-16
### Neu
- **KI-Grammatikprüfung**: Zusätzlich zur Regelprüfung liest ein KI-Modell (auf eigener Hardware, ohne Cloud) den Text gegen und findet Fehler, die Regeln übersehen – z. B. «am PHZH» statt «an der PHZH», «das» statt «dass», falsche Fälle oder Gross-/Kleinschreibung.
- KI-Funde sind farbig markiert und mit **KI-Hinweis** beschriftet, auch im heruntergeladenen Bericht.
### Hinweis
- Ist das KI-Modell gerade nicht erreichbar, erscheinen nur die Ergebnisse der Regelprüfung.

## [1.0.1] – 2026-12-16
### Neu
- Zugang über **spellcheck.colinschmid.net** mit Anmeldung per E-Mail-Code.

## [1.0.0] – 2026-12-15
### Neu
- Rechtschreib- und Grammatikprüfung für Deutsch (Schweiz, Deutschland, Österreich).
- Hochladen von PDF, Word (.docx), Text und Fotos (JPG, PNG, HEIC) mit Texterkennung (OCR) – oder Text direkt einfügen.
- Fehler im Text markiert, nummerierte Liste mit Vorschlägen und **Bericht herunterladen**.
- Datenschutz: Dateien werden nur für die Prüfung verarbeitet und sofort gelöscht.
