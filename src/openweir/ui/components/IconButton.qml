import QtQuick
import QtQuick.Controls.Basic

// icon-button: an icon-only action in a filled circle (DESIGN.md "按钮"), 28px or, `small`,
// 22px in a row.
AbstractButton {
    id: control

    property string iconName
    required property string accessibleName
    property bool small: false

    implicitWidth: small ? Theme.controlSm : Theme.controlMd
    implicitHeight: implicitWidth
    padding: 0
    opacity: enabled ? 1 : Theme.disabledOpacity
    Accessible.role: Accessible.Button
    Accessible.name: accessibleName

    contentItem: Item {
        Icon {
            anchors.centerIn: parent
            name: control.iconName
            size: control.small ? 13 : 15
            color: Theme.text
        }
    }

    background: Rectangle {
        radius: height / 2
        color: Shade.press(Theme.controlTrack, control.down ? 2 : control.hovered ? 1 : 0)

        FocusRing {
            targetRadius: height / 2
            visible: control.visualFocus
        }
    }
}
