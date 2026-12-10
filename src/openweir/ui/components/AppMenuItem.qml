import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// menu-item: text after a 14px check slot; checkable items show menu-check when checked,
// destructive ones use danger text. Hover and keyboard highlight share one grey. A `note`
// (menu-item-note) sits at the right; `separatorBefore` draws a menu-separator above the
// item, for lists whose sections come from a model (DESIGN.md "目标下拉框").
MenuItem {
    id: item

    property bool destructive
    property string note
    property bool separatorBefore
    readonly property int separatorSpace: separatorBefore ? 2 * Theme.space1 + 1 : 0

    implicitHeight: Theme.menuItemHeight + separatorSpace
    height: visible ? implicitHeight : 0  // a hidden item leaves no gap in the menu
    leftPadding: 10 + 14 + 4
    rightPadding: 10
    topPadding: separatorSpace
    bottomPadding: 0
    topInset: separatorSpace
    opacity: enabled ? 1 : Theme.disabledOpacity
    Accessible.description: note

    indicator: Icon {
        x: Theme.space2
        y: item.separatorSpace + (item.height - item.separatorSpace - height) / 2
        visible: item.checkable && item.checked
        name: "check"
        size: 14
        color: item.highlighted ? Theme.textOnPrimary : Theme.text
    }

    arrow: null

    contentItem: RowLayout {
        spacing: Theme.space3

        UiText {
            Layout.fillWidth: true
            text: item.text
            role: Theme.type.bodySm
            color: item.highlighted ? Theme.textOnPrimary : item.destructive ? Theme.dangerText : Theme.text
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }

        UiText {
            visible: item.note !== ""
            text: item.note
            role: Theme.type.caption
            color: item.highlighted ? Qt.alpha(Theme.textOnPrimary, 0.75) : Theme.textTertiary
            verticalAlignment: Text.AlignVCenter
        }
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: item.highlighted ? Theme.menuSelected : "transparent"
    }

    Rectangle {
        visible: item.separatorBefore
        y: Theme.space1
        width: parent.width
        height: 1
        color: Theme.divider
    }
}
