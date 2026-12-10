import QtQuick
import QtQuick.Layouts

// Windows' title row (DESIGN.md "顶部区域"): the OpenWeir mark and name on the left, the caption
// buttons over its right end. All of it but the buttons moves the window.
Item {
    TitleBandArea {
        anchors.fill: parent
    }

    RowLayout {
        anchors.left: parent.left
        anchors.leftMargin: Theme.space4
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space3

        Icon {
            name: "mark"
            size: 16
            color: Theme.text
        }

        UiText {
            text: Qt.application.name
            role: Theme.type.bodySm
        }
    }
}
