import QtQuick
import QtQuick.Layouts

// A state badge as the web's Kumo Badge (DESIGN.md "状态徽章"): success, warning, danger and
// neutral are an outlined capsule with a coloured dot; info is tinted; secondary is filled.
Rectangle {
    id: badge

    property string tone: "neutral"
    property string text
    readonly property bool dotted: ["success", "warning", "danger", "neutral"].includes(tone)

    implicitWidth: row.implicitWidth + 16
    implicitHeight: Theme.badgeHeight
    radius: height / 2
    color: tone === "info" ? Theme.infoTint : tone === "secondary" ? Theme.controlTrack : "transparent"
    border.width: dotted ? 1 : 0
    border.color: Theme.badgeRing
    Accessible.role: Accessible.StaticText
    Accessible.name: text

    RowLayout {
        id: row

        anchors.centerIn: parent
        spacing: 6

        Rectangle {
            visible: badge.dotted
            implicitWidth: 6
            implicitHeight: 6
            radius: 3
            color: badge.tone === "success" ? Theme.success : badge.tone === "warning" ? Theme.warningDot : badge.tone === "danger" ? Theme.danger : Theme.neutral
        }

        UiText {
            text: badge.text
            role: Theme.type.labelSm
            color: badge.tone === "info" ? Theme.infoText : Theme.text
        }
    }
}
