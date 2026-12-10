import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// The one-line page header: title, a short status and actions (DESIGN.md "页面标题栏"). It is
// the page's title band (DESIGN.md "顶部区域"), whose empty parts move the window.
Item {
    id: header

    property string title
    property string detail
    property color detailColor: Theme.textSecondary
    // The undo hint takes the status text's place while it is set (DESIGN.md "撤销提示").
    property string undoText
    property string undoName
    default property alias actions: actionRow.data
    // The width the title, status and actions have.
    readonly property real rowWidth: column.width
    signal undoRequested

    // Whether the title and the status keep their 200px beside actions this wide; a page
    // moves its filters under the header when they would not (DESIGN.md "页面标题栏").
    function keepsTitleRoom(actionsWidth: real): bool {
        return rowWidth - Theme.space3 - actionsWidth >= 200
    }

    implicitWidth: column.implicitWidth + column.anchors.rightMargin
    implicitHeight: column.implicitHeight
    // The undo hint is a status that screen readers read out as it shows.
    onUndoTextChanged: ScreenReader.announce(undoHint, undoText)

    // The band, across the page's margins.
    TitleBandArea {
        x: -Theme.pageX
        y: -Theme.titlebarPageTop
        width: header.width + 2 * Theme.pageX
        height: Theme.titlebarHeight
    }

    ColumnLayout {
        id: column

        anchors.fill: parent
        anchors.rightMargin: Theme.space4 - Theme.pageX
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.minimumHeight: Theme.titlebarHeight
            spacing: 10

            UiText {
                text: header.title
                role: Theme.type.title
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }

            AccessibleText {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                visible: header.undoText === ""
                text: header.detail
                role: Theme.type.caption
                color: header.detailColor
                elide: Text.ElideRight
            }

            RowLayout {
                id: undoHint

                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                visible: header.undoText !== ""
                spacing: 0
                Accessible.role: Accessible.StaticText
                Accessible.name: header.undoText

                UiText {
                    Layout.preferredWidth: Math.ceil(implicitWidth)
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    Layout.fillWidth: true
                    text: qsTr("%1 · ").arg(header.undoText)
                    role: Theme.type.caption
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                AbstractButton {
                    id: undoButton

                    padding: 0
                    Accessible.role: Accessible.Button
                    Accessible.name: header.undoName
                    onClicked: header.undoRequested()

                    contentItem: UiText {
                        text: qsTr("撤销")
                        role: Theme.type.labelSm
                        color: undoButton.hovered ? Theme.linkHover : Theme.link
                    }

                    background: Item {
                        FocusRing {
                            targetRadius: 2
                            visible: undoButton.visualFocus
                        }
                    }
                }

                Item {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 0
                }
            }

            RowLayout {
                id: actionRow
                spacing: Theme.space2
            }
        }
    }
}
