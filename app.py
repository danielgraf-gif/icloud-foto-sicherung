"""
iCloud Foto-Sicherung
=====================
Kleine Windows-Tray-App, die in regelmäßigen Abständen alle Fotos und Videos
aus iCloud in einen lokalen Ordner herunterlädt (reiner Einweg-Download,
es wird nie etwas gelöscht – weder in iCloud noch lokal).

Download-Motor: icloudpd (https://github.com/icloud-photos-downloader/icloud_photos_downloader)
Oberfläche:     PySide6 (Qt)
Passwort:       Windows-Anmeldeinformationsspeicher (über "keyring"),
                im selben Eintrag, den icloudpd selbst liest.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

try:
    import keyring  # Windows: Anmeldeinformationsverwaltung
except Exception:  # pragma: no cover
    keyring = None

APP_NAME = "iCloud Foto-Sicherung"
APP_ID = "iCloudFotoSicherung"
APP_VERSION = "1.0.0"
# Vor dem Veröffentlichen anpassen:
GITHUB_REPO = "danielgraf-gif/icloud-foto-sicherung"
PROJECT_URL = f"https://github.com/{GITHUB_REPO}"
DONATE_URL = "https://paypal.me/unserekleinefarm2026"
# Genau dieser Dienstname wird von icloudpd (pyicloud_ipd) im Keyring verwendet.
KEYRING_SERVICE = "pyicloud://icloud-password"
GITHUB_LATEST = (
    "https://api.github.com/repos/icloud-photos-downloader/icloud_photos_downloader/releases/latest"
)
IS_WINDOWS = sys.platform.startswith("win")
CREATE_NO_WINDOW = 0x08000000

INTERVALS = [  # (Anzeige, Stunden)
    ("Stündlich", 1),
    ("Alle 6 Stunden", 6),
    ("Alle 12 Stunden", 12),
    ("Täglich", 24),
    ("Alle 3 Tage", 72),
    ("Wöchentlich", 168),
]
FOLDER_STRUCTURES = [  # (Anzeige, icloudpd-Wert)
    ("Jahr\\Monat  (2026\\11)", "{:%Y/%m}"),
    ("Jahr\\Monat\\Tag  (2026\\11\\26)", "{:%Y/%m/%d}"),
    ("Jahr  (2026)", "{:%Y}"),
    ("Alles in einen Ordner", "none"),
]
QUICK_SCAN_UNTIL_FOUND = 100  # Schnellsuche: Stopp nach 100 bereits vorhandenen Dateien
FULL_SCAN_EVERY_DAYS = 7      # trotz Schnellsuche einmal pro Woche vollständig abgleichen
RETRY_AFTER_ERROR_MIN = 60
RETRY_TARGET_MISSING_MIN = 15
STARTUP_GRACE_MIN = 2

COLORS = {
    "grey": "#6B7280",
    "blue": "#2563EB",
    "green": "#16A34A",
    "amber": "#D97706",
    "red": "#DC2626",
}


# --------------------------------------------------------------------------- Pfade


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def cookie_dir() -> Path:
    path = app_data_dir() / "anmeldung"
    path.mkdir(parents=True, exist_ok=True)
    return path


def bin_dir() -> Path:
    path = app_data_dir() / "bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def find_icloudpd(configured: str) -> str:
    """Sucht icloudpd: Einstellung → neben der App → AppData\\bin → PATH."""
    candidates = []
    if configured:
        candidates.append(Path(configured))
    names = ["icloudpd.exe", "icloudpd"] if IS_WINDOWS else ["icloudpd"]
    for folder in (app_dir(), bin_dir()):
        for name in names:
            candidates.append(folder / name)
        candidates.extend(sorted(folder.glob("icloudpd-*-windows-amd64.exe"), reverse=True))
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    found = shutil.which("icloudpd")
    return found or ""


# --------------------------------------------------------------------------- Konfiguration


@dataclass
class Config:
    apple_id: str = ""
    target_dir: str = ""
    interval_hours: int = 24
    folder_structure: str = "{:%Y/%m}"
    include_videos: bool = True
    include_live_videos: bool = True
    quick_scan: bool = True
    adp: bool = False
    autostart: bool = False
    notify_new_files: bool = True
    icloudpd_path: str = ""

    @classmethod
    def load(cls) -> "Config":
        path = app_data_dir() / "einstellungen.json"
        cfg = cls()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                names = {f.name for f in fields(cls)}
                for key, value in data.items():
                    if key in names:
                        setattr(cfg, key, value)
            except Exception as exc:  # beschädigte Datei → Standardwerte
                logging.getLogger(APP_ID).warning("Einstellungen nicht lesbar: %s", exc)
        return cfg

    def save(self) -> None:
        path = app_data_dir() / "einstellungen.json"
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")


@dataclass
class State:
    status: str = "not_configured"  # not_configured|idle|ok|error|needs_login|target_missing
    message: str = ""
    last_attempt: str = ""
    last_success: str = ""
    last_full_scan: str = ""
    last_new_files: int = 0
    total_new_files: int = 0
    next_run: str = ""
    history: list = field(default_factory=list)  # [{time, new, ok, msg}]

    @classmethod
    def load(cls) -> "State":
        path = app_data_dir() / "status.json"
        st = cls()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                names = {f.name for f in fields(cls)}
                for key, value in data.items():
                    if key in names:
                        setattr(st, key, value)
            except Exception:
                pass
        return st

    def save(self) -> None:
        self.history = self.history[-50:]
        path = app_data_dir() / "status.json"
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")


def parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def fmt_time(value: str | datetime | None) -> str:
    dt = parse_time(value) if isinstance(value, str) else value
    if not dt:
        return "–"
    today = datetime.now().date()
    if dt.date() == today:
        return f"heute, {dt:%H:%M}"
    if dt.date() == today - timedelta(days=1):
        return f"gestern, {dt:%H:%M}"
    if dt.date() == today + timedelta(days=1):
        return f"morgen, {dt:%H:%M}"
    return f"{dt:%d.%m.%Y, %H:%M}"


# --------------------------------------------------------------------------- Passwort


def password_get(apple_id: str) -> str | None:
    if not keyring or not apple_id:
        return None
    try:
        return keyring.get_password(KEYRING_SERVICE, apple_id)
    except Exception:
        return None


def password_set(apple_id: str, password: str) -> None:
    if not keyring:
        raise RuntimeError("Das Python-Paket 'keyring' fehlt.")
    keyring.set_password(KEYRING_SERVICE, apple_id, password)


def password_delete(apple_id: str) -> None:
    if keyring and apple_id:
        try:
            keyring.delete_password(KEYRING_SERVICE, apple_id)
        except Exception:
            pass


# --------------------------------------------------------------------------- Autostart


def set_autostart(enabled: bool) -> None:
    if not IS_WINDOWS:
        return
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --minimized'
            else:
                pyw = Path(sys.executable).with_name("pythonw.exe")
                exe = pyw if pyw.exists() else Path(sys.executable)
                cmd = f'"{exe}" "{Path(__file__).resolve()}" --minimized'
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, APP_ID)
            except FileNotFoundError:
                pass


# --------------------------------------------------------------------------- Icon


def make_icon(color: str = COLORS["blue"], size: int = 64) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64.0
    cloud = QPainterPath()
    cloud.addEllipse(6 * s, 22 * s, 24 * s, 24 * s)
    cloud.addEllipse(18 * s, 10 * s, 30 * s, 30 * s)
    cloud.addEllipse(36 * s, 22 * s, 24 * s, 24 * s)
    cloud.addRoundedRect(14 * s, 30 * s, 38 * s, 16 * s, 6 * s, 6 * s)
    cloud = cloud.simplified()
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawPath(cloud)
    # Pfeil nach unten
    pen = QPen(QColor("white"), 5 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.drawLine(int(33 * s), int(20 * s), int(33 * s), int(38 * s))
    p.drawLine(int(25 * s), int(31 * s), int(33 * s), int(39 * s))
    p.drawLine(int(41 * s), int(31 * s), int(33 * s), int(39 * s))
    # Ablage
    p.setPen(QPen(QColor(color).darker(130), 5 * s, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(int(14 * s), int(56 * s), int(52 * s), int(56 * s))
    p.end()
    return QIcon(pm)


# --------------------------------------------------------------------------- icloudpd-Aufruf

PROMPT_RE = re.compile(r"^Please .+:\s*(\[[^\]]*\]:\s*)?$")
DEVICE_RE = re.compile(r"^\s{2}([a-z0-9]):\s+(.+)$")
DOWNLOADED_RE = re.compile(r"\bINFO\s+Downloaded\s")
NEEDS_MFA_RE = re.compile(r"(Two-factor|Two-step) authentication is required", re.I)
NO_SESSION_RE = re.compile(r"Cannot log in as|no password was provided", re.I)
WRONG_PW_RE = re.compile(r"-20101|Invalid email/password|password combination", re.I)
LEVEL_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+(DEBUG|INFO|WARNING|ERROR)\s+(.*)$")


def build_args(cfg: Config, mode: str, full_scan: bool = False) -> list[str]:
    """mode: 'sync' (Download) oder 'login' (nur Anmeldung)."""
    args = [
        "--password-provider", "keyring",
        "--mfa-provider", "console",
        "--log-level", "info",
        "--no-progress-bar",
        "--directory", cfg.target_dir or str(app_data_dir() / "leer"),
        "--cookie-directory", str(cookie_dir()),
        "--folder-structure", cfg.folder_structure,
    ]
    if cfg.adp:
        args.append("--adp-web-access")
    if mode == "login":
        args.append("--auth-only")
    else:
        if not cfg.include_videos:
            args.append("--skip-videos")
        if not cfg.include_live_videos:
            args.append("--skip-live-photos")
        if cfg.quick_scan and not full_scan:
            args += ["--until-found", str(QUICK_SCAN_UNTIL_FOUND)]
    # Bewusst NIE: --auto-delete, --delete-after-download, --keep-icloud-recent-days
    args += ["--username", cfg.apple_id]
    return args


class IcloudpdRunner(QObject):
    """Startet icloudpd, liest die Ausgabe live und erkennt Abfragen."""

    line = Signal(str)
    prompt = Signal(str, list)        # Abfragetext, [(Buchstabe, Telefonnummer)]
    done = Signal(int, dict)          # Exit-Code, Infos

    def __init__(self, exe: str, args: list[str], interactive: bool, parent=None):
        super().__init__(parent)
        self.exe = exe
        self.args = args
        self.interactive = interactive
        self.proc: QProcess | None = None
        self.buffer = ""
        self.devices: list[tuple[str, str]] = []
        self.info = {
            "downloaded": 0,
            "needs_login": False,
            "wrong_password": False,
            "auth_ok": False,
            "cancelled": False,
            "errors": [],
            "all_done": False,
        }
        self._killed = False
        self._finished = False

    # -- Steuerung
    def start(self) -> None:
        self.proc = QProcess(self)
        self.proc.setProgram(self.exe)
        self.proc.setArguments(self.args)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._on_output)
        self.proc.finished.connect(self._on_finished)
        self.proc.errorOccurred.connect(self._on_error)
        self.proc.start()
        if not self.interactive:
            # Kein Eingabekanal → icloudpd kann im Hintergrund nie hängen bleiben.
            self.proc.closeWriteChannel()

    def send(self, text: str) -> None:
        if self.proc and self.proc.state() == QProcess.Running:
            self.line.emit(f"> {'*' * len(text) if text.isdigit() else text}")
            self.proc.write((text + "\n").encode("utf-8"))

    def is_running(self) -> bool:
        return bool(self.proc) and self.proc.state() != QProcess.NotRunning

    def cancel(self) -> None:
        self.info["cancelled"] = True
        self._kill()

    def _kill(self) -> None:
        if not self.proc or self.proc.state() == QProcess.NotRunning:
            return
        self._killed = True
        pid = self.proc.processId()
        if IS_WINDOWS and pid:
            # icloudpd.exe startet einen Kindprozess → ganzen Prozessbaum beenden
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=10,
                )
            except Exception:
                pass
        self.proc.kill()

    # -- Ausgabe auswerten
    def _on_output(self) -> None:
        raw = bytes(self.proc.readAllStandardOutput())
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        self.buffer += text
        *lines, self.buffer = self.buffer.split("\n")
        for ln in lines:
            self._handle_line(ln)
        partial = self.buffer.strip()
        if partial and PROMPT_RE.match(partial):
            self.buffer = ""
            self.line.emit(partial)
            if self.interactive:
                self.prompt.emit(partial, list(self.devices))
            else:
                self.info["needs_login"] = True
                self._kill()

    def _handle_line(self, ln: str) -> None:
        if not ln.strip():
            return
        self.line.emit(ln)
        m = DEVICE_RE.match(ln)
        if m:
            self.devices.append((m.group(1), m.group(2).strip()))
            return
        if DOWNLOADED_RE.search(ln):
            self.info["downloaded"] += 1
        if "have been downloaded" in ln:
            self.info["all_done"] = True
        if "Authentication completed successfully" in ln or "you're all set up" in ln:
            self.info["auth_ok"] = True
        if NEEDS_MFA_RE.search(ln):
            self.info["needs_login"] = True
            if not self.interactive:
                # Sofort abbrechen, damit nicht bei jedem Lauf ein Code ans iPhone geht.
                self._kill()
        if NO_SESSION_RE.search(ln):
            self.info["needs_login"] = True
        if WRONG_PW_RE.search(ln):
            self.info["wrong_password"] = True
            self.info["needs_login"] = True
        lm = LEVEL_RE.match(ln)
        if lm and lm.group(1) == "ERROR":
            self.info["errors"].append(lm.group(2))
        elif ln.startswith(("Traceback", "Failed to verify", "Invalid code")) or "Exception" in ln:
            self.info["errors"].append(ln.strip())

    def _on_finished(self, code: int, _status) -> None:
        if self._finished:
            return
        self._finished = True
        if self.buffer.strip():
            self._handle_line(self.buffer)
            self.buffer = ""
        self.done.emit(code if not self._killed else -2, self.info)

    def _on_error(self, error) -> None:
        if error == QProcess.FailedToStart and not self._finished:
            self._finished = True
            self.info["errors"].append(
                f"icloudpd konnte nicht gestartet werden ({self.exe}). "
                "Pfad in den Einstellungen prüfen."
            )
            self.done.emit(-1, self.info)


# --------------------------------------------------------------------------- icloudpd laden


class IcloudpdDownloader(QObject):
    progress = Signal(int, int)  # bytes, total
    finished = Signal(bool, str)  # ok, Pfad oder Fehlermeldung

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            req = urllib.request.Request(GITHUB_LATEST, headers={"User-Agent": APP_ID})
            with urllib.request.urlopen(req, timeout=30) as resp:
                release = json.loads(resp.read().decode("utf-8"))
            asset = next(
                (
                    a
                    for a in release.get("assets", [])
                    if re.fullmatch(r"icloudpd-.+-windows-amd64\.exe", a.get("name", ""))
                ),
                None,
            )
            if not asset:
                raise RuntimeError("In der aktuellen Version wurde keine Windows-Datei gefunden.")
            dest = bin_dir() / "icloudpd.exe"
            tmp = dest.with_suffix(".part")
            req = urllib.request.Request(
                asset["browser_download_url"], headers={"User-Agent": APP_ID}
            )
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or asset.get("size") or 0)
                done = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    self.progress.emit(done, total)
            os.replace(tmp, dest)
            self.finished.emit(True, str(dest))
        except Exception as exc:
            self.finished.emit(False, str(exc))


# --------------------------------------------------------------------------- Anmeldedialog


class LoginDialog(QDialog):
    def __init__(self, cfg: Config, exe: str, log_fn, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.exe = exe
        self.log_fn = log_fn
        self.runner: IcloudpdRunner | None = None
        self.success = False
        self.setWindowTitle("Bei iCloud anmelden")
        self.setWindowIcon(make_icon())
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        intro = QLabel(
            "Melde dich mit deiner Apple-ID an. Das Passwort wird sicher in der "
            "Windows-Anmeldeinformationsverwaltung gespeichert, damit die Sicherung "
            "später ohne dich laufen kann."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        form = QFormLayout()
        self.ed_id = QLineEdit(cfg.apple_id)
        self.ed_id.setPlaceholderText("name@icloud.com")
        self.ed_pw = QLineEdit()
        self.ed_pw.setEchoMode(QLineEdit.Password)
        if password_get(cfg.apple_id):
            self.ed_pw.setPlaceholderText("gespeichert – leer lassen zum Weiterverwenden")
        form.addRow("Apple-ID:", self.ed_id)
        form.addRow("Passwort:", self.ed_pw)
        lay.addLayout(form)

        self.btn_login = QPushButton("Anmelden")
        self.btn_login.setDefault(True)
        self.btn_login.clicked.connect(self.start_login)
        lay.addWidget(self.btn_login)

        # Bereich für den Bestätigungscode
        self.code_box = QGroupBox("Bestätigungscode")
        cl = QVBoxLayout(self.code_box)
        self.lb_prompt = QLabel()
        self.lb_prompt.setWordWrap(True)
        cl.addWidget(self.lb_prompt)
        row = QHBoxLayout()
        self.ed_code = QLineEdit()
        self.ed_code.setPlaceholderText("6-stelliger Code")
        self.ed_code.setMaxLength(6)
        f = QFont()
        f.setPointSize(13)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        self.ed_code.setFont(f)
        self.ed_code.setMinimumHeight(34)
        self.ed_code.returnPressed.connect(self.send_code)
        self.btn_code = QPushButton("Bestätigen")
        self.btn_code.clicked.connect(self.send_code)
        row.addWidget(self.ed_code, 1)
        row.addWidget(self.btn_code)
        cl.addLayout(row)
        self.sms_row = QWidget()
        sl = QHBoxLayout(self.sms_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(QLabel("Kein Code? Per SMS an:"))
        self.cb_devices = QComboBox()
        sl.addWidget(self.cb_devices, 1)
        self.btn_sms = QPushButton("SMS senden")
        self.btn_sms.clicked.connect(self.send_sms)
        sl.addWidget(self.btn_sms)
        cl.addWidget(self.sms_row)
        self.code_box.hide()
        lay.addWidget(self.code_box)

        self.lb_status = QLabel()
        self.lb_status.setWordWrap(True)
        lay.addWidget(self.lb_status)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(120)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 9pt;")
        self.log_view.hide()
        self.btn_details = QPushButton("Details anzeigen")
        self.btn_details.setFlat(True)
        self.btn_details.clicked.connect(
            lambda: self.log_view.setVisible(not self.log_view.isVisible())
        )
        lay.addWidget(self.btn_details, 0, Qt.AlignLeft)
        lay.addWidget(self.log_view)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.btn_close = QPushButton("Abbrechen")
        self.btn_close.clicked.connect(self.reject)
        bottom.addWidget(self.btn_close)
        lay.addLayout(bottom)

    def set_status(self, text: str, color: str = "") -> None:
        self.lb_status.setText(text)
        self.lb_status.setStyleSheet(f"color: {color};" if color else "")

    def start_login(self) -> None:
        apple_id = self.ed_id.text().strip()
        pw = self.ed_pw.text()
        if "@" not in apple_id:
            self.set_status("Bitte eine gültige Apple-ID (E-Mail-Adresse) eingeben.", COLORS["red"])
            return
        if not pw and not password_get(apple_id):
            self.set_status("Bitte das Passwort eingeben.", COLORS["red"])
            return
        if not self.exe:
            self.set_status("icloudpd wurde nicht gefunden – siehe Einstellungen.", COLORS["red"])
            return
        try:
            if pw:
                password_set(apple_id, pw)
        except Exception as exc:
            self.set_status(f"Passwort konnte nicht gespeichert werden: {exc}", COLORS["red"])
            return
        self.cfg.apple_id = apple_id
        self.cfg.save()
        self.ed_id.setEnabled(False)
        self.ed_pw.setEnabled(False)
        self.btn_login.setEnabled(False)
        self.set_status("Verbinde mit iCloud …")
        self.log_view.clear()
        self.runner = IcloudpdRunner(self.exe, build_args(self.cfg, "login"), True, self)
        self.runner.line.connect(self._on_line)
        self.runner.prompt.connect(self._on_prompt)
        self.runner.done.connect(self._on_done)
        self.runner.start()

    def _on_line(self, ln: str) -> None:
        self.log_view.appendPlainText(ln)
        self.log_fn(ln)
        if "Invalid code" in ln or "Invalid index" in ln:
            self.set_status("Ungültige Eingabe – bitte erneut versuchen.", COLORS["red"])
        if "security key" in ln.lower():
            self.set_status(
                "Dein Konto verwendet Sicherheitsschlüssel: Schlüssel einstecken und berühren.",
                COLORS["amber"],
            )
        if "consent" in ln.lower() or "approve" in ln.lower():
            self.set_status(
                "Bitte auf deinem iPhone/iPad die Anfrage für den Webzugriff bestätigen.",
                COLORS["amber"],
            )

    def _on_prompt(self, text: str, devices: list) -> None:
        low = text.lower()
        self.code_box.show()
        self.ed_code.clear()
        self.ed_code.setEnabled(True)
        self.btn_code.setEnabled(True)
        self.ed_code.setFocus()
        self.cb_devices.clear()
        for letter, number in devices:
            self.cb_devices.addItem(number, letter)
        self.sms_row.setVisible("device index" in low and bool(devices))
        if "over sms" in low:
            self.lb_prompt.setText("Gib den 6-stelligen Code aus der SMS ein.")
        elif "two-factor" in low:
            self.lb_prompt.setText(
                "Apple hat einen Code an deine Geräte geschickt. Tippe auf dem iPhone "
                "auf „Erlauben“ und gib den angezeigten 6-stelligen Code hier ein."
            )
        elif "choose an option" in low:
            self.lb_prompt.setText("Wähle das Gerät für den Code (Nummer eingeben, meist 0).")
            self.ed_code.setPlaceholderText("0")
        else:
            self.lb_prompt.setText(f"icloudpd fragt: {text}")
        self.set_status("Warte auf Code …")
        self.adjustSize()

    def send_code(self) -> None:
        code = self.ed_code.text().strip()
        if not code:
            return
        if self.runner:
            self.runner.send(code)
        self.ed_code.setEnabled(False)
        self.btn_code.setEnabled(False)
        self.set_status("Prüfe Code …")

    def send_sms(self) -> None:
        letter = self.cb_devices.currentData()
        if letter and self.runner:
            self.runner.send(letter)
            self.set_status("SMS wird gesendet …")

    def _on_done(self, code: int, info: dict) -> None:
        self.code_box.hide()
        if code == 0 and (info["auth_ok"] or not info["errors"]):
            self.success = True
            self.set_status("✔ Angemeldet! Die Sicherung läuft ab jetzt automatisch.", COLORS["green"])
            self.btn_close.setText("Fertig")
            self.btn_close.clicked.disconnect()
            self.btn_close.clicked.connect(self.accept)
            return
        if info["wrong_password"]:
            msg = "Apple-ID oder Passwort falsch."
        elif info["errors"]:
            msg = "Anmeldung fehlgeschlagen: " + info["errors"][-1][:300]
        else:
            msg = f"Anmeldung fehlgeschlagen (Code {code})."
        self.set_status(msg, COLORS["red"])
        self.log_view.show()
        self.ed_id.setEnabled(True)
        self.ed_pw.setEnabled(True)
        self.btn_login.setEnabled(True)
        self.btn_login.setText("Erneut versuchen")

    def reject(self) -> None:
        if self.runner and self.runner.is_running():
            self.runner.cancel()
        super().reject()


# --------------------------------------------------------------------------- Hauptfenster


class MainWindow(QMainWindow):
    def __init__(self, start_minimized: bool):
        super().__init__()
        self.cfg = Config.load()
        self.state = State.load()
        self.runner: IcloudpdRunner | None = None
        self.run_is_full = False
        self.quitting = False
        self.logger = self._setup_logger()

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(680, 620)
        self._build_ui()
        self._build_tray()

        if not self.is_configured():
            self.state.status = "not_configured"
        elif self.state.status in ("not_configured", ""):
            self.state.status = "idle"
        self._schedule_after_startup()
        self.refresh()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(30_000)
        QTimer.singleShot(1500, self.check_icloudpd_version)

        if not start_minimized or not self.is_configured() or not self.tray_ok:
            self.show()
            if not self.is_configured():
                self.tabs.setCurrentIndex(1)
        if self.state.status == "needs_login" and self.tray_ok:
            QTimer.singleShot(3000, lambda: self.notify(
                "Anmeldung nötig", "Bitte neu bei iCloud anmelden, damit die Sicherung weiterläuft.",
                QSystemTrayIcon.Warning))

    # ----- Logging
    def _setup_logger(self) -> logging.Logger:
        logger = logging.getLogger(APP_ID)
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            fh = RotatingFileHandler(
                app_data_dir() / "protokoll.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            fh.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
            logger.addHandler(fh)
        return logger

    def log(self, text: str) -> None:
        self.logger.info(text)
        self.log_view.appendPlainText(text)

    # ----- UI
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)

        # Statuskarte
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("#card { border: 1px solid palette(mid); border-radius: 8px; }")
        cl = QHBoxLayout(card)
        self.lb_icon = QLabel()
        self.lb_icon.setFixedSize(56, 56)
        cl.addWidget(self.lb_icon, 0, Qt.AlignTop)
        info = QVBoxLayout()
        self.lb_status = QLabel()
        f = self.lb_status.font()
        f.setPointSize(f.pointSize() + 4)
        f.setBold(True)
        self.lb_status.setFont(f)
        self.lb_message = QLabel()
        self.lb_message.setWordWrap(True)
        self.lb_details = QLabel()
        self.lb_details.setTextFormat(Qt.RichText)
        info.addWidget(self.lb_status)
        info.addWidget(self.lb_message)
        info.addWidget(self.lb_details)
        cl.addLayout(info, 1)
        root.addWidget(card)

        # Knöpfe
        btns = QHBoxLayout()
        self.btn_run = QPushButton("Jetzt sichern")
        self.btn_run.clicked.connect(lambda: self.start_backup(manual=True))
        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.clicked.connect(self.cancel_backup)
        self.btn_login = QPushButton("Anmelden …")
        self.btn_login.clicked.connect(self.open_login)
        self.btn_folder = QPushButton("Zielordner öffnen")
        self.btn_folder.clicked.connect(self.open_target)
        for b in (self.btn_run, self.btn_cancel, self.btn_login, self.btn_folder):
            btns.addWidget(b)
        btns.addStretch(1)
        root.addLayout(btns)

        # Tabs
        self.tabs = QTabWidget()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 9pt;")
        log_tab = QWidget()
        ll = QVBoxLayout(log_tab)
        ll.addWidget(self.log_view)
        lrow = QHBoxLayout()
        lrow.addStretch(1)
        b_logfile = QPushButton("Protokolldatei öffnen")
        b_logfile.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir())))
        )
        lrow.addWidget(b_logfile)
        ll.addLayout(lrow)
        self.tabs.addTab(log_tab, "Protokoll")
        self.tabs.addTab(self._build_settings(), "Einstellungen")
        root.addWidget(self.tabs, 1)

        self.setCentralWidget(central)

    def _build_settings(self) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(w)
        form = QFormLayout(w)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self.ed_apple = QLineEdit(self.cfg.apple_id)
        self.ed_apple.setPlaceholderText("name@icloud.com")
        self.ed_apple.editingFinished.connect(self._save_settings)
        form.addRow("Apple-ID:", self.ed_apple)

        row = QHBoxLayout()
        self.ed_target = QLineEdit(self.cfg.target_dir)
        self.ed_target.setPlaceholderText(r"z. B. D:\Fotos\iCloud")
        self.ed_target.editingFinished.connect(self._save_settings)
        b = QPushButton("Durchsuchen …")
        b.clicked.connect(self._pick_target)
        row.addWidget(self.ed_target, 1)
        row.addWidget(b)
        form.addRow("Zielordner:", row)

        self.cb_interval = QComboBox()
        for label, hours in INTERVALS:
            self.cb_interval.addItem(label, hours)
        idx = self.cb_interval.findData(self.cfg.interval_hours)
        self.cb_interval.setCurrentIndex(idx if idx >= 0 else 3)
        self.cb_interval.currentIndexChanged.connect(self._save_settings)
        form.addRow("Sichern:", self.cb_interval)

        self.cb_struct = QComboBox()
        for label, value in FOLDER_STRUCTURES:
            self.cb_struct.addItem(label, value)
        idx = self.cb_struct.findData(self.cfg.folder_structure)
        self.cb_struct.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_struct.currentIndexChanged.connect(self._save_settings)
        form.addRow("Ordnerstruktur:", self.cb_struct)

        self.ch_videos = QCheckBox("Videos mitsichern")
        self.ch_live = QCheckBox("Videoteil von Live Photos mitsichern")
        self.ch_quick = QCheckBox(
            f"Schnellsuche (stoppt nach {QUICK_SCAN_UNTIL_FOUND} bereits vorhandenen Dateien; "
            f"1× pro Woche vollständig)"
        )
        self.ch_adp = QCheckBox("Erweiterter Datenschutz (ADP) ist bei mir aktiv")
        self.ch_notify = QCheckBox("Benachrichtigen, wenn neue Fotos gesichert wurden")
        self.ch_autostart = QCheckBox("Mit Windows starten")
        self.ch_autostart.setEnabled(IS_WINDOWS)
        for ch, val in (
            (self.ch_videos, self.cfg.include_videos),
            (self.ch_live, self.cfg.include_live_videos),
            (self.ch_quick, self.cfg.quick_scan),
            (self.ch_adp, self.cfg.adp),
            (self.ch_notify, self.cfg.notify_new_files),
            (self.ch_autostart, self.cfg.autostart),
        ):
            ch.setChecked(bool(val))
            ch.toggled.connect(self._save_settings)
            form.addRow("", ch)

        row = QHBoxLayout()
        self.ed_exe = QLineEdit(self.cfg.icloudpd_path)
        self.ed_exe.setPlaceholderText("automatisch suchen")
        self.ed_exe.editingFinished.connect(self._save_settings)
        b1 = QPushButton("…")
        b1.setFixedWidth(32)
        b1.clicked.connect(self._pick_exe)
        self.btn_download = QPushButton("Herunterladen")
        self.btn_download.clicked.connect(self.download_icloudpd)
        self.btn_download.setEnabled(IS_WINDOWS)
        row.addWidget(self.ed_exe, 1)
        row.addWidget(b1)
        row.addWidget(self.btn_download)
        form.addRow("icloudpd:", row)
        self.lb_exe = QLabel()
        self.lb_exe.setWordWrap(True)
        form.addRow("", self.lb_exe)

        note = QLabel(
            "<small>Es wird nur heruntergeladen. Fotos werden nie gelöscht – weder in iCloud "
            "noch im Zielordner. Bereits vorhandene Dateien werden übersprungen.</small>"
        )
        note.setWordWrap(True)
        form.addRow(note)

        about = QLabel(
            f"<small>{APP_NAME} {APP_VERSION} · kostenlos &amp; Open Source (MIT) · "
            f"<a href='{PROJECT_URL}'>Projektseite</a> · "
            f"<a href='{DONATE_URL}'>♥ Unterstützen</a><br>"
            "Nicht mit Apple verbunden. iCloud ist eine Marke von Apple Inc.</small>"
        )
        about.setOpenExternalLinks(True)
        about.setWordWrap(True)
        form.addRow(about)
        return scroll

    def _build_tray(self) -> None:
        self.tray_ok = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray = QSystemTrayIcon(make_icon(), self)
        menu = QMenu()
        self.act_status = QAction("", self)
        self.act_status.setEnabled(False)
        menu.addAction(self.act_status)
        menu.addSeparator()
        self.act_run = menu.addAction("Jetzt sichern", lambda: self.start_backup(manual=True))
        self.act_full = menu.addAction(
            "Vollständiger Abgleich", lambda: self.start_backup(manual=True, full=True)
        )
        self.act_cancel = menu.addAction("Sicherung abbrechen", self.cancel_backup)
        menu.addSeparator()
        menu.addAction("Fenster öffnen", self.show_window)
        menu.addAction("Zielordner öffnen", self.open_target)
        menu.addAction("Anmelden …", self.open_login)
        menu.addSeparator()
        menu.addAction("♥ Projekt unterstützen", lambda: QDesktopServices.openUrl(QUrl(DONATE_URL)))
        menu.addAction("Beenden", self.quit_app)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        if self.tray_ok:
            self.tray.show()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def show_window(self) -> None:
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def notify(self, title: str, text: str, icon=QSystemTrayIcon.Information) -> None:
        if self.tray_ok:
            self.tray.showMessage(title, text, icon, 8000)

    # ----- Einstellungen
    def _pick_target(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Zielordner wählen", self.ed_target.text())
        if d:
            self.ed_target.setText(os.path.normpath(d))
            self._save_settings()

    def _pick_exe(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "icloudpd auswählen", "", "Programme (*.exe);;Alle Dateien (*)"
        )
        if f:
            self.ed_exe.setText(os.path.normpath(f))
            self._save_settings()
            self.check_icloudpd_version()

    def _save_settings(self) -> None:
        old_interval = self.cfg.interval_hours
        old_autostart = self.cfg.autostart
        old_id = self.cfg.apple_id
        self.cfg.apple_id = self.ed_apple.text().strip()
        self.cfg.target_dir = self.ed_target.text().strip()
        self.cfg.interval_hours = int(self.cb_interval.currentData())
        self.cfg.folder_structure = self.cb_struct.currentData()
        self.cfg.include_videos = self.ch_videos.isChecked()
        self.cfg.include_live_videos = self.ch_live.isChecked()
        self.cfg.quick_scan = self.ch_quick.isChecked()
        self.cfg.adp = self.ch_adp.isChecked()
        self.cfg.notify_new_files = self.ch_notify.isChecked()
        self.cfg.autostart = self.ch_autostart.isChecked()
        self.cfg.icloudpd_path = self.ed_exe.text().strip()
        self.cfg.save()
        if self.cfg.autostart != old_autostart:
            try:
                set_autostart(self.cfg.autostart)
            except Exception as exc:
                QMessageBox.warning(self, APP_NAME, f"Autostart konnte nicht gesetzt werden:\n{exc}")
        if self.cfg.interval_hours != old_interval:
            self._plan_next(from_time=parse_time(self.state.last_attempt))
        if self.cfg.apple_id != old_id and old_id:
            self.state.status = "needs_login"
            self.state.message = "Apple-ID geändert – bitte anmelden."
        if not self.is_configured():
            self.state.status = "not_configured"
        elif self.state.status == "not_configured":
            self.state.status = "needs_login" if not password_get(self.cfg.apple_id) else "idle"
            if not self.state.next_run:
                self._plan_next(minutes=STARTUP_GRACE_MIN)
        self.state.save()
        self.refresh()

    def is_configured(self) -> bool:
        return bool(self.cfg.apple_id and self.cfg.target_dir)

    def exe(self) -> str:
        return find_icloudpd(self.cfg.icloudpd_path)

    def check_icloudpd_version(self) -> None:
        exe = self.exe()
        if not exe:
            self.lb_exe.setText(
                "<span style='color:%s'>icloudpd nicht gefunden. Auf „Herunterladen“ klicken "
                "oder die Datei auswählen.</span>" % COLORS["red"]
            )
            return
        self.lb_exe.setText(f"Gefunden: {exe} – prüfe Version …")
        proc = QProcess(self)

        def done(*_):
            out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").strip()
            m = re.search(r"version:\s*([\w.]+)", out)
            if m:
                self.lb_exe.setText(f"<small>{exe}<br>Version {m.group(1)} ✔</small>")
            else:
                self.lb_exe.setText(
                    f"<span style='color:{COLORS['amber']}'>{exe} antwortet nicht wie erwartet.</span>"
                )
            proc.deleteLater()

        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.finished.connect(done)
        proc.errorOccurred.connect(
            lambda e: e == QProcess.FailedToStart
            and self.lb_exe.setText(f"<span style='color:{COLORS['red']}'>{exe} startet nicht.</span>")
        )
        proc.start(exe, ["--version"])

    def download_icloudpd(self) -> None:
        self.btn_download.setEnabled(False)
        dlg = QProgressDialog("Lade icloudpd von GitHub …", None, 0, 100, self)
        dlg.setWindowTitle(APP_NAME)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
        self._dl = IcloudpdDownloader()

        def prog(done, total):
            if total:
                dlg.setValue(int(done * 100 / total))

        def fin(ok, msg):
            dlg.close()
            self.btn_download.setEnabled(True)
            if ok:
                self.ed_exe.setText(msg)
                self._save_settings()
                self.log(f"icloudpd heruntergeladen: {msg}")
                self.check_icloudpd_version()
            else:
                QMessageBox.warning(
                    self,
                    APP_NAME,
                    f"Download fehlgeschlagen:\n{msg}\n\nAlternativ manuell von GitHub laden "
                    "(Releases → icloudpd-…-windows-amd64.exe) und hier auswählen.",
                )

        self._dl.progress.connect(prog)
        self._dl.finished.connect(fin)
        self._dl.start()

    # ----- Zeitplan
    def _plan_next(self, minutes: int | None = None, from_time: datetime | None = None) -> None:
        if minutes is not None:
            nxt = datetime.now() + timedelta(minutes=minutes)
        else:
            base = from_time or datetime.now()
            nxt = base + timedelta(hours=self.cfg.interval_hours)
            if nxt < datetime.now():
                nxt = datetime.now() + timedelta(minutes=STARTUP_GRACE_MIN)
        self.state.next_run = nxt.isoformat(timespec="seconds")
        self.state.save()

    def _schedule_after_startup(self) -> None:
        nxt = parse_time(self.state.next_run)
        if not nxt or nxt < datetime.now():
            self._plan_next(minutes=STARTUP_GRACE_MIN)

    def _tick(self) -> None:
        if self.runner or not self.is_configured():
            return
        if self.state.status in ("needs_login", "not_configured"):
            return
        nxt = parse_time(self.state.next_run)
        if nxt and datetime.now() >= nxt:
            self.start_backup(manual=False)
        else:
            self.refresh()

    # ----- Sicherung
    def start_backup(self, manual: bool, full: bool = False) -> None:
        if self.runner:
            if manual:
                self.show_window()
            return
        if not self.is_configured():
            self.show_window()
            self.tabs.setCurrentIndex(1)
            QMessageBox.information(self, APP_NAME, "Bitte zuerst Apple-ID und Zielordner eintragen.")
            return
        exe = self.exe()
        if not exe:
            self.set_status("error", "icloudpd nicht gefunden – siehe Einstellungen.")
            if manual:
                self.show_window()
                self.tabs.setCurrentIndex(1)
            return
        if self.state.status == "needs_login" or not password_get(self.cfg.apple_id):
            if manual:
                self.open_login()
            return
        target = Path(self.cfg.target_dir)
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".schreibtest"
            probe.write_text("ok")
            probe.unlink()
        except Exception:
            self.set_status(
                "target_missing", f"Zielordner nicht erreichbar: {target}  (Laufwerk angesteckt?)"
            )
            self._plan_next(minutes=RETRY_TARGET_MISSING_MIN)
            if manual:
                QMessageBox.warning(self, APP_NAME, f"Zielordner nicht erreichbar:\n{target}")
            return

        last_full = parse_time(self.state.last_full_scan)
        due_full = not last_full or datetime.now() - last_full > timedelta(days=FULL_SCAN_EVERY_DAYS)
        self.run_is_full = full or not self.cfg.quick_scan or due_full
        args = build_args(self.cfg, "sync", full_scan=self.run_is_full)
        self.log("")
        self.log(
            f"=== Sicherung gestartet {datetime.now():%d.%m.%Y %H:%M} "
            f"({'vollständig' if self.run_is_full else 'Schnellsuche'}, "
            f"{'manuell' if manual else 'automatisch'}) ==="
        )
        self.state.last_attempt = datetime.now().isoformat(timespec="seconds")
        self.runner = IcloudpdRunner(exe, args, interactive=False, parent=self)
        self.runner.line.connect(self._on_runner_line)
        self.runner.done.connect(self._on_runner_done)
        self.runner.start()
        self.refresh()

    def _on_runner_line(self, ln: str) -> None:
        self.log(ln)
        if self.runner and DOWNLOADED_RE.search(ln):
            self.refresh()

    def cancel_backup(self) -> None:
        if self.runner:
            self.log("Abbruch durch Benutzer …")
            self.runner.cancel()

    def _on_runner_done(self, code: int, info: dict) -> None:
        self.runner = None
        now = datetime.now()
        new = info["downloaded"]
        self.state.last_new_files = new
        self.state.total_new_files += new
        entry = {"time": now.isoformat(timespec="seconds"), "new": new, "ok": False, "msg": ""}

        if info["needs_login"]:
            self.set_status(
                "needs_login",
                "Apple verlangt eine neue Anmeldung (2FA abgelaufen). Bitte „Anmelden …“ klicken.",
            )
            self.notify(
                "Anmeldung nötig",
                "Die iCloud-Anmeldung ist abgelaufen. Klicke hier und melde dich neu an.",
                QSystemTrayIcon.Warning,
            )
            entry["msg"] = "Anmeldung nötig"
            self.log("=== Abgebrochen: neue Anmeldung erforderlich ===")
        elif info["cancelled"]:
            self.set_status("idle", "Sicherung abgebrochen.")
            self._plan_next()
            entry["msg"] = "abgebrochen"
            self.log("=== Abgebrochen ===")
        elif code == 0:
            entry["ok"] = True
            self.state.last_success = now.isoformat(timespec="seconds")
            if self.run_is_full:
                self.state.last_full_scan = self.state.last_success
            msg = f"{new} neue Datei(en) gesichert." if new else "Alles aktuell – keine neuen Fotos."
            self.set_status("ok", msg)
            self._plan_next(from_time=now)
            if new and self.cfg.notify_new_files:
                self.notify(APP_NAME, f"{new} neue Foto(s)/Video(s) gesichert.")
            self.log(f"=== Fertig: {msg} ===")
        else:
            err = info["errors"][-1] if info["errors"] else f"icloudpd beendet mit Code {code}"
            self.set_status("error", f"Fehler: {err[:240]}")
            self._plan_next(minutes=min(RETRY_AFTER_ERROR_MIN, self.cfg.interval_hours * 60))
            self.notify("Sicherung fehlgeschlagen", err[:200], QSystemTrayIcon.Critical)
            entry["msg"] = err[:200]
            self.log(f"=== Fehler (Code {code}) – neuer Versuch {fmt_time(self.state.next_run)} ===")
        self.state.history.append(entry)
        self.state.save()
        self.refresh()

    def set_status(self, status: str, message: str) -> None:
        self.state.status = status
        self.state.message = message
        self.state.save()
        self.refresh()

    # ----- Anmeldung
    def open_login(self) -> None:
        if self.runner:
            QMessageBox.information(self, APP_NAME, "Bitte warten, bis die laufende Sicherung fertig ist.")
            return
        exe = self.exe()
        if not exe:
            self.show_window()
            self.tabs.setCurrentIndex(1)
            QMessageBox.information(self, APP_NAME, "icloudpd fehlt noch – bitte zuerst herunterladen.")
            return
        self.cfg.apple_id = self.ed_apple.text().strip() or self.cfg.apple_id
        dlg = LoginDialog(self.cfg, exe, self.log, self)
        dlg.exec()
        self.ed_apple.setText(self.cfg.apple_id)
        if dlg.success:
            self.set_status("idle", "Angemeldet.")
            if not self.cfg.target_dir:
                self.state.status = "not_configured"
                self.show_window()
                self.tabs.setCurrentIndex(1)
                self.refresh()
                return
            if (
                QMessageBox.question(self, APP_NAME, "Angemeldet. Sicherung jetzt starten?")
                == QMessageBox.Yes
            ):
                self.start_backup(manual=True)
            else:
                self._plan_next(minutes=STARTUP_GRACE_MIN)
                self.refresh()

    def open_target(self) -> None:
        if self.cfg.target_dir and os.path.isdir(self.cfg.target_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.cfg.target_dir))

    # ----- Anzeige
    def refresh(self) -> None:
        st = self.state
        running = self.runner is not None
        if running:
            color, title = COLORS["blue"], "Sicherung läuft …"
            n = self.runner.info["downloaded"]
            message = f"{n} neue Datei(en) bisher" if n else "Suche nach neuen Fotos …"
        else:
            color, title = {
                "ok": (COLORS["green"], "Gesichert"),
                "idle": (COLORS["grey"], "Bereit"),
                "error": (COLORS["red"], "Fehler"),
                "needs_login": (COLORS["amber"], "Anmeldung nötig"),
                "target_missing": (COLORS["amber"], "Ziel nicht erreichbar"),
                "not_configured": (COLORS["grey"], "Noch nicht eingerichtet"),
            }.get(st.status, (COLORS["grey"], "Bereit"))
            message = st.message
            if st.status == "not_configured":
                message = "Apple-ID und Zielordner unter „Einstellungen“ eintragen, dann anmelden."
            elif st.status == "needs_login" and not message:
                message = "Bitte „Anmelden …“ klicken."
        icon = make_icon(color)
        self.lb_icon.setPixmap(icon.pixmap(56, 56))
        self.lb_status.setText(title)
        self.lb_status.setStyleSheet(f"color: {color};")
        self.lb_message.setText(message)
        paused = st.status in ("needs_login", "not_configured")
        nxt = "pausiert" if paused else ("läuft" if running else fmt_time(st.next_run))
        self.lb_details.setText(
            f"<small>Letzte erfolgreiche Sicherung: <b>{fmt_time(st.last_success)}</b><br>"
            f"Nächste Sicherung: <b>{nxt}</b><br>"
            f"Insgesamt von dieser App gesichert: <b>{st.total_new_files}</b> Datei(en)<br>"
            f"Ziel: {self.cfg.target_dir or '–'}</small>"
        )
        self.btn_run.setEnabled(not running)
        self.btn_cancel.setVisible(running)
        self.btn_login.setEnabled(not running)
        self.btn_login.setDefault(st.status == "needs_login")
        self.tray.setIcon(icon)
        tip = f"{APP_NAME}: {title}"
        if not running and st.last_success:
            tip += f"\nZuletzt: {fmt_time(st.last_success)}"
        self.tray.setToolTip(tip)
        self.act_status.setText(f"{title} – {message[:60]}" if message else title)
        self.act_run.setEnabled(not running)
        self.act_full.setEnabled(not running)
        self.act_cancel.setVisible(running)

    # ----- Fenster/Beenden
    def closeEvent(self, event) -> None:
        if self.quitting or not self.tray_ok:
            if not self.confirm_quit():
                event.ignore()
                return
            event.accept()
            QApplication.instance().quit()
            return
        event.ignore()
        self.hide()
        if not getattr(self, "_hint_shown", False):
            self._hint_shown = True
            self.notify(APP_NAME, "Läuft im Hintergrund weiter (Symbol unten rechts).")

    def confirm_quit(self) -> bool:
        if self.runner:
            ans = QMessageBox.question(
                self, APP_NAME, "Eine Sicherung läuft gerade. Wirklich beenden und abbrechen?"
            )
            if ans != QMessageBox.Yes:
                return False
            self.runner.cancel()
        return True

    def quit_app(self) -> None:
        if not self.confirm_quit():
            return
        self.quitting = True
        self.tray.hide()
        QApplication.instance().quit()


# --------------------------------------------------------------------------- Start


def main() -> int:
    if IS_WINDOWS:
        try:  # eigenes Taskleistensymbol statt Python-Symbol
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_icon())

    # Nur eine Instanz: zweiter Start holt das bestehende Fenster nach vorne.
    server_name = f"{APP_ID}-{os.environ.get('USERNAME') or os.environ.get('USER') or 'user'}"
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(500):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(500)
        return 0
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.listen(server_name)

    win = MainWindow(start_minimized="--minimized" in sys.argv)

    def on_connection():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(win.show_window)

    server.newConnection.connect(on_connection)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
