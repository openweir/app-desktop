import QtQuick
import QtQuick.Layouts

// One row inside a Group: a label on the left, a value or control on the right.
Item {
    id: row

    property bool divider: true
    property int rowHeight: Theme.rowSingle
    property int verticalPadding: 0
    default property alias content: inner.data

    Layout.fillWidth: true
    implicitHeight: Math.max(rowHeight, inner.implicitHeight + 2 * verticalPadding)

    Rectangle {
        visible: row.divider
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.top: parent.top
        height: 1
        color: Theme.divider
    }

    RowLayout {
        id: inner
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.topMargin: row.verticalPadding
        anchors.bottomMargin: row.verticalPadding
        spacing: 10
    }
}
