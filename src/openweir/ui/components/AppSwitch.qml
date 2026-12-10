import QtQuick
import QtQuick.Controls.Basic

// switch-on / switch-off. `value` follows the ViewModel; a click asks for the other value
// through `requested` and the switch returns to `value` until the ViewModel confirms it.
Switch {
    id: control

    property bool value
    signal requested(bool on)

    checked: value
    implicitWidth: 36
    implicitHeight: 20
    padding: 0
    spacing: 0
    opacity: enabled ? 1 : Theme.disabledOpacity
    // A switch, not a check box, to screen readers (DESIGN.md "开关").
    Accessible.role: Accessible.Switch
    onToggled: {
        requested(checked)
        checked = Qt.binding(() => control.value)
    }

    indicator: Rectangle {
        implicitWidth: 36
        implicitHeight: 20
        x: 0
        y: (control.height - height) / 2
        radius: height / 2
        color: control.checked ? Theme.primary : Theme.controlTrack

        // The thumb's light shadow.
        Rectangle {
            width: 16
            height: 16
            radius: 8
            y: 3
            x: thumb.x
            color: Theme.shadowSegment
        }

        Rectangle {
            id: thumb

            width: 16
            height: 16
            radius: 8
            y: 2
            x: control.checked ? parent.width - width - 2 : 2
            color: "#FFFFFF"

            Behavior on x {
                NumberAnimation {
                    duration: Motion.stateChange
                    easing.type: Easing.OutCubic
                }
            }
        }

        FocusRing {
            targetRadius: 10
            visible: control.visualFocus
        }
    }

    contentItem: Item {}
}
