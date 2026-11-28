# iCloud Foto-Sicherung

**Free Windows tray app that automatically backs up your iCloud Photos to a folder on your PC.**

[🇩🇪 Deutsche Anleitung](README.de.md) · [⬇ Download](../../releases/latest) · [♥ Donate via PayPal](https://paypal.me/unserekleinefarm2026)

- **Download only.** Nothing is ever deleted, neither in iCloud nor locally. A photo you delete on your iPhone stays in your backup.
- **Runs on a schedule:** hourly up to weekly. If your PC was off at the scheduled time, the backup runs shortly after it starts.
- **Original quality**, including videos and Live Photos (optional).
- **Tray icon with status:** 🟢 backed up · 🔵 running · 🟠 sign-in needed / drive missing · 🔴 error.
- **Safe 2FA handling:** when Apple's sign-in expires (every ~2 months), the app pauses and notifies you. It does not keep sending codes to your iPhone.
- **Password** is stored in the Windows Credential Manager, not in plain text.

The UI is currently German. Translations are welcome.

Downloads are done by [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader),
a mature open-source tool. This app adds the Windows UI, scheduling, notifications and sign-in dialog.

## Quick start

1. **On your iPhone:** Settings → [your name] → iCloud → iCloud.com → turn on **“Allow Data Access”**.
   On iOS before 26.4, the switch is called **“Access iCloud Data on the Web”**.
2. Download **`iCloud-Foto-Sicherung.exe`** from the [latest release](../../releases/latest) and start it.
   SmartScreen may warn because the EXE is unsigned: *More info → Run anyway*.
3. **Einstellungen** tab:
   - Next to *icloudpd*, click **Herunterladen**.
   - Enter your Apple ID and the target folder.
   - Tick **Mit Windows starten**.
4. Click **Anmelden …**, enter your password and the 6-digit code shown on your iPhone.

That's it. The first backup downloads your whole library, which can take hours. Later runs only fetch new items.

## Limitations

- Backs up your **personal library**. A **Shared Library** and **Shared Albums** are not included.
- Edited photos are saved as originals, without your edits.
- With **Advanced Data Protection** turned on, tick the ADP option and approve the request on your iPhone.
- icloudpd uses Apple's non-public web interface. If Apple changes it, update icloudpd via the *Herunterladen* button.

## Build from source

```bat
git clone https://github.com/danielgraf-gif/icloud-foto-sicherung
cd icloud-foto-sicherung
build.bat
```

Requires Python 3.10+. To run without building: `pip install -r requirements.txt` and then `pythonw app.py`.

Tests use a simulated icloudpd and need no Apple account (Linux/macOS):

```bash
pip install -r requirements.txt
QT_QPA_PLATFORM=offscreen python tests/test_app.py
```

Every push builds the EXE via GitHub Actions. Tagging `v1.2.3` publishes a release.

## Support

This app is free. If it saves your photos, you can support further development via the **Sponsor** button on this page or [PayPal](https://paypal.me/unserekleinefarm2026). Thank you! ♥

## License

[MIT](LICENSE) · Third-party components: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

Not affiliated with Apple Inc. Apple and iCloud are trademarks of Apple Inc.
