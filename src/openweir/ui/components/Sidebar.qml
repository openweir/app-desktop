pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import OpenWeir

// The narrow rail of pages (DESIGN.md "侧栏导航"): a raised, rounded block beside the pages,
// 设置 at its foot. On macOS the system's traffic lights sit at its top.
Rectangle {
    id: root

    required property ShellViewModel shell

    // The page's tab in the rail, or null while the rail does not list it.
    function tab(page: string): NavItem {
        for (let i = 0; i < tabs.count; ++i) {
            const item = (tabs.itemAt(i) as RailSlot)?.tab ?? null
            if (item?.page === page)
                return item
        }
        return null
    }

    implicitWidth: Theme.railWidth
    radius: Theme.radiusXl
    color: Theme.sidebar
    border.width: 0.5
    border.color: Theme.sidebarLine

    // The rail's top is part of the title band, which moves the window.
    TitleBandArea {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: column.anchors.topMargin
    }

    ColumnLayout {
        id: column

        anchors.fill: parent
        // macOS: the mark clears the traffic lights, which the system places in the title bar
        // the safe area covers. Windows and Linux: the rail starts below a title bar.
        anchors.topMargin: {
            if (!TitleBand.mac)
                return TitleBand.linux ? Theme.railTopLinux : Theme.railTopWindows
            const lights = root.SafeArea.margins.top + Theme.space3
            return Math.max(Theme.railTopMacos - Theme.railMargin, lights - root.y)
        }
        anchors.bottomMargin: Theme.space2
        spacing: Theme.space1
        Accessible.role: Accessible.PageTabList
        Accessible.name: qsTr("页面")

        // Windows' title row has the mark already. It fills 16.5 of the icon grid's 24 units.
        Item {
            visible: !TitleBand.windows
            Layout.alignment: Qt.AlignHCenter
            Layout.bottomMargin: Theme.space2
            implicitWidth: Theme.railMark
            implicitHeight: Theme.railMark
            Accessible.ignored: true

            Icon {
                anchors.centerIn: parent
                name: "mark"
                size: Theme.railMark * 24 / 16.53
                color: Theme.text
            }
        }

        Repeater {
            id: tabs

            model: root.shell.pages
            // A tab that goes as its page goes hands its focus to the shown page's tab.
            onItemRemoved: (index, item) => {
                if ((item as RailSlot).tab.activeFocus)
                    root.tab(root.shell.currentPage)?.forceActiveFocus(Focus.reasonAfter((item as RailSlot).tab))
            }

            RailSlot {
                id: slot

                required property string label
                required property string name
                required property string page
                required property string iconName

                // 设置 sits at the rail's foot, the slot above it taking the rest.
                Layout.fillHeight: page === "settings"
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: navItem.implicitWidth
                Layout.preferredHeight: navItem.implicitHeight
                tab: navItem

                NavItem {
                    id: navItem

                    anchors.bottom: parent.bottom
                    page: slot.page
                    iconName: slot.iconName
                    text: slot.label
                    fullName: slot.name
                    active: root.shell.currentPage === slot.page
                    onClicked: root.shell.setPage(slot.page)
                }
            }
        }
    }

    component RailSlot: Item {
        property NavItem tab
    }
}
