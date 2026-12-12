const allPanels = panels();
for (let i = 0; i < allPanels.length; ++i) {
    const widgets = allPanels[i].widgets();
    for (let j = 0; j < widgets.length; ++j) {
        const widget = widgets[j];
        if (widget.type !== "org.kde.plasma.icontasks")
            continue;
        widget.currentConfigGroup = ["General"];
        const current = widget.readConfig("launchers", "");
        if (!current || String(current).trim() === "") {
            widget.writeConfig("launchers", [
                "preferred://browser",
                "applications:liveinst.desktop",
                "applications:org.kde.konsole.desktop",
                "preferred://filemanager"
            ]);
            widget.reloadConfig();
        }
    }
}
