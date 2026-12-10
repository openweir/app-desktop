import QtQuick
import QtQuick.Layouts

// A settings-style group (DESIGN.md "分组与行"): a surface block with a 1px inner outline; its
// children are GroupRows stacked with hairline dividers.
Rectangle {
    default property alias content: column.data

    implicitHeight: column.implicitHeight + 2
    implicitWidth: column.implicitWidth + 2
    color: Theme.surface
    radius: Theme.radiusLg
    border.width: 1
    border.color: Theme.border

    ColumnLayout {
        id: column
        x: 1
        y: 1
        width: parent.width - 2
        spacing: 0
    }
}
