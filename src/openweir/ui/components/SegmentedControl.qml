pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

// 2–3 mutually exclusive options of equal width, as capsules: segmented-track and
// segmented-item(-selected). Screen
// readers hear a group of radio buttons; a switch between views of the same content is a
// tab list instead, with Accessible.role PageTabList and `segmentRole` PageTab, whose
// selected segment is the selected tab (DESIGN.md "分段控件", "读屏").
Rectangle {
    id: root

    property var options: []  // [{value, label}]
    property string current
    property bool allowReselect: false
    property string accessibleName
    property int segmentRole: Accessible.RadioButton
    signal picked(string value)

    // Whether the control is stretched to a width of its own (Layout.fillWidth), which its
    // segments then share; otherwise each takes the widest segment's width.
    property bool fill: false
    readonly property real widest: {
        let widest = 0
        for (let i = 0; i < segments.count; i++)
            widest = Math.max(widest, (segments.itemAt(i) as Segment)?.implicitWidth ?? 0)
        return widest
    }
    readonly property real segmentWidth: fill && segments.count > 0 ? Math.max(widest, (width - 4 - 2 * (segments.count - 1)) / segments.count) : widest

    implicitWidth: segments.count * widest + 2 * Math.max(0, segments.count - 1) + 4
    implicitHeight: Theme.controlMd
    radius: height / 2
    color: Theme.controlTrack
    opacity: enabled ? 1 : Theme.disabledOpacity
    Accessible.role: Accessible.Grouping
    Accessible.name: accessibleName

    // The selected segment's raised block. It slides to a new choice in 120ms, at once while
    // the system reduces motion (DESIGN.md "动效", Motion); it takes its first place without
    // sliding, as the page shows.
    Item {
        id: selection

        readonly property Item segment: {
            for (let i = 0; i < segments.count; i++) {
                const segment = segments.itemAt(i) as Segment
                if (segment?.selected)
                    return segment
            }
            return null
        }
        property bool placed: false

        objectName: "selection"
        visible: segment !== null
        x: row.x + (segment?.x ?? 0)
        y: row.y
        width: segment?.width ?? 0
        height: row.height

        Behavior on x {
            enabled: selection.placed

            NumberAnimation {
                duration: Motion.stateChange
                easing.type: Easing.OutCubic
            }
        }

        Behavior on width {
            enabled: selection.placed

            NumberAnimation {
                duration: Motion.stateChange
                easing.type: Easing.OutCubic
            }
        }

        Rectangle {
            anchors.fill: parent
            anchors.topMargin: 1
            anchors.bottomMargin: -1
            radius: height / 2
            color: Theme.shadowSegment
        }

        Rectangle {
            anchors.fill: parent
            radius: height / 2
            color: Theme.controlThumb
        }
    }

    Row {
        id: row

        anchors.centerIn: parent
        spacing: 2
        onPositioningComplete: selection.placed = selection.segment !== null

        Repeater {
            id: segments

            model: root.options
            delegate: Segment {}
        }
    }

    component Segment: AbstractButton {
        id: segment

        required property var modelData
        readonly property bool selected: modelData.value === root.current

        width: root.segmentWidth
        // As wide as its label in the selected weight, whether selected or not: a new choice
        // changes no segment's width, and the block slides between segments that stay put.
        implicitWidth: Math.ceil(selectedLabel.advanceWidth) + leftPadding + rightPadding
        implicitHeight: Theme.controlMd - 4
        leftPadding: Theme.space3
        rightPadding: Theme.space3
        checked: selected  // what screen readers hear; clicking does not toggle it
        Accessible.role: root.segmentRole
        Accessible.name: modelData.label
        Accessible.selected: root.segmentRole === Accessible.PageTab && selected
        onClicked: {
            if (!selected || root.allowReselect)
                root.picked(modelData.value)
        }

        TextMetrics {
            id: selectedLabel

            font.family: Fonts.resolve(Theme.type.labelSmStrong.fontFamily)
            font.pixelSize: Theme.type.labelSmStrong.fontSize
            font.weight: Theme.type.labelSmStrong.fontWeight
            text: segment.modelData.label
        }

        contentItem: UiText {
            text: segment.modelData.label
            role: segment.selected ? Theme.type.labelSmStrong : Theme.type.labelSm
            color: Theme.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        background: Item {
            FocusRing {
                targetRadius: height / 2
                visible: segment.visualFocus
            }
        }
    }
}
