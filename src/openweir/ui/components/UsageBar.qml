import QtQuick

// The usage meter (DESIGN.md "用量条"): a capsule in control-track filled with primary, danger
// from 90% used. The numbers are written beside it.
Rectangle {
    property real fraction
    readonly property real shown: Math.max(0, Math.min(1, fraction))

    implicitHeight: 6
    radius: height / 2
    color: Theme.controlTrack
    Accessible.role: Accessible.ProgressBar
    Accessible.name: qsTr("已用流量")
    Accessible.description: qsTr("已用 %1%").arg(Math.round(shown * 100))

    Rectangle {
        width: parent.width * parent.shown
        height: parent.height
        radius: height / 2
        color: parent.shown >= 0.9 ? Theme.danger : Theme.primary
    }
}
