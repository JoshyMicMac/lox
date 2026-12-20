/*
    Lox taskbar menu: right-click the taskbar -> "Task Manager", like Windows.

    Same entries as Plasma's own panel menu (org.kde.contextmenu, panel branch:
    add widgets / applet actions / configure / remove while editing), with
    "Task Manager" (Plasma System Monitor) on top.

    SPDX-FileCopyrightText: 2009 Chani Armitage <chani@kde.org> (structure of the panel menu)
    SPDX-License-Identifier: LGPL-2.0-or-later
*/

#include <QAction>
#include <QIcon>
#include <QKeySequence>

#include <KIO/ApplicationLauncherJob>
#include <KLocalizedString>
#include <KPluginFactory>
#include <KService>

#include <Plasma/Containment>
#include <Plasma/ContainmentActions>
#include <Plasma/Corona>

class LoxTaskbarMenu : public Plasma::ContainmentActions
{
    Q_OBJECT
public:
    explicit LoxTaskbarMenu(QObject *parent, const QVariantList &args)
        : Plasma::ContainmentActions(parent, args)
    {
    }

    QList<QAction *> contextualActions() override
    {
        Plasma::Containment *c = containment();
        QList<QAction *> actions;
        if (!c) {
            return actions;
        }
        ensureActions();
        actions << m_taskManager << m_separator;

        if (QAction *a = c->internalAction(QStringLiteral("add widgets"))) {
            actions << a;
        }
        actions << c->contextualActions();
        if (QAction *a = c->internalAction(QStringLiteral("configure"))) {
            actions << a;
        }
        // Like Plasma: "Remove this Panel" only while the panel is being edited.
        if (c->isUserConfiguring()) {
            if (QAction *a = c->internalAction(QStringLiteral("remove"))) {
                actions << a;
            }
        }
        return actions;
    }

private:
    void ensureActions()
    {
        if (m_taskManager) {
            return;
        }
        m_taskManager = new QAction(QIcon::fromTheme(QStringLiteral("utilities-system-monitor")), i18n("Task Manager"), this);
        m_taskManager->setShortcut(QKeySequence(QStringLiteral("Ctrl+Shift+Esc")));
        connect(m_taskManager, &QAction::triggered, this, [] {
            KService::Ptr service = KService::serviceByDesktopName(QStringLiteral("org.kde.plasma-systemmonitor"));
            if (service) {
                auto *job = new KIO::ApplicationLauncherJob(service);
                job->start();
            }
        });
        m_separator = new QAction(this);
        m_separator->setSeparator(true);
    }

    QAction *m_taskManager = nullptr;
    QAction *m_separator = nullptr;
};

K_PLUGIN_CLASS_WITH_JSON(LoxTaskbarMenu, "lox-taskbarmenu.json")

#include "taskbarmenu.moc"
