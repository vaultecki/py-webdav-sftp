# Windows-Testcheckliste

Manueller Testplan für das, was unter Linux nicht automatisiert getestet werden kann:
GUI-Rendering und das Verhalten des Windows-Explorers. Ca. 15 Minuten.

Voraussetzungen: Windows-Rechner mit `WebClient`-Dienst (bei Client-Editionen
vorhanden), Python 3.12+, Zugriff auf einen SSH/SFTP-Server. Adminrechte und
Laufwerksbuchstaben sind nicht nötig.

## 0. Setup

- [ ] `pip install .` läuft ohne Fehler durch
- [ ] `~/.ssh/config` enthält einen Test-Host mit funktionierendem Key-Login
- [ ] `ssh <host>` funktioniert ohne Passwortabfrage

## 1. GUI

- [ ] `python main.py` startet ohne Exceptions, "Laden" zeigt die Hosts aus der SSH-Config
- [ ] Rechte-Maske: `640` bei Dateien zeigt `rw-r-----`, leeres Feld zeigt "Standard des Servers (umask)", `999` zeigt "ungültig"
- [ ] Mit ungültigen Rechten "Starten" → Fehlermeldung, Server startet nicht
- [ ] Host und Remote-Path setzen, Rechte `640`/`750` eintragen, "Starten" → Status "Läuft", Log zeigt beide Adressen
- [ ] Konfiguration speichern, neu starten → Rechte sind noch eingetragen
- [ ] Fenster bei laufendem Server schließen → der Python-Prozess beendet sich

### SSH-Key mit Passwort (falls vorhanden, ohne laufenden SSH-Agent)

- [ ] "Starten" → Passwortdialog erscheint, Eingabe ist verdeckt
- [ ] Falsches Passwort → Dialog fragt erneut; richtiges → Status "Läuft"
- [ ] "Abbrechen" → Status "Gestoppt", erneutes Starten ist möglich
- [ ] Stoppen und wieder starten → keine erneute Abfrage
- [ ] CLI fragt im Terminal verdeckt nach dem Passwort

## 2. Zugriff im Explorer

- [ ] `\\localhost@<port>\DavWWWRoot` in die Adresszeile eingeben → Inhalt des Remote-Path erscheint
- [ ] `http://localhost:<port>` im Browser zeigt das Listing

## 3. Dateioperationen im Explorer

- [ ] **Ordner anlegen** (Rechtsklick → Neu → Ordner) und direkt benennen
- [ ] Unterordner darin anlegen, Name mit Umlaut und Leerzeichen
- [ ] Neue Textdatei anlegen, Inhalt speichern, wieder öffnen
- [ ] Bestehende Datei ändern und speichern
- [ ] Datei und Ordner umbenennen, in Unterordner verschieben, kopieren
- [ ] Ordner mit Inhalt löschen
- [ ] Datei > 50 MB kopieren → schlägt fehl (bekanntes `WebClient`-Limit, siehe README)

## 4. Änderungszeiten

- [ ] Spalte "Änderungsdatum" stimmt mit `ls -l` auf dem Server überein (Zeitzone beachten)
- [ ] Alte lokale Datei auf den Server kopieren → Änderungsdatum bleibt erhalten, auch laut `ls -l`
- [ ] Datei vom Server auf den Desktop kopieren → Änderungsdatum bleibt erhalten

## 5. Rechte

- [ ] `ls -l` auf dem Server: neue Dateien haben `-rw-r-----`, neue Ordner `drwxr-x---`
- [ ] Bestehende Datei mit anderen Rechten überschreiben → Rechte bleiben unverändert

## 6. CLI

- [ ] `python cli.py --help` zeigt alle Optionen
- [ ] `python cli.py --host <host> --remote-path <pfad> --file-mode 640 --dir-mode 750` startet, Zugriff im Explorer klappt
- [ ] `Strg+C` → Server stoppt, der Prozess beendet sich

## 7. Autostart (GUI)

- [ ] "Autostart" aktivieren, speichern, Anwendung neu starten → Server startet, Fenster minimiert sich

## Ergebnis

```
Datum:
Windows-Version:
Auffälligkeiten:
```
