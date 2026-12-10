import QtQuick
import QtQuick.Controls.Basic

// A page in the rail (DESIGN.md "侧栏导航"): its icon over a short label; rail-item,
// rail-item-hover and rail-item-current.
AbstractButton {
    id: item

    property string page  // the page it opens, by ShellViewModel's id
    property string iconName
    property bool active
    // What screen readers hear: the page's full name, where the label may be a shortening.
    property string fullName: text

    implicitWidth: Theme.railItemWidth
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    topPadding: Theme.space2
    bottomPadding: 6
    leftPadding: 2
    rightPadding: 2
    Accessible.role: Accessible.PageTab
    Accessible.name: fullName
    Accessible.selected: active

    contentItem: Column {
        spacing: Theme.space1

        Icon {
            anchors.horizontalCenter: parent.horizontalCenter
            name: item.iconName
            size: 19
            color: item.active ? Theme.accent : (item.hovered ? Theme.text : Theme.textSecondary)
        }

        UiText {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: item.text
            role: Theme.type.labelXs
            color: item.active || item.hovered ? Theme.text : Theme.textSecondary
            elide: Text.ElideRight
        }
    }

    background: Rectangle {
        radius: Theme.radiusRow
        color: item.active ? Theme.sidebarCurrent : (item.hovered ? Theme.sidebarHover : "transparent")

        FocusRing {
            targetRadius: Theme.radiusRow
            visible: item.visualFocus
        }
    }
}
