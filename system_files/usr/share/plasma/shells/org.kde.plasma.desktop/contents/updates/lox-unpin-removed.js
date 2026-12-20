// Runs once per user: take the removed apps (Bazzite Portal, Lutris) off the taskbar.
var loxPanels = panels();
for (var i = 0; i < loxPanels.length; ++i) {
    var loxWidgets = loxPanels[i].widgets();
    for (var j = 0; j < loxWidgets.length; ++j) {
        var w = loxWidgets[j];
        if (w.type !== "org.kde.plasma.icontasks" && w.type !== "org.kde.plasma.taskmanager")
            continue;
        w.currentConfigGroup = ["General"];
        var before = String(w.readConfig("launchers", "")).split(",");
        var after = before.filter(function (l) { return l.indexOf("io.github.ublue_os.yafti_gtk") === -1 && l.indexOf("net.lutris.Lutris") === -1; });
        if (after.length !== before.length) {
            w.writeConfig("launchers", after);
            w.reloadConfig();
        }
    }
}
