"""End-to-End-Test mit simuliertem icloudpd (Linux/macOS): python tests/test_app.py"""
import os, sys, time, tempfile, shutil
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import app
from PySide6.QtWidgets import QApplication, QMessageBox

class MemKeyring:
    d = {}
    def get_password(self, s, u): return self.d.get((s, u))
    def set_password(self, s, u, p): self.d[(s, u)] = p
    def delete_password(self, s, u): self.d.pop((s, u), None)
app.keyring = MemKeyring()
# Rückfrage "Sicherung jetzt starten?" automatisch mit Nein beantworten
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.warning = staticmethod(lambda *a, **k: None)

qapp = QApplication(sys.argv)
FAKE = os.path.join(HERE, "fake_icloudpd")
OUT = os.path.join(tmp, "shots"); os.makedirs(OUT, exist_ok=True)

def wait(cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents(); time.sleep(0.02)
        if cond(): return True
    raise AssertionError("Timeout")

def shot(w, name):
    qapp.processEvents(); w.grab().save(f"{OUT}/{name}.png")

w = app.MainWindow(start_minimized=False)
assert w.state.status == "not_configured", w.state.status
w.tabs.setCurrentIndex(1); shot(w, "1_einrichten")

target = os.path.join(tmp, "Fotos")
w.ed_apple.setText("daniel@example.com"); w.ed_target.setText(target); w.ed_exe.setText(FAKE)
w._save_settings()
assert w.state.status == "needs_login", w.state.status
print("OK  Einrichtung -> needs_login")

# Anmeldung mit SMS-Umweg
dlg = app.LoginDialog(w.cfg, w.exe(), w.log, w); dlg.show()
dlg.ed_pw.setText("geheim"); dlg.start_login()
assert app.password_get("daniel@example.com") == "geheim"
wait(lambda: dlg.code_box.isVisible())
assert dlg.sms_row.isVisible() and dlg.cb_devices.count() == 1, "SMS-Auswahl fehlt"
shot(dlg, "2_code")
dlg.send_sms()
wait(lambda: "SMS" in dlg.lb_prompt.text() and dlg.ed_code.isEnabled())
dlg.ed_code.setText("123456"); dlg.send_code()
wait(lambda: dlg.success)
shot(dlg, "3_angemeldet")
argv = open(os.path.join(app.cookie_dir(), "argv.txt")).read()
assert "--auth-only" in argv and "--password-provider keyring" in argv and "-p " not in argv
print("OK  Anmeldung mit 2FA (SMS) ; Argumente:", argv)
dlg.close(); w.set_status("idle", "Angemeldet.")

# 1. Sicherung (vollständig, da noch nie voll abgeglichen)
w.start_backup(manual=True)
wait(lambda: w.runner is None)
assert w.state.status == "ok" and w.state.last_new_files == 4, (w.state.status, w.state.message)
argv = open(os.path.join(app.cookie_dir(), "argv.txt")).read()
assert "--until-found" not in argv and "--auto-delete" not in argv and "--delete-after-download" not in argv
assert len(os.listdir(os.path.join(target, "2026", "11"))) == 4
print("OK  Sicherung 1:", w.state.message, "| nächste:", w.state.next_run)

# 2. Sicherung -> Schnellsuche
os.environ["FAKE_NEW"] = "2"
w.start_backup(manual=True); wait(lambda: w.runner is None)
argv = open(os.path.join(app.cookie_dir(), "argv.txt")).read()
assert "--until-found 100" in argv and w.state.last_new_files == 2 and w.state.total_new_files == 6
print("OK  Sicherung 2 (Schnellsuche):", w.state.message)
w.tabs.setCurrentIndex(0); shot(w, "4_gesichert")

# Netzwerkfehler
os.environ["FAKE_MODE"] = "neterror"; os.environ["FAKE_NEW"] = "0"
w.start_backup(manual=True); wait(lambda: w.runner is None)
assert w.state.status == "error", w.state.status
nxt = app.parse_time(w.state.next_run)
assert 55 <= (nxt - app.datetime.now()).total_seconds() / 60 <= 61
print("OK  Fehler -> Wiederholung in 60 min:", w.state.message)

# Abgelaufene 2FA im Hintergrund: muss sofort abbrechen, ohne zu hängen
os.environ["FAKE_MODE"] = ""
os.remove(os.path.join(app.cookie_dir(), "session_ok"))
t0 = time.time()
w.start_backup(manual=False); wait(lambda: w.runner is None, 10)
assert w.state.status == "needs_login", w.state.status
print(f"OK  2FA abgelaufen -> needs_login nach {time.time()-t0:.1f}s, Zeitplan pausiert")
nxt_before = w.state.next_run
w.state.next_run = app.datetime.now().isoformat(); w._tick(); qapp.processEvents()
assert w.runner is None, "darf im needs_login-Zustand nicht automatisch starten"
shot(w, "5_anmeldung_noetig")

# Falsches Passwort
open(os.path.join(app.cookie_dir(), "session_ok"), "w").close()
w.set_status("idle", "")
os.environ["FAKE_MODE"] = "wrongpw"
w.start_backup(manual=True); wait(lambda: w.runner is None)
assert w.state.status == "needs_login"
print("OK  Falsches Passwort -> needs_login")

# Abbrechen
os.environ["FAKE_MODE"] = ""; os.environ["FAKE_NEW"] = "40"
w.set_status("idle", "")
w.start_backup(manual=True)
wait(lambda: w.runner and w.runner.info["downloaded"] >= 2)
shot(w, "6_laeuft")
w.cancel_backup(); wait(lambda: w.runner is None, 10)
assert w.state.status == "idle" and "abgebrochen" in w.state.message
print("OK  Abbrechen:", w.state.message)

# Zielordner nicht erreichbar
w.ed_target.setText("/proc/gibtsnicht/x"); w._save_settings()
w.start_backup(manual=False)
assert w.state.status == "target_missing"
print("OK  Ziel fehlt ->", w.state.message)

# Neustart: Zustand bleibt erhalten
w2 = app.MainWindow(start_minimized=True)
assert w2.state.total_new_files == w.state.total_new_files
print("OK  Status überlebt Neustart; Verlauf:", len(w2.state.history), "Einträge")
print("ALLE TESTS BESTANDEN")
shutil.rmtree(tmp)
