import QtQuick
import QtQuick.Controls.Basic

// Capsule buttons (DESIGN.md "按钮"): button-primary, button-secondary, button-small
// ("compact"), button-large and button-destructive (confirmation dialogs only).
Button {
    id: control

    property string variant: "secondary"
    readonly property bool primary: variant === "primary"
    readonly property bool compact: variant === "compact"
    readonly property bool destructive: variant === "destructive"
    property bool large: false

    implicitHeight: compact ? Theme.controlSm : large ? Theme.controlLg : Theme.controlMd
    leftPadding: compact ? 10 : large ? 18 : 13
    rightPadding: leftPadding
    topPadding: 0
    bottomPadding: 0
    opacity: enabled ? 1 : Theme.disabledOpacity
    font.family: Fonts.resolve(Theme.type.labelMd.fontFamily)
    font.pixelSize: compact ? Theme.type.labelSm.fontSize : Theme.type.labelMd.fontSize
    font.weight: Theme.type.labelMd.fontWeight

    contentItem: Text {
        text: control.text
        font: control.font
        color: control.primary ? Theme.textOnPrimary : control.destructive ? Theme.dangerText : Theme.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    background: Rectangle {
        implicitWidth: 56
        radius: height / 2
        color: control.primary
            ? (control.down ? Theme.primaryPressed : control.hovered ? Theme.primaryHover : Theme.primary)
            : Shade.press(Theme.controlTrack, control.down ? 2 : control.hovered ? 1 : 0)

        FocusRing {
            targetRadius: height / 2
            visible: control.visualFocus
        }
    }
}
