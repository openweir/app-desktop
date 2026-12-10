import QtQuick
import QtQuick.Layouts

// A notice in place (DESIGN.md "提示条"): what it means on the first line, why on the second,
// and at most one small button. `tone` is neutral, warning, danger or info.
Rectangle {
    id: banner

    property string tone: "neutral"
    property string title
    property string text
    property string actionText
    signal actionTriggered

    implicitHeight: row.implicitHeight + 20
    radius: Theme.radiusRow
    color: tone === "warning" ? Theme.warningTint : tone === "danger" ? Theme.dangerTint : tone === "info" ? Theme.infoTint : Theme.surfaceSubtle
    border.width: tone === "neutral" ? 0.5 : 0
    border.color: Theme.border
    Accessible.role: Accessible.StaticText
    Accessible.name: ScreenReader.join([title, text])

    RowLayout {
        id: row

        anchors.fill: parent
        anchors.leftMargin: Theme.space3
        anchors.rightMargin: 10
        anchors.topMargin: 10
        anchors.bottomMargin: 10
        spacing: 10

        Icon {
            Layout.alignment: Qt.AlignTop
            name: banner.tone === "neutral" || banner.tone === "info" ? "info" : "warning"
            size: 16
            color: banner.tone === "warning" ? Theme.warningText : banner.tone === "danger" ? Theme.dangerText : banner.tone === "info" ? Theme.infoText : Theme.textSecondary
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0

            UiText {
                Layout.fillWidth: true
                visible: text !== ""
                text: banner.title
                role: Theme.type.labelSmStrong
                wrapMode: Text.Wrap
            }

            UiText {
                Layout.fillWidth: true
                visible: text !== ""
                text: banner.text
                role: Theme.type.bodySm
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }
        }

        AppButton {
            visible: banner.actionText !== ""
            variant: "compact"
            text: banner.actionText
            onClicked: banner.actionTriggered()
        }
    }
}
