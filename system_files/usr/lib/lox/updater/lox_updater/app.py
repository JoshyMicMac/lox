"""Lox Updater window: Proton & Wine, graphics drivers, system updates."""

from __future__ import annotations

import datetime
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
    QInputDialog,
    QHeaderView, QLabel, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import backend as b

APP_NAME = "Lox Updater"
NEWEST_GE = "GE-Proton"
NEWEST_UMU = "UMU-Proton"


# ------------------------------------------------------------------ workers --

class Worker(QObject):
    """Runs one function in a background thread and reports progress."""
    progress = pyqtSignal(str, float)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self) -> None:
        try:
            self.done.emit(self.fn(*self.args, self.progress.emit) if self._wants_progress() else self.fn(*self.args))
        except Exception as e:  # noqa: BLE001 - shown to the user
            traceback.print_exc()
            self.failed.emit(str(e) or e.__class__.__name__)

    def _wants_progress(self) -> bool:
        return getattr(self.fn, "wants_progress", False)


def with_progress(fn):
    fn.wants_progress = True
    return fn


def run_command(cmd: list[str], progress) -> int:
    """Run a (pkexec) command, streaming its output into the log."""
    progress("$ " + " ".join(cmd), -1)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert proc.stdout
    for line in proc.stdout:
        progress(line.rstrip(), -1)
    rc = proc.wait()
    if rc == 126 or rc == 127:
        raise RuntimeError("Not authorised (the password prompt was cancelled).")
    if rc != 0:
        raise RuntimeError(f"Command failed with exit code {rc}. See the log below.")
    return rc


run_command = with_progress(run_command)


class Page(QWidget):
    """Base page: a busy bar + log, and a helper to run work in the background."""

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.win = window

    def start(self, fn, *args, on_done=None, busy_text="Working…"):
        self.win.run_job(fn, *args, on_done=on_done, busy_text=busy_text)


def heading(text: str) -> QLabel:
    lab = QLabel(text)
    f = lab.font()
    f.setPointSizeF(f.pointSizeF() * 1.15)
    f.setBold(True)
    lab.setFont(f)
    return lab


def note(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def card(*widgets) -> QFrame:
    fr = QFrame()
    fr.setFrameShape(QFrame.Shape.StyledPanel)
    lay = QVBoxLayout(fr)
    for w in widgets:
        lay.addWidget(w)
    return fr


# --------------------------------------------------------------- Apps page --

class AppsPage(Page):
    """Installed Windows apps, like Windows' "Apps & features"."""

    def __init__(self, window):
        super().__init__(window)
        lay = QVBoxLayout(self)
        lay.addWidget(heading("Installed Windows apps"))
        lay.addWidget(note("Each Windows app has its own private Windows folder (a \"prefix\"). Uninstall runs the "
                           "app's own uninstaller. Remove completely also deletes its settings and saved data."))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["App", "Size", "Last used", "Runs with"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        lay.addWidget(self.table, 1)
        self.empty = note("No Windows apps yet. Double-click an .exe or installer in the file manager to add one.")
        lay.addWidget(self.empty)
        row = QHBoxLayout()
        self.btn_files = QPushButton(QIcon.fromTheme("folder-open"), "Open C: drive")
        self.btn_settings = QPushButton(QIcon.fromTheme("configure"), "App settings")
        self.btn_uninstall = QPushButton(QIcon.fromTheme("edit-delete"), "Uninstall…")
        self.btn_remove = QPushButton(QIcon.fromTheme("edit-delete-remove"), "Remove completely…")
        for btn in (self.btn_files, self.btn_settings, self.btn_uninstall, self.btn_remove):
            row.addWidget(btn)
        row.addStretch()
        lay.addLayout(row)
        self.btn_files.clicked.connect(self.open_files)
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_uninstall.clicked.connect(self.uninstall)
        self.btn_remove.clicked.connect(self.remove)
        self.apps: list[b.WinApp] = []
        self.sizes: list[int] = []
        self.update_buttons()

    def refresh(self):
        self.start(lambda: [(a, b.dir_size(a.path)) for a in b.list_apps()], on_done=self.show,
                   busy_text="Looking at installed Windows apps…")

    def show(self, rows):
        self.apps = [a for a, _ in rows]
        self.sizes = [s for _, s in rows]
        self.table.setRowCount(len(rows))
        for i, (a, size) in enumerate(rows):
            icon = QIcon(a.icon) if Path(a.icon).is_file() else QIcon.fromTheme(a.icon)
            used = datetime.datetime.fromtimestamp(a.last_used).strftime("%Y-%m-%d") if a.last_used else "–"
            cells = (a.title, b.human_size(size), used, "Proton" if a.runner == "proton" else "System Wine")
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setIcon(icon)
                    item.setToolTip(f"Prefix: {a.path}")
                self.table.setItem(i, col, item)
        self.empty.setVisible(not rows)
        self.table.setVisible(bool(rows))
        self.update_buttons()

    def current(self) -> b.WinApp | None:
        rows = {i.row() for i in self.table.selectedIndexes()}
        return self.apps[rows.pop()] if len(rows) == 1 else None

    def update_buttons(self):
        a = self.current()
        for btn in (self.btn_files, self.btn_settings, self.btn_uninstall, self.btn_remove):
            btn.setEnabled(a is not None)

    def open_files(self):
        if a := self.current():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(a.path / "drive_c")))

    def open_settings(self):
        if a := self.current():
            subprocess.Popen(["lox-run", "--prefix", a.key, "--settings", "--", str(a.path)])

    def uninstall(self):
        a = self.current()
        if not a:
            return
        progs = a.main_programs
        if not progs:
            if QMessageBox.question(self, APP_NAME, f"{a.title} has no uninstaller (it may be a portable app).\n\n"
                                    "Remove it completely instead?") == QMessageBox.StandardButton.Yes:
                self.remove()
            return
        prog = progs[0]
        if len(progs) > 1:
            name, ok = QInputDialog.getItem(self, APP_NAME, "Which program do you want to uninstall?",
                                            [p["DisplayName"] for p in progs], 0, False)
            if not ok:
                return
            prog = next(p for p in progs if p["DisplayName"] == name)
        cmd = b.uninstall_command(a, prog)
        # MSI packages uninstall without asking; other uninstallers show their own window.
        if "msiexec" in cmd and QMessageBox.question(self, APP_NAME, f"Uninstall {prog['DisplayName']}?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.start(run_command, cmd, on_done=lambda _: self.after_uninstall(a),
                   busy_text=f"Uninstalling {prog['DisplayName']}… (finish the uninstaller's window)")

    def after_uninstall(self, a: b.WinApp):
        self.refresh()
        left = [p for p in b.read_uninstall_entries(a.path) if not b.HIDDEN_PROGRAMS.match(p["DisplayName"])]
        if not left and QMessageBox.question(
                self, APP_NAME, f"{a.title} is uninstalled. Also delete its leftover folder "
                "(settings, saves, runtimes)?") == QMessageBox.StandardButton.Yes:
            self.start(b.remove_app, a, on_done=lambda _: self.refresh(), busy_text="Removing leftovers…")

    def remove(self):
        a = self.current()
        if not a:
            return
        size = self.sizes[self.apps.index(a)]
        if QMessageBox.warning(
                self, APP_NAME, f"Remove {a.title} completely?\n\nThis deletes its whole Windows folder "
                f"({b.human_size(size)}), including settings and saved games stored there, and its menu entries.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.start(b.remove_app, a, on_done=lambda _: self.refresh(), busy_text=f"Removing {a.title}…")


# ----------------------------------------------------------- Proton & Wine --

class ProtonPage(Page):
    def __init__(self, window):
        super().__init__(window)
        lay = QVBoxLayout(self)

        lay.addWidget(heading("Defaults for Windows programs"))
        form = QFormLayout()
        self.runner = QComboBox()
        self.runner.addItem("Proton (best for games; includes DXVK and VKD3D-Proton)", "proton")
        self.runner.addItem("System Wine (Fedora's Wine)", "wine")
        self.runner.activated.connect(self.save_runner)
        form.addRow("Runner:", self.runner)
        self.proton = QComboBox()
        self.proton.activated.connect(self.save_proton)
        form.addRow("Proton version:", self.proton)
        self.wine_version = QLabel()
        form.addRow("System Wine:", self.wine_version)
        lay.addLayout(form)
        lay.addWidget(note("Single apps can use something else: right-click the .exe → Windows app (Lox) → App settings."))

        lay.addWidget(heading("Installed Proton versions"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Version", "Size", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table, 1)

        self.update_status = note("")
        lay.addWidget(self.update_status)
        row = QHBoxLayout()
        self.btn_check = QPushButton(QIcon.fromTheme("view-refresh"), "Check for updates")
        self.btn_install_latest = QPushButton(QIcon.fromTheme("download"), "Install newest")
        self.btn_other = QPushButton(QIcon.fromTheme("list-add"), "Install another version…")
        self.btn_remove = QPushButton(QIcon.fromTheme("edit-delete"), "Remove selected")
        self.btn_clean = QPushButton(QIcon.fromTheme("edit-clear-all"), "Clean up old versions")
        for btn in (self.btn_check, self.btn_install_latest, self.btn_other, self.btn_remove, self.btn_clean):
            row.addWidget(btn)
        row.addStretch()
        lay.addLayout(row)
        self.btn_install_latest.setEnabled(False)

        self.btn_check.clicked.connect(self.check_updates)
        self.btn_install_latest.clicked.connect(self.install_latest)
        self.btn_other.clicked.connect(self.install_other)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clean.clicked.connect(self.cleanup)
        self.latest: b.Release | None = None
        self.builds: list[b.ProtonBuild] = []

    def refresh(self):
        conf = b.effective_config()
        self.runner.setCurrentIndex(max(0, self.runner.findData(conf.get("LOX_RUNNER", "proton"))))
        self.wine_version.setText(b.system_wine_version() + "  (updated with the system)")
        self.start(lambda: [(x, b.dir_size(x.path)) for x in b.installed_protons()],
                   on_done=self.show_builds, busy_text="Looking at installed Proton versions…")

    def show_builds(self, rows):
        self.builds = [x for x, _ in rows]
        current = b.effective_config().get("LOX_PROTON", NEWEST_GE)
        self.proton.clear()
        self.proton.addItem("Always the newest GE-Proton (recommended)", NEWEST_GE)
        self.proton.addItem("Always the newest Valve Proton (UMU-Proton)", NEWEST_UMU)
        for x in self.builds:
            self.proton.addItem(f"Stay on {x.name}", x.name)
        idx = self.proton.findData(current)
        self.proton.setCurrentIndex(idx if idx >= 0 else 0)

        self.table.setRowCount(len(rows))
        freeable = 0
        for i, (x, size) in enumerate(rows):
            status = []
            if x.newest_of_kind:
                status.append("newest")
            if x.pinned_by:
                status.append("used by: " + ", ".join(x.pinned_by))
            if x.running:
                status.append("running now")
            if x.removable and x.kind != "other":
                status.append("old – can be removed")
                freeable += size
            for col, text in enumerate((x.name, b.human_size(size), ", ".join(status))):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, i)
                self.table.setItem(i, col, item)
        self.btn_clean.setText(f"Clean up old versions ({b.human_size(freeable)})" if freeable else "Clean up old versions")
        self.btn_clean.setEnabled(freeable > 0)

    def save_runner(self):
        b.set_user_setting("LOX_RUNNER", self.runner.currentData())
        self.win.log(f"Default runner: {self.runner.currentData()}")

    def save_proton(self):
        b.set_user_setting("LOX_PROTON", self.proton.currentData())
        self.win.log(f"Default Proton: {self.proton.currentData()}")
        self.refresh()

    def check_updates(self):
        self.start(b.latest_ge, on_done=self.show_latest, busy_text="Asking GitHub for the newest GE-Proton…")

    def show_latest(self, rel):
        self.latest = rel
        if not rel:
            self.update_status.setText("Couldn't read the newest GE-Proton release.")
            return
        if b.is_installed(rel):
            self.update_status.setText(f"✔ Up to date: {rel.tag} (released {rel.published}) is installed.")
            self.btn_install_latest.setEnabled(False)
        else:
            self.update_status.setText(f"New: {rel.tag} (released {rel.published}, {b.human_size(rel.tarball_size)} download).")
            self.btn_install_latest.setEnabled(True)
            self.btn_install_latest.setText(f"Install {rel.tag}")

    def install_latest(self):
        if self.latest:
            self.install(self.latest)

    def install(self, rel: b.Release):
        self.start(with_progress(b.install_release), rel, on_done=lambda _: (self.refresh(), self.check_updates()),
                   busy_text=f"Installing {rel.tag}…")

    def install_other(self):
        self.start(b.ge_releases, 20, on_done=self.pick_release, busy_text="Loading GE-Proton releases…")

    def pick_release(self, releases):
        dlg = QDialog(self)
        dlg.setWindowTitle("Install a GE-Proton version")
        lay = QVBoxLayout(dlg)
        lay.addWidget(note("Older versions are useful when a game broke with a newer one."))
        lst = QListWidget()
        for r in releases:
            lst.addItem(f"{r.tag}   ({r.published}){'   – installed' if b.is_installed(r) else ''}")
        lst.setCurrentRow(0)
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Install")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() and lst.currentRow() >= 0:
            self.install(releases[lst.currentRow()])

    def selected_builds(self) -> list[b.ProtonBuild]:
        rows = {i.row() for i in self.table.selectedIndexes()}
        return [self.builds[r] for r in sorted(rows)]

    def remove_selected(self):
        sel = self.selected_builds()
        if not sel:
            return
        blocked = [x.name for x in sel if not x.removable]
        if blocked:
            QMessageBox.information(self, APP_NAME, "These are in use and stay installed:\n" + "\n".join(blocked) +
                                    "\n\n(newest version, chosen as a default, or running)")
            sel = [x for x in sel if x.removable]
        if sel and self.confirm("Remove " + ", ".join(x.name for x in sel) + "?"):
            self.start(lambda: [b.remove_proton(x) for x in sel], on_done=lambda _: self.refresh(),
                       busy_text="Removing…")

    def cleanup(self):
        old = b.removable_old_versions()
        if old and self.confirm("Remove these old versions?\n\n" + "\n".join(x.name for x in old) +
                                "\n\nThe newest version, versions chosen in settings and running versions are kept."):
            self.start(lambda: [b.remove_proton(x) for x in old], on_done=lambda _: self.refresh(),
                       busy_text="Cleaning up…")

    def confirm(self, text: str) -> bool:
        return QMessageBox.question(self, APP_NAME, text) == QMessageBox.StandardButton.Yes


# ------------------------------------------------------------- Drivers page --

class DriversPage(Page):
    def __init__(self, window):
        super().__init__(window)
        lay = QVBoxLayout(self)
        lay.addWidget(heading("Graphics hardware"))
        self.gpu_list = note("")
        lay.addWidget(card(self.gpu_list))
        lay.addWidget(heading("Recommendation"))
        self.advice = note("")
        self.details = note("")
        self.btn_switch = QPushButton(QIcon.fromTheme("system-software-update"), "")
        self.btn_switch.clicked.connect(self.switch)
        lay.addWidget(card(self.advice, self.details, self.btn_switch))
        lay.addWidget(note("Lox has three editions: lox (AMD and Intel graphics, plus older NVIDIA), lox-nvidia "
                           "(NVIDIA driver built in) and lox-deck (Steam Deck). Switching downloads the other edition and takes effect after a "
                           "restart. You can switch back the same way, or pick the previous version in the boot menu."))
        lay.addStretch()
        self.target = ""

    def refresh(self):
        self.start(lambda: (b.detect_gpus(), b.image_status()), on_done=self.show, busy_text="Detecting graphics…")

    def show(self, data):
        gpus, status = data
        self.status = status
        self.gpu_list.setText("\n".join(f"• {g.label}   –   driver in use: {g.driver}" for g in gpus)
                              or "No graphics card found.")
        adv = b.driver_advice(gpus, status.image_name)
        self.advice.setText(adv.summary)
        self.details.setText("\n\n".join(adv.details))
        self.details.setVisible(bool(adv.details))
        current = status.image_name or "unknown"
        if adv.recommended_image != current and current in b.EDITIONS:
            self.target = adv.recommended_image
            self.btn_switch.setText(f"Switch to {self.target} (needs a restart)")
            self.btn_switch.setVisible(True)
        else:
            self.target = ""
            self.btn_switch.setVisible(False)
            self.advice.setText(adv.summary + f"\n\n✔ You're already on the right edition ({current}).")

    def switch(self):
        if not self.target:
            return
        if QMessageBox.question(self, APP_NAME, f"Switch this PC to {self.target}?\n\nYour files and apps stay. "
                                "The download can take a while; the change applies after a restart.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.start(run_command, b.switch_command(self.status, self.target),
                   on_done=lambda _: self.win.offer_reboot(f"{self.target} is ready."), busy_text="Switching edition…")


# -------------------------------------------------------------- System page --

class SystemPage(Page):
    def __init__(self, window):
        super().__init__(window)
        lay = QVBoxLayout(self)
        lay.addWidget(heading("This system"))
        self.info = note("")
        lay.addWidget(card(self.info))
        self.frozen = note("")
        lay.addWidget(self.frozen)
        row = QHBoxLayout()
        self.btn_update = QPushButton(QIcon.fromTheme("system-software-update"), "Check for and install updates")
        self.btn_rollback = QPushButton(QIcon.fromTheme("edit-undo"), "Go back to the previous version")
        self.btn_reboot = QPushButton(QIcon.fromTheme("system-reboot"), "Restart now")
        for btn in (self.btn_update, self.btn_rollback, self.btn_reboot):
            row.addWidget(btn)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(note("Updates are downloaded in the background and applied at the next restart. The version "
                           "you're running now stays available, so you can always go back."))
        lay.addStretch()
        self.btn_update.clicked.connect(self.update_system)
        self.btn_rollback.clicked.connect(self.rollback)
        self.btn_reboot.clicked.connect(self.win.reboot)

    def refresh(self):
        self.start(b.image_status, on_done=self.show, busy_text="Reading system status…")

    def show(self, st: b.ImageStatus):
        lines = [f"Edition: {st.image_name or 'unknown'}", f"Version: {st.booted_version or 'unknown'}"]
        if st.staged_ref:
            lines.append("An update is downloaded and will be used after the next restart.")
        if st.error and not st.booted_ref:
            lines.append(st.error)
        self.info.setText("\n".join(lines))
        self.btn_rollback.setEnabled(st.rollback_available)
        self.btn_reboot.setVisible(bool(st.staged_ref))
        if st.frozen:
            self.frozen.setText("ⓘ The base system (Linux kernel, graphics drivers, KDE) is currently frozen by the "
                                "Lox maintainer. Updates still bring Lox changes, but not new kernels or drivers.")
        self.frozen.setVisible(st.frozen)

    def update_system(self):
        self.start(run_command, b.UPDATE_COMMAND, on_done=lambda _: self.start(
            b.image_status, on_done=self.after_update, busy_text="Reading system status…"),
            busy_text="Updating the system…")

    def after_update(self, st: b.ImageStatus):
        self.show(st)
        if st.staged_ref:
            self.win.offer_reboot("The update is ready.")
        else:
            QMessageBox.information(self, APP_NAME, "Lox is up to date.")

    def rollback(self):
        if QMessageBox.question(self, APP_NAME, "Go back to the previous system version at the next restart?") \
                == QMessageBox.StandardButton.Yes:
            self.start(run_command, b.ROLLBACK_COMMAND,
                       on_done=lambda _: self.win.offer_reboot("The previous version will be used after a restart."),
                       busy_text="Preparing rollback…")


# -------------------------------------------------------------- main window --

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("system-software-update"))
        self.resize(860, 640)
        central = QWidget()
        lay = QVBoxLayout(central)
        self.tabs = QTabWidget()
        self.pages = [AppsPage(self), ProtonPage(self), DriversPage(self), SystemPage(self)]
        for page, (title, icon) in zip(self.pages, (("Apps", "applications-other"), ("Proton && Wine", "wine"),
                                                    ("Graphics drivers", "video-display"), ("System", "computer"))):
            self.tabs.addTab(page, QIcon.fromTheme(icon), title)
        lay.addWidget(self.tabs, 1)
        self.busy_label = QLabel("")
        self.busy = QProgressBar()
        self.busy.setVisible(False)
        lay.addWidget(self.busy_label)
        lay.addWidget(self.busy)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setFont(QFont("monospace"))
        self.log_view.setFixedHeight(110)
        lay.addWidget(self.log_view)
        self.setCentralWidget(central)
        self.threads: list[tuple[QThread, Worker]] = []
        self.jobs = 0
        self.tabs.currentChanged.connect(lambda i: self.pages[i].refresh())
        self.pages[0].refresh()

    def log(self, text: str):
        self.log_view.appendPlainText(text)

    def run_job(self, fn, *args, on_done=None, busy_text="Working…"):
        thread, worker = QThread(), Worker(fn, *args)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.on_progress)
        worker.done.connect(lambda result: on_done(result) if on_done else None)
        worker.failed.connect(lambda msg: (self.log("Error: " + msg), QMessageBox.warning(self, APP_NAME, msg)))
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(lambda: self.job_finished(thread, worker))
        self.threads.append((thread, worker))
        self.jobs += 1
        self.busy_label.setText(busy_text)
        self.busy.setRange(0, 0)
        self.busy.setVisible(True)
        thread.start()

    def on_progress(self, msg: str, frac: float):
        if frac < 0:
            self.busy.setRange(0, 0)
            if msg.startswith("$") or not msg.endswith("…"):
                self.log(msg)
            else:
                self.busy_label.setText(msg)
        else:
            self.busy.setRange(0, 1000)
            self.busy.setValue(int(frac * 1000))
            self.busy_label.setText(msg)

    def job_finished(self, thread, worker):
        self.threads = [(t, w) for t, w in self.threads if t is not thread]
        self.jobs -= 1
        if self.jobs <= 0:
            self.busy.setVisible(False)
            self.busy_label.setText("")

    def offer_reboot(self, text: str):
        if QMessageBox.question(self, APP_NAME, text + "\n\nRestart now?") == QMessageBox.StandardButton.Yes:
            self.reboot()

    def reboot(self):
        subprocess.Popen(b.REBOOT_COMMAND)

    def closeEvent(self, ev):
        if self.jobs > 0 and QMessageBox.question(
                self, APP_NAME, "Something is still running (download or update). Quit anyway?") \
                != QMessageBox.StandardButton.Yes:
            ev.ignore()
            return
        ev.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("lox-updater")
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("lox-updater")
    win = MainWindow()
    if "--page" in sys.argv:
        name = sys.argv[sys.argv.index("--page") + 1]
        win.tabs.setCurrentIndex({"apps": 0, "proton": 1, "drivers": 2, "system": 3}.get(name, 0))
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
