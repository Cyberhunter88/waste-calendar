# Waste Calendar

Home-Assistant-Custom-Integration fuer Abfallkalender im ICS/iCal-Format.
Die Integration liest eine ICS-Datei oder ICS/iCal-URL und erstellt Sensoren fuer die naechsten
Abholtermine.

## Funktionen

- Einrichtung ueber die Home-Assistant-UI
- Import der heruntergeladenen `.ics`-Datei per Dateiauswahl oder Abruf per URL
- Erinnerung, bevor der Kalender endet, mit direktem Upload der neuen Datei
- Neue Kalenderdatei einspielen, ohne Sensoren und Automationen zu verlieren
- Installation ueber HACS als benutzerdefiniertes Repository
- Sensoren fuer `Bioabfall`, `Papier`, `Gelbe Tonne` und `Restmuell`
- Sensor `Nächste Abholung` ueber alle Abfallarten
- Optionaler Home-Assistant-Kalender mit den kommenden Abfallterminen
- Attribute fuer Tage bis zur Abholung, Heute/Morgen-Status, Originaltermin und Quelle
- Keine PDF-Auswertung und kein Web-Scraping, nur der ICS/iCal-Export

## Installation

### HACS (empfohlen)

[![Open your Home Assistant instance and open a repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Cyberhunter88&repository=waste-calendar&category=integration)

<details>
<summary>Alternative zum Button</summary>

1. In Home Assistant HACS oeffnen.
2. Rechts oben auf die drei Punkte klicken und `Benutzerdefinierte Repositories` waehlen.
3. Die GitHub-Repository-URL einfuegen:
   `https://github.com/Cyberhunter88/waste-calendar`
4. Als Kategorie `Integration` auswaehlen.
5. `Waste Calendar` installieren.
6. Home Assistant neu starten.
7. Unter `Einstellungen > Geraete & Dienste > Integration hinzufuegen` nach `Waste Calendar` suchen.

</details>

### Manuelle Installation

<details>
<summary>Manuelle Installationsschritte</summary>

1. Dieses Repository herunterladen.
2. Den Ordner `custom_components/waste_calendar` in den `custom_components`-Ordner der Home-Assistant-Installation kopieren.
3. Home Assistant neu starten.
4. Unter `Einstellungen > Geraete & Dienste > Integration hinzufuegen` nach `Waste Calendar` suchen.

</details>

## Voraussetzungen

- Home Assistant mit Zugriff auf den Ordner `custom_components`
- Eine ICS-Datei oder ICS/iCal-URL aus dem Online-Abfallkalender der Stadt oder des Entsorgers

## Konfiguration

1. Den Online-Abfallkalender der eigenen Stadt oder des Entsorgers oeffnen.
2. Falls noetig, Strasse und Hausnummer auswaehlen.

### ICS-Datei importieren (am einfachsten)

1. Die Termine als ICS- oder iCal-Datei herunterladen.
2. Beim Hinzufuegen der Integration `ICS-Datei importieren` waehlen.
3. Die gespeicherte Datei auswaehlen und absenden.

### Jedes Jahr: neue Datei einspielen

Zwei Wochen vor dem letzten bekannten Termin erscheint unter `Einstellungen`
der Hinweis, dass der Abfallkalender neue Termine braucht:

1. Hinweis anklicken.
2. Neue `.ics`-Datei aus dem Online-Abfallkalender herunterladen.
3. Datei auswaehlen und absenden. Der Hinweis verschwindet.

Bei einer URL erscheint der Hinweis erst, wenn sie keine kommenden Termine mehr
liefert.

Die Datei laesst sich auch jederzeit ohne Hinweis ersetzen:

1. `Einstellungen > Geraete & Dienste > Waste Calendar` oeffnen.
2. Im Drei-Punkte-Menue des Eintrags `Neu konfigurieren` waehlen.
3. `ICS-Datei importieren` waehlen und die neue Datei absenden.

Die neue Datei ersetzt die alten Termine. Beginnt sie erst im naechsten Jahr,
bleiben die restlichen Termine des laufenden Jahres erhalten.

### ICS/iCal-URL verwenden

1. Den ICS/iCal-Link mit der rechten Maustaste anklicken und
   `Link-Adresse kopieren` waehlen.
2. Beim Hinzufuegen der Integration `ICS-/iCal-URL verwenden` waehlen und die
   Adresse einfuegen.

Hinweis: Manche Browser kopieren Kalenderlinks als `webcal://...`. Die
Integration wandelt diese Adresse automatisch in `https://...` um.

Bei einer URL kann optional das Aktualisierungsintervall angepasst werden. Standard ist alle
12 Stunden. Die Anzeige wird zum Tageswechsel in der Home-Assistant-Zeitzone
aktualisiert, auch wenn der naechste Abruf erst spaeter erfolgt.

Optional kann beim Einrichten oder spaeter in den Integrationsoptionen ein
Home-Assistant-Kalender aktiviert werden. Dieser Kalender zeigt die passenden
Abfalltermine aus der ICS-Datei als ganztägige Termine an.

## Erstellte Sensoren

Die Integration legt diese Entitaeten an:

- `sensor.bioabfall`
- `sensor.papier`
- `sensor.gelbe_tonne`
- `sensor.restmuell`
- `sensor.naechste_abholung`
- `calendar.abfalltermine`, wenn die Kalenderoption aktiviert ist

Jeder Sensor zeigt als Status das naechste bekannte Abholdatum im deutschen
Format, zum Beispiel `17.06.2026`. Wenn die Abholung heute oder am naechsten
Tag stattfindet, zeigt der Status `Heute` oder `Morgen`. Zusaetzlich werden
diese Attribute gesetzt:

- `days_until`
- `is_today`
- `is_tomorrow`
- `next_collection` als technisches ISO-Datum, zum Beispiel `2026-06-17`
- `summary`
- `waste_type`
- `source`

`sensor.naechste_abholung` hat statt `summary` diese Attribute:

- `today` und `tomorrow`: Liste der Abfallarten, die heute oder morgen abgeholt
  werden. `is_today` und `is_tomorrow` koennen hier gleichzeitig zutreffen.
- `calendar_end`: letzter bekannter Termin, zum Beispiel fuer eigene Erinnerungen

## Beispiel Dashboard-Karten

```yaml
type: grid
cards:
  - type: tile
    entity: sensor.naechste_abholung
  - type: tile
    entity: sensor.bioabfall
  - type: tile
    entity: sensor.papier
  - type: tile
    entity: sensor.gelbe_tonne
  - type: tile
    entity: sensor.restmuell
```

## Beispiel Automation

```yaml
alias: Muell morgen rausstellen
trigger:
  - platform: time
    at: "18:00:00"
condition:
  - condition: template
    value_template: >
      {{ state_attr('sensor.naechste_abholung', 'is_tomorrow') }}
action:
  - service: notify.mobile_app_dein_handy
    data:
      title: Muell
      message: >
        Morgen: {{ state_attr('sensor.naechste_abholung', 'tomorrow') | join(', ') }}
```

## Unterstuetzte Terminbezeichnungen

Der Parser erkennt typische deutsche Termintexte, unter anderem:

- `Biotonne`, `Bio`, `Bioabfall`
- `Papiertonne`, `Papier`, `Altpapier`
- `Gelbe Tonne`, `Gelber Sack`, `Gelb`
- `Restabfall`, `Restmuell`, `Schwarze Tonne`

Falls der Kalender andere Bezeichnungen verwendet, koennen neue Suchbegriffe in
`custom_components/waste_calendar/const.py` ergaenzt werden.

## Entwicklung

```powershell
python -m venv .venv
.venv/bin/python -m pip install pytest-homeassistant-custom-component
.venv/bin/python -m pytest -q
```

Die CI fuehrt alle Tests mit Home Assistant 2024.6 und der neuesten vom
Testplugin unterstuetzten Version aus. Mit der neuesten Home-Assistant-Version
prueft sie Parser und Modulimporte. Sind nur `pytest` und
`python-dateutil` installiert, laufen nur die Tests des ICS-Parsers.

## Version 0.3.1

- MIT-Lizenz und Angaben fuer den Marketplace ergaenzt.
- Automatische Pruefung mit HACS und Hassfest.

## Version 0.3.0

- **Wichtig beim Update:** Der interne Name der Integration ist jetzt
  `waste_calendar`. Den bisherigen Eintrag loeschen, aktualisieren, Home Assistant
  neu starten und die Integration neu hinzufuegen.
- `.ics`-Datei direkt per Dateiauswahl importieren.
- Kalender ueber `Neu konfigurieren` ersetzen, ohne den Eintrag neu anzulegen.
- Hinweis mit Datei-Upload, bevor die Termine ausgehen.
- Neuer Sensor `Nächste Abholung` ueber alle Abfallarten.
- Wiederkehrende, verschobene und abgesagte Termine werden unterstuetzt.
- Verstaendliche Fehlermeldungen, wenn eine Datei keine oder nur vergangene
  Abfalltermine enthaelt.
- Deutsche und englische Texte werden im Einrichtungsdialog korrekt angezeigt.
- Termine mit Erinnerungen (`VALARM`) werden richtig erkannt.

## Version 0.2.0

- Zuverlaessige Aktualisierung der Sensoren zum Tageswechsel.
- Verbesserte Verarbeitung von Kalenderdaten und Kalender-Zeitbereichen.
- Korrektes Neuladen nach Optionsaenderungen und Kompatibilitaetspruefungen.

## Repository-Struktur

```text
custom_components/
  waste_calendar/
    __init__.py
    calendar.py
    config_flow.py
    const.py
    coordinator.py
    importer.py
    issues.py
    manifest.json
    repairs.py
    sensor.py
    translations/
    url.py
hacs.json
LICENSE
README.md
```

## Lizenz

[MIT](LICENSE)
