pragma ComponentBehavior: Bound
import QtQuick
import Qt.labs.platform as Platform
import OpenWeir

// The tray icon and its menu: the tunnel's state, connect or disconnect, the mode, the window,
// and quitting OpenWeir, which disconnects first (D41). A native menu, so it follows the
// platform's look rather than DESIGN.md's in-window menus.
Platform.SystemTrayIcon {
    id: tray

    required property DesktopViewModel desktop
    required property OverviewViewModel overview
    signal showWindow

    // Qt's colour scheme, which follows the system's: a Linux panel follows it too, so the icon
    // is read again as it changes (DESIGN.md "托盘图标"). Windows' taskbar is also polled.
    readonly property int colorScheme: Application.styleHints.colorScheme

    visible: true
    icon.source: overview.connected ? desktop.trayIconOn : desktop.trayIconOff
    icon.mask: desktop.trayIconMask
    tooltip: Qt.application.name + " · " + overview.statusTitle
    onColorSchemeChanged: desktop.refreshTaskbar()
    onActivated: reason => {
        if (tray.desktop.showOnTrayClick && (reason === Platform.SystemTrayIcon.Trigger || reason === Platform.SystemTrayIcon.DoubleClick))
            tray.showWindow()
    }

    // As the boards' tray menus (DESIGN.md "托盘图标"): the state and the exit, what it runs
    // with, connect or disconnect, the three modes, the window, quitting.
    menu: Platform.Menu {
        id: trayMenu

        Platform.MenuItem {
            text: tray.overview.connected && tray.overview.nodeName !== "—" ? qsTr("%1 · %2").arg(tray.overview.statusTitle).arg(tray.overview.nodeName) : tray.overview.statusTitle
            enabled: false
        }

        Platform.MenuItem {
            visible: tray.overview.connected
            text: [tray.overview.modeOptions.find(m => m.value === tray.overview.mode)?.label ?? "", tray.overview.nodeDelay, tray.overview.uptime].filter(part => part !== "").join(" · ")
            enabled: false
        }

        Platform.MenuItem {
            text: tray.overview.connectLabel
            // Another user's tunnel is theirs to disconnect (docs/architecture.md §5.4).
            enabled: tray.overview.canToggleConnection
            onTriggered: tray.overview.toggleConnection()
        }

        Platform.MenuSeparator {}

        Platform.MenuItemGroup {
            id: modes
        }

        Instantiator {
            model: tray.overview.modeOptions
            onObjectAdded: (index, object) => trayMenu.insertItem(4 + index, object)
            onObjectRemoved: (index, object) => trayMenu.removeItem(object)

            delegate: Platform.MenuItem {
                id: modeItem

                required property var modelData

                text: modeItem.modelData.label
                checkable: true
                group: modes
                enabled: tray.overview.connected && !tray.overview.busy
                checked: modeItem.modelData.value === tray.overview.mode
                onTriggered: {
                    tray.overview.setMode(modeItem.modelData.value)
                    // Triggering checked it; the mode the core reports decides again.
                    checked = Qt.binding(() => modeItem.modelData.value === tray.overview.mode)
                }
            }
        }

        Platform.MenuSeparator {}

        Platform.MenuItem {
            text: qsTr("显示主窗口")
            onTriggered: tray.showWindow()
        }

        Platform.MenuItem {
            text: qsTr("退出 OpenWeir")
            enabled: !tray.desktop.quitting  // disconnecting first
            onTriggered: tray.desktop.quit()
        }
    }
}
