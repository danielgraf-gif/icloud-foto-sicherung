# Third-party software

| Component | License | How it is used |
|---|---|---|
| [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader) | MIT | **Not bundled.** Downloaded separately by the user (button in the app) and run as an external program. |
| [Qt for Python / PySide6](https://doc.qt.io/qtforpython/) | LGPL v3 | Bundled in the Windows EXE. |
| [keyring](https://github.com/jaraco/keyring) | MIT | Bundled in the Windows EXE. |
| [PyInstaller](https://pyinstaller.org/) | GPL v2 with bootloader exception | Used to build the EXE; the exception allows distributing the result under any license. |

## Qt / PySide6 (LGPL v3)

The Windows EXE contains unmodified Qt and PySide6 libraries, licensed under the
GNU Lesser General Public License v3 (<https://www.gnu.org/licenses/lgpl-3.0.html>).
Source code for Qt and PySide6 is available at <https://download.qt.io/official_releases/QtForPython/>
and <https://code.qt.io/>.

Because this application is fully open source and ships its build script
(`build.bat` and `.github/workflows/build.yml`), you can rebuild the EXE at any time against
a modified or different version of PySide6/Qt.

## Trademarks

This project is not affiliated with, endorsed by, or sponsored by Apple Inc.
Apple, iCloud and iPhone are trademarks of Apple Inc., registered in the U.S. and other countries.
