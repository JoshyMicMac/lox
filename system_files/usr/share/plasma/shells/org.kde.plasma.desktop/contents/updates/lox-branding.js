// Lox branding, applied once per user (and appended to the default layout for new users):
// the Lox wallpaper instead of Bazzite's default, and the Lox logo on the Start button.
// A wallpaper or icon the user picked themselves is left alone.
var LOX_WALLPAPER = "file:///usr/share/wallpapers/Lox/contents/images/3840x2160.jpg";

desktops().forEach(function (d) {
    if (d.wallpaperPlugin !== "org.kde.image")
        return;
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    var current = d.readConfig("Image", "");
    if (current === "" || /convergence|bazzite|\/usr\/share\/backgrounds\/default/.test(current)) {
        d.writeConfig("Image", LOX_WALLPAPER);
        d.reloadConfig();
    }
});

panels().forEach(function (p) {
    p.widgets().forEach(function (w) {
        if (["org.kde.plasma.kickoff", "org.kde.plasma.kicker", "org.kde.plasma.kickerdash"].indexOf(w.type) === -1)
            return;
        w.currentConfigGroup = ["General"];
        var icon = w.readConfig("icon", "");
        if (icon === "" || /distributor-logo|bazzite|start-here/.test(icon)) {
            w.writeConfig("icon", "lox-logo");
            w.reloadConfig();
        }
    });
});
