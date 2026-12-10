// Lox: switch lox-mouse to raw 1:1 motion while a fullscreen window is focused.
// On Windows, games read raw input and skip "Enhance pointer precision"; this
// gives Linux games the same. The switch goes through a systemd user unit,
// which talks to the lox-mouse service (KWin scripts can only use D-Bus).
let rawOn = null;
let watched = null;

function update() {
    const w = workspace.activeWindow;
    const raw = !!(w && w.fullScreen && w.normalWindow);
    if (raw === rawOn)
        return;
    rawOn = raw;
    callDBus("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
             "org.freedesktop.systemd1.Manager", raw ? "StartUnit" : "StopUnit",
             "lox-mouse-raw.service", "replace");
}

function track(w) {
    if (watched)
        watched.fullScreenChanged.disconnect(update);
    watched = w;
    if (w)
        w.fullScreenChanged.connect(update);
    update();
}

workspace.windowActivated.connect(track);
track(workspace.activeWindow);
