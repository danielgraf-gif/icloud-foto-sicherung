# iCloud Foto-Sicherung

**Kostenlose Tray-App für Windows, die deine iCloud-Fotos automatisch in einen Ordner auf dem PC sichert.**

[🇬🇧 English](README.md) · [⬇ Download](../../releases/latest) · [♥ Spenden per PayPal](https://paypal.me/unserekleinefarm2026)

- **Nur Download:** Es wird nie etwas gelöscht, weder in iCloud noch im Zielordner.
  Löschst du ein Foto am iPhone, bleibt die Kopie am PC erhalten.
- Bereits vorhandene Dateien werden übersprungen. Es kommen also nur neue dazu.
- Originalqualität, inklusive Videos und Live Photos (einstellbar).
- Läuft im Hintergrund, als Symbol unten rechts neben der Uhr.

Als Download-Motor dient [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader),
ein bewährtes Open-Source-Tool.

## 1. Vorbereitung am iPhone (einmalig)

- **Ab iOS 26.4:** Einstellungen → [dein Name] → iCloud → iCloud.com → **„Datenzugriff erlauben“** einschalten.
- **Ältere iOS-Versionen:** Einstellungen → [dein Name] → iCloud → ganz unten **„Auf iCloud-Daten im Web zugreifen“** einschalten.
- Ist der **erweiterte Datenschutz** (ADP) an, setze in der App das Häkchen „ADP aktiv“ und bestätige beim Anmelden die Anfrage am iPhone.

## 2. Installieren

Lade **`iCloud-Foto-Sicherung.exe`** aus dem [neuesten Release](../../releases/latest) und leg sie an einen festen Ort,
z. B. `C:\Tools\iCloud-Foto-Sicherung\`. Nimm keinen Ordner, der mit OneDrive synchronisiert wird.

> Windows SmartScreen warnt beim ersten Start, weil die EXE nicht signiert ist:
> **„Weitere Informationen“ → „Trotzdem ausführen“**.

## 3. Einrichten

1. Starte die App. Das Fenster öffnet sich auf dem Reiter **Einstellungen**.
2. Klicke bei **icloudpd** auf **„Herunterladen“**. Darunter muss „Version … ✔“ stehen.
3. Trage **Apple-ID** und **Zielordner** ein, z. B. `D:\Fotos\iCloud`.
4. Wähle das **Intervall** (Standard: täglich) und hake **„Mit Windows starten“** an.
5. Klicke **„Anmelden …“**, gib dein Passwort ein und danach den **6-stelligen Code** vom iPhone.
   Kommt kein Code, kannst du ihn per SMS anfordern.
6. Bestätige „Sicherung jetzt starten?“. Die erste Sicherung lädt die ganze Mediathek und kann Stunden dauern.

## Bedienung

| Symbolfarbe | Bedeutung |
|---|---|
| 🟢 grün | Letzte Sicherung erfolgreich |
| 🔵 blau | Sicherung läuft |
| 🟠 orange | Anmeldung nötig oder Zielordner (z. B. externe Platte) nicht erreichbar |
| 🔴 rot | Fehler, neuer Versuch automatisch in 60 Minuten |

- **Rechtsklick aufs Symbol:** Jetzt sichern, Vollständiger Abgleich, Zielordner öffnen, Anmelden, Beenden
- **Fenster schließen** = App läuft im Hintergrund weiter. Zum wirklichen Beenden: Rechtsklick → Beenden.
- War der PC zur geplanten Zeit aus, wird die Sicherung kurz nach dem Start nachgeholt.
- **Schnellsuche:** Normale Läufe stoppen nach 100 bereits vorhandenen Dateien am Stück.
  Einmal pro Woche läuft automatisch ein vollständiger Abgleich.

## Alle ~2 Monate: neu anmelden

Apple lässt die 2FA-Freigabe regelmäßig ablaufen. Dann wird das Symbol orange, und du bekommst eine Benachrichtigung.
Klicke auf **„Anmelden …“** und gib den Code vom iPhone ein. Bis dahin pausiert die App,
statt bei jedem Lauf einen Code an dein iPhone zu schicken.

## Wo liegt was?

| Was | Wo |
|---|---|
| Einstellungen, Status, Protokoll | `%APPDATA%\iCloudFotoSicherung\` |
| Anmelde-Sitzung (Cookies) | `%APPDATA%\iCloudFotoSicherung\anmeldung\` |
| Passwort | Windows-Anmeldeinformationsverwaltung, Eintrag `pyicloud://icloud-password` |
| icloudpd.exe | `%APPDATA%\iCloudFotoSicherung\bin\` |

## Einschränkungen

- Gesichert wird deine **persönliche Mediathek**. Eine **geteilte iCloud-Mediathek** und **geteilte Alben** sind nicht enthalten.
- Bearbeitete Fotos werden im Original gesichert, also ohne deine Bearbeitungen.
- icloudpd verwendet keine offizielle Apple-Schnittstelle. Ändert Apple etwas, hilft meist ein Update:
  In den Einstellungen erneut auf **„Herunterladen“** klicken.

## Selbst bauen

Python 3.10+ installieren, Repo klonen, **`build.bat`** doppelklicken. Danach liegt die EXE im Ordner.

## Deinstallieren

1. In der App „Mit Windows starten“ abhaken, dann Rechtsklick aufs Symbol → Beenden.
2. EXE löschen und den Ordner `%APPDATA%\iCloudFotoSicherung` löschen.
3. Optional: In der Windows-Anmeldeinformationsverwaltung den Eintrag `pyicloud://icloud-password` entfernen.

## Unterstützen

Die App ist kostenlos. Wenn sie dir nützt, freue ich mich über eine Spende über [PayPal](https://paypal.me/unserekleinefarm2026), den **Sponsor**-Button
auf der GitHub-Seite oder über „♥ Projekt unterstützen“ im Tray-Menü. Danke! ♥

## Lizenz

[MIT](LICENSE) · Drittkomponenten: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

Nicht mit Apple verbunden. Apple und iCloud sind Marken von Apple Inc.
