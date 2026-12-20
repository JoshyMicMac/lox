"""Lox Performance: a window for the settings and a taskbar (tray) icon that applies them.

Only the tray process changes hardware settings. The window saves ~/.config/lox/performance.json,
and the tray notices the change and applies it. The tray also switches to a program's own
settings while that program runs, and back when it closes.
"""
from __future__ import annotations

import sys
import traceback
from dataclasses import asdict
from typing import Callable

from PyQt6.QtCore import QFileSystemWatcher, QObject, QRunnable, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QPushButton, QSlider, QSpinBox,
    QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import backend as b

APP_NAME = "Lox Performance"
TRAY_SOCKET = "lox-performance-tray"
ICONS = {"battery": "battery-profile-powersave", "balanced": "battery-profile-balanced",
         "max": "battery-profile-performance", "custom": "speedometer"}


def icon(mode: str) -> QIcon:
    return QIcon.fromTheme(ICONS.get(mode, "speedometer"), QIcon.fromTheme("speedometer"))


# --------------------------------------------------------- background work --

class _Signals(QObject):
    done = pyqtSignal(object)


class _Task(QRunnable):
    def __init__(self, fn: Callable, cb: Callable | None):
        super().__init__()
        self.fn, self.signals = fn, _Signals()
        if cb:
            self.signals.done.connect(cb)

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as e:  # noqa: BLE001 - reported, never crashes the tray
            traceback.print_exc()
            result = e
        self.signals.done.emit(result)


def in_background(fn: Callable, cb: Callable | None = None) -> None:
    task = _Task(fn, cb)
    in_background.keep.add(task.signals)  # keep the signal object alive until it fires
    task.signals.done.connect(lambda _=None, s=task.signals: in_background.keep.discard(s))
    QThreadPool.globalInstance().start(task)


in_background.keep = set()


# --------------------------------------------------------------------- tray --

class Tray(QObject):
    CHECK_MS = 3000      # look for programs with their own settings
    VERIFY_EVERY = 10    # checks; re-apply if something (resume, another tool) changed the power limit

    def __init__(self, bus: b.Bus):
        super().__init__()
        self.bus, self.cpu, self.caps = bus, b.Cpu(), b.Caps()
        self.cfg = b.Config.load()
        self.applied_key = None
        self.ticks = 0
        self.busy = False
        self.icon = QSystemTrayIcon(icon(self.cfg.mode))
        self.icon.setToolTip(APP_NAME)
        self.menu = QMenu()
        self.mode_actions = QActionGroup(self.menu)
        for key, label in b.MODES.items():
            a = QAction(label, self.menu, checkable=True)
            a.setData(key)
            a.triggered.connect(lambda _=False, k=key: self.set_mode(k))
            self.mode_actions.addAction(a)
            self.menu.addAction(a)
        self.menu.addSeparator()
        self.menu.addAction(QIcon.fromTheme("configure"), "Settings…", open_window)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.on_click)
        self.watcher = QFileSystemWatcher()
        self.watcher.directoryChanged.connect(self.config_changed)
        b.config_dir().mkdir(parents=True, exist_ok=True)
        self.watcher.addPath(str(b.config_dir()))
        self.timer = QTimer(self, interval=self.CHECK_MS, timeout=self.tick)
        in_background(lambda: (b.read_caps(self.bus, self.cpu), self._governor()), self.started)

    def _governor(self) -> str:
        try:
            return self.bus.get(b.SOM, b.SOM_IF + "CpuScaling1", "CpuScalingGovernor")
        except b.BusError:
            return ""

    def started(self, result) -> None:
        if isinstance(result, Exception):
            result = (b.Caps(errors=[str(result)]), "")
        self.caps, governor = result
        if not self.caps.supported:
            print("Lox Performance: this device has no power controls; the tray icon stays hidden.")
            QApplication.quit()
            return
        if not self.cfg.default_governor and governor and governor != "performance":
            self.cfg.default_governor = governor  # the boot default, so Balanced can restore it
            self.cfg.save()
        if self.cfg.charge_limit:
            in_background(lambda: b.set_charge_limit(self.bus, self.caps, self.cfg.charge_limit))
        self.icon.show()
        self.timer.start()
        self.tick()

    def on_click(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            open_window()

    def set_mode(self, mode: str) -> None:
        self.cfg = b.Config.load()
        self.cfg.mode = mode
        self.cfg.save()
        self.tick()

    def config_changed(self, _path=None) -> None:
        old_limit = self.cfg.charge_limit
        self.cfg = b.Config.load()
        if self.cfg.charge_limit != old_limit and self.caps.charge_limit:
            limit = self.cfg.charge_limit
            in_background(lambda: b.set_charge_limit(self.bus, self.caps, limit))
        self.tick()

    def tick(self) -> None:
        if self.busy or not self.caps.supported:
            return
        profile, mode, rule = b.wanted(self.cfg, self.caps, b.process_names())
        key = (mode, tuple(asdict(profile).items()), rule.name if rule else "", self.cfg.default_governor)
        self.ticks += 1
        if key == self.applied_key and self.ticks % self.VERIFY_EVERY:
            return
        if key == self.applied_key:  # periodic check: only re-apply if the power limit drifted
            want_tdp = self.caps.tdp_max if profile.tdp is None else profile.tdp
            self.busy = True
            in_background(lambda: b.read_live(self.bus, self.caps, self.cpu).tdp,
                          lambda tdp: self._verified(tdp, want_tdp, key, profile, mode, rule))
            return
        self._apply(key, profile, mode, rule)

    def _verified(self, tdp, want, key, profile, mode, rule) -> None:
        self.busy = False
        if isinstance(tdp, int) and tdp != want:
            self._apply(key, profile, mode, rule)

    def _apply(self, key, profile: b.Profile, mode: str, rule) -> None:
        self.busy = True
        governor = self.cfg.default_governor
        previous = self.applied_key
        in_background(lambda: b.apply(self.bus, self.caps, profile, governor, self.cpu),
                      lambda problems: self._applied(problems, key, profile, mode, rule, previous))

    def _applied(self, problems, key, profile, mode, rule, previous) -> None:
        self.busy = False
        self.applied_key = key
        b.write_active(mode, rule)
        label = b.MODES[mode] + (f" for {rule.name}" if rule else "")
        self.icon.setIcon(icon(mode))
        self.icon.setToolTip(f"{APP_NAME}: {label}\n{b.describe(profile, self.caps)}")
        for a in self.mode_actions.actions():
            a.setChecked(a.data() == self.cfg.mode)
        if isinstance(problems, Exception):
            problems = [str(problems)]
        if problems:
            self.icon.showMessage(APP_NAME, "Some settings were not applied:\n" + "\n".join(problems[:3]),
                                  QSystemTrayIcon.MessageIcon.Warning, 8000)
        elif previous is not None and (rule or previous[2]) and previous[2] != key[2]:
            # a program with its own settings started or closed
            self.icon.showMessage(APP_NAME, label, icon(mode), 3000)


def open_window() -> None:
    import subprocess
    subprocess.Popen(["lox-performance"], start_new_session=True)


def run_tray() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("lox-performance")
    app.setQuitOnLastWindowClosed(False)
    probe = QLocalSocket()
    probe.connectToServer(TRAY_SOCKET)
    if probe.waitForConnected(300):
        return 0  # already running
    QLocalServer.removeServer(TRAY_SOCKET)
    server = QLocalServer()
    server.listen(TRAY_SOCKET)
    tray = Tray(b.Bus())  # noqa: F841 - lives as long as the app
    return app.exec()


def ensure_tray() -> None:
    probe = QLocalSocket()
    probe.connectToServer(TRAY_SOCKET)
    if not probe.waitForConnected(300):
        import subprocess
        subprocess.Popen(["lox-performance", "--tray"], start_new_session=True)


# ------------------------------------------------------------------- window --

class ProfileEditor(QWidget):
    """Sliders for one profile (the Custom mode, or a program's own settings)."""
    changed = pyqtSignal()

    def __init__(self, caps: b.Caps, profile: b.Profile):
        super().__init__()
        self.caps = caps
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)

        self.tdp = QSlider(Qt.Orientation.Horizontal, minimum=caps.tdp_min, maximum=caps.tdp_max)
        self.tdp_label = QLabel()
        row = QHBoxLayout()
        row.addWidget(self.tdp, 1)
        row.addWidget(self.tdp_label)
        form.addRow("Power limit:", row)

        self.gpu_auto = QCheckBox("Automatic")
        self.gpu = QSlider(Qt.Orientation.Horizontal, minimum=caps.gpu_min, maximum=caps.gpu_max,
                           singleStep=50, pageStep=100)
        self.gpu_label = QLabel()
        row = QHBoxLayout()
        row.addWidget(self.gpu_auto)
        row.addWidget(self.gpu, 1)
        row.addWidget(self.gpu_label)
        form.addRow("GPU clock:", row)

        self.smt = QCheckBox("SMT (two threads per core)")
        self.threads = QSpinBox(minimum=1, maximum=max(1, caps.cores), suffix=" threads")
        self.boost = QCheckBox("CPU boost")
        row = QHBoxLayout()
        row.addWidget(self.threads)
        row.addWidget(self.smt)
        row.addWidget(self.boost)
        row.addStretch(1)
        form.addRow("CPU:", row)
        self.threads.setEnabled(caps.cpu)
        self.smt.setEnabled(caps.smt)
        self.boost.setEnabled(caps.boost)

        self.governor = QComboBox()
        self.governor.addItem("Default", None)
        for g in caps.governors:
            self.governor.addItem(g, g)
        self.governor.setToolTip("How the CPU picks its speed. \"performance\" keeps it at full speed.")
        form.addRow("CPU governor:", self.governor)

        self.tdp.setEnabled(caps.tdp)
        self.gpu_auto.setEnabled(caps.gpu)
        self.set_profile(profile)
        self.tdp.valueChanged.connect(self._changed)
        self.gpu.valueChanged.connect(self._changed)
        self.gpu_auto.toggled.connect(self._changed)
        self.smt.toggled.connect(self._changed)
        self.threads.valueChanged.connect(self._changed)
        self.boost.toggled.connect(self._changed)
        self.governor.currentIndexChanged.connect(self._changed)

    def set_profile(self, p: b.Profile) -> None:
        for w in (self.tdp, self.gpu, self.gpu_auto, self.smt, self.threads, self.boost, self.governor):
            w.blockSignals(True)
        self.tdp.setValue(self.caps.tdp_max if p.tdp is None else p.tdp)
        self.gpu_auto.setChecked(p.gpu_mhz is None)
        self.gpu.setValue(p.gpu_mhz or self.caps.gpu_max)
        self.smt.setChecked(p.smt is not False)
        self.threads.setValue(p.cores or self.caps.cores)
        self.boost.setChecked(p.boost is not False)
        i = self.governor.findData(p.governor)
        self.governor.setCurrentIndex(max(0, i))
        for w in (self.tdp, self.gpu, self.gpu_auto, self.smt, self.threads, self.boost, self.governor):
            w.blockSignals(False)
        self._labels()

    def profile(self) -> b.Profile:
        limit = self.caps.cores if self.smt.isChecked() else max(1, self.caps.cores // 2)
        threads = self.threads.value()
        return b.Profile(
            tdp=None if self.tdp.value() == self.caps.tdp_max else self.tdp.value(),
            gpu_mhz=None if self.gpu_auto.isChecked() else self.gpu.value() // 50 * 50,
            governor=self.governor.currentData(),
            boost=None if self.boost.isChecked() else False,
            smt=None if self.smt.isChecked() else False,
            cores=None if threads >= limit else threads,
        )

    def _labels(self) -> None:
        self.tdp_label.setText(f"{self.tdp.value()} W")
        self.gpu.setEnabled(self.caps.gpu and not self.gpu_auto.isChecked())
        self.gpu_label.setText("" if self.gpu_auto.isChecked() else f"{self.gpu.value() // 50 * 50} MHz")
        limit = self.caps.cores if self.smt.isChecked() else max(1, self.caps.cores // 2)
        self.threads.setMaximum(max(1, limit))

    def _changed(self, *_):
        self._labels()
        self.changed.emit()


class RuleDialog(QDialog):
    def __init__(self, parent, caps: b.Caps, rule: b.AppRule | None, running: list[str]):
        super().__init__(parent)
        self.setWindowTitle("Program settings")
        form = QFormLayout(self)
        self.match = QComboBox(editable=True)
        self.match.addItems(running)
        self.match.setCurrentText(rule.match if rule else "")
        self.match.lineEdit().setPlaceholderText("e.g. rpcs3, dolphin-emu, game.exe")
        form.addRow("Program:", self.match)
        form.addRow("", QLabel("Start the program first to pick it from the list. Windows games: their .exe name."))
        self.mode = QComboBox()
        for key, label in b.MODES.items():
            self.mode.addItem(label, key)
        self.mode.setCurrentIndex(self.mode.findData(rule.mode if rule else "max"))
        form.addRow("While it runs:", self.mode)
        self.editor = ProfileEditor(caps, rule.custom if rule else b.Profile())
        self.box = QGroupBox("Custom settings")
        QVBoxLayout(self.box).addWidget(self.editor)
        form.addRow(self.box)
        self.mode.currentIndexChanged.connect(lambda _: self.box.setVisible(self.mode.currentData() == "custom"))
        self.box.setVisible(self.mode.currentData() == "custom")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def rule(self) -> b.AppRule | None:
        match = self.match.currentText().strip()
        if not match:
            return None
        name = match[:-4] if match.lower().endswith(".exe") else match
        return b.AppRule(name=name, match=match, mode=self.mode.currentData(), custom=self.editor.profile())


class Window(QWidget):
    def __init__(self, bus: b.Bus):
        super().__init__()
        self.bus, self.cpu, self.caps = bus, b.Cpu(), None
        self.cfg = b.Config.load()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("speedometer"))
        self.resize(640, 640)
        self.lay = QVBoxLayout(self)
        self.status = QLabel("Reading the hardware…")
        self.status.setWordWrap(True)
        self.lay.addWidget(self.status)
        in_background(lambda: b.read_caps(self.bus, self.cpu), self.build)

    def build(self, caps) -> None:
        if isinstance(caps, Exception) or not caps.supported:
            self.status.setText("This device doesn't offer power or CPU controls. Lox Performance is made for "
                                "the Steam Deck (the lox-deck edition)."
                                + ("" if isinstance(caps, Exception) else "\n\n" + "\n".join(caps.errors)))
            return
        self.caps = caps
        ensure_tray()

        modes = QGroupBox("Mode")
        ml = QVBoxLayout(modes)
        row = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        for key, label in b.MODES.items():
            btn = QPushButton(icon(key), label, checkable=True)
            btn.setMinimumHeight(48)
            btn.setProperty("mode", key)
            self.mode_group.addButton(btn)
            row.addWidget(btn)
            btn.setChecked(key == self.cfg.mode)
        self.mode_group.buttonClicked.connect(self.mode_clicked)
        ml.addLayout(row)
        self.mode_help = QLabel(wordWrap=True)
        ml.addWidget(self.mode_help)
        self.custom = ProfileEditor(caps, self.cfg.custom)
        self.custom.changed.connect(self.custom_changed)
        ml.addWidget(self.custom)
        self.lay.addWidget(modes)

        apps = QGroupBox("Programs with their own settings")
        al = QVBoxLayout(apps)
        al.addWidget(QLabel("These switch automatically while the program runs, e.g. Max performance for an "
                            "emulator.", wordWrap=True))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Program", "Matches", "Settings"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.doubleClicked.connect(lambda _: self.edit_rule())
        al.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in (("Add…", self.add_rule), ("Edit…", self.edit_rule), ("Remove", self.remove_rule)):
            btn = QPushButton(text)
            btn.clicked.connect(fn)
            row.addWidget(btn)
        row.addStretch(1)
        al.addLayout(row)
        self.lay.addWidget(apps)

        if caps.charge_limit:
            bat = QGroupBox("Battery")
            bl = QHBoxLayout(bat)
            self.limit_on = QCheckBox("Stop charging at")
            self.limit = QSpinBox(minimum=max(caps.charge_min, 50), maximum=99, suffix=" %", value=80)
            if self.cfg.charge_limit:
                self.limit_on.setChecked(True)
                self.limit.setValue(self.cfg.charge_limit)
            self.limit.setEnabled(self.limit_on.isChecked())
            self.limit_on.toggled.connect(self.limit_changed)
            self.limit.valueChanged.connect(self.limit_changed)
            bl.addWidget(self.limit_on)
            bl.addWidget(self.limit)
            bl.addWidget(QLabel("(kinder to the battery if the Deck is mostly plugged in)"), 1)
            self.lay.addWidget(bat)

        self.save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save)
        self.live_timer = QTimer(self, interval=3000, timeout=self.refresh_live)
        self.live_timer.start()
        self.fill_rules()
        self.update_mode_ui()
        self.refresh_live()

    # mode and custom settings
    def mode_clicked(self, btn) -> None:
        self.cfg.mode = btn.property("mode")
        self.update_mode_ui()
        self.save()

    def update_mode_ui(self) -> None:
        self.mode_help.setText(b.MODE_HELP[self.cfg.mode])
        self.custom.setVisible(self.cfg.mode == "custom")

    def custom_changed(self) -> None:
        self.cfg.custom = self.custom.profile()
        self.save_timer.start()

    def limit_changed(self, *_):
        self.limit.setEnabled(self.limit_on.isChecked())
        self.cfg.charge_limit = self.limit.value() if self.limit_on.isChecked() else None
        self.save_timer.start()

    def save(self) -> None:
        fresh = b.Config.load()  # keep what the tray recorded (default governor)
        self.cfg.default_governor = fresh.default_governor or self.cfg.default_governor
        self.cfg.save()

    # programs
    def fill_rules(self) -> None:
        self.table.setRowCount(len(self.cfg.apps))
        for i, r in enumerate(self.cfg.apps):
            p = b.mode_profile(r.mode, self.caps, r.custom)
            text = b.MODES[r.mode] + ("" if r.mode in ("balanced",) else f" ({b.describe(p, self.caps)})")
            for col, val in enumerate((r.name, r.match, text)):
                self.table.setItem(i, col, QTableWidgetItem(val))
        self.table.resizeColumnsToContents()

    def running(self) -> list[str]:
        skip = {"bash", "sh", "systemd", "dbus-daemon", "pipewire", "wireplumber", "sd-pam", "(sd-pam)",
                "konsole", "plasmashell", "kwin_wayland", "lox-performance", "python3", "sudo", "ssh", "sshd"}
        return sorted(n for n in b.process_names() if n not in skip and not n.startswith(("kde", "org.kde",
                                                                                            "xdg-", "at-spi")))

    def add_rule(self) -> None:
        d = RuleDialog(self, self.caps, None, self.running())
        if d.exec() and (rule := d.rule()):
            self.cfg.apps.append(rule)
            self.fill_rules()
            self.save()

    def edit_rule(self) -> None:
        i = self.table.currentRow()
        if i < 0:
            return
        d = RuleDialog(self, self.caps, self.cfg.apps[i], self.running())
        if d.exec() and (rule := d.rule()):
            self.cfg.apps[i] = rule
            self.fill_rules()
            self.save()

    def remove_rule(self) -> None:
        i = self.table.currentRow()
        if i >= 0 and QMessageBox.question(self, APP_NAME, f"Remove the settings for {self.cfg.apps[i].name}?") \
                == QMessageBox.StandardButton.Yes:
            del self.cfg.apps[i]
            self.fill_rules()
            self.save()

    # status line
    def refresh_live(self) -> None:
        in_background(lambda: b.read_live(self.bus, self.caps, self.cpu), self.show_live)

    def show_live(self, live) -> None:
        if isinstance(live, Exception):
            self.status.setText(f"Could not read the current settings: {live}")
            return
        active = b.read_active()
        mode = active.get("mode") or self.cfg.mode
        why = f" (because {active['app']} is running)" if active.get("app") else ""
        parts = []
        if live.tdp is not None:
            parts.append(f"power limit {live.tdp} W")
        if live.gpu_level:
            parts.append(f"GPU {live.gpu_mhz} MHz" if live.gpu_level == "manual" and live.gpu_mhz else "GPU automatic")
        if live.cores is not None:
            parts.append(f"{live.cores} CPU threads" + (" (SMT off)" if live.smt is False else ""))
        if live.boost is False:
            parts.append("boost off")
        if live.governor:
            parts.append(f"governor {live.governor}")
        self.status.setText(f"<b>Now: {b.MODES.get(mode, mode)}{why}</b><br>" + ", ".join(parts))


def main() -> int:
    if "--tray" in sys.argv:
        return run_tray()
    app = QApplication(sys.argv)
    app.setApplicationName("lox-performance")
    app.setDesktopFileName("lox-performance")
    w = Window(b.Bus())
    w.show()
    return app.exec()

