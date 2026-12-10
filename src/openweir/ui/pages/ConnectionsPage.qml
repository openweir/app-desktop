pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import OpenWeir
import "../components"

Item {
    id: page

    required property ConnectionsViewModel connections
    // The 活动 page's tabs, at the header's end.
    property Component switcher
    // The live rates the chart above the table shows; none, no chart.
    property OverviewViewModel overview

    // Fixed columns hold their widest common values in English; host, rule and chain share
    // the rest. Below tableMinWidth the table scrolls sideways inside its container.
    readonly property int processWidth: 96
    readonly property int rateWidth: 96
    readonly property int trafficWidth: 88
    readonly property int durationWidth: 72
    readonly property int actionWidth: 28
    readonly property int fixedWidth: 2 * Theme.space4 + processWidth + rateWidth + trafficWidth + durationWidth + actionWidth + 7 * Theme.space3
    readonly property int tableMinWidth: fixedWidth + 180 + 144 + 126
    readonly property real flexWidth: table.contentWidth - fixedWidth
    readonly property real hostWidth: flexWidth * 2 / 5
    readonly property real ruleWidth: flexWidth * 1.6 / 5
    readonly property real chainWidth: flexWidth * 1.4 / 5
    // The search and the network filter share the header row while it has room for them
    // beside the title and status; otherwise they get a row of their own under it.
    readonly property bool filtersInHeader: header.keepsTitleRoom(filters.implicitWidth + 2 * Theme.space2 + closeAllButton.implicitWidth + tabSlot.implicitWidth)

    // Whether a rectangle in the table's content coordinates shows in its viewport. Qt's
    // software scene graph draws a Shape that lies wholly outside its clip anyway, so the
    // table's icons hide once they are scrolled out of it.
    function inView(x: real, y: real, w: real, h: real): bool {
        return x < table.contentX + table.width && x + w > table.contentX && y < table.contentY + table.height && y + h > table.contentY
    }

    // The focus stays on the table while the keys move the selection, so screen readers are
    // told the row it moves to, as they would read the row itself.
    function moveSelection(index: int) {
        const before = table.currentIndex
        page.connections.selectIndex(index)
        table.positionViewAtIndex(table.currentIndex, ListView.Contain)
        const row = table.currentItem as ConnectionRow
        if (row && table.currentIndex !== before)
            ScreenReader.announce(tableBox, ScreenReader.join([row.Accessible.name, row.Accessible.description]))
    }

    function openDetail(row: ConnectionRow, fromKeyboard: bool) {
        detail.toggle(row.hostCell)
        detail.returnFocusReason = fromKeyboard ? Qt.TabFocusReason : Qt.MouseFocusReason
    }

    // The header's sort buttons scroll sideways with the table.
    ScrollToFocus {
        flickable: table
        vertical: false
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.topMargin: Theme.titlebarPageTop
        anchors.leftMargin: Theme.pageX
        anchors.rightMargin: Theme.pageX
        anchors.bottomMargin: Theme.pageBottom
        spacing: Theme.space5

        PageHeader {
            id: header

            Layout.fillWidth: true
            title: qsTr("活动")
            detail: page.connections.summary
            detailColor: page.connections.hasError ? Theme.dangerText : Theme.textMuted

            Item {
                id: headerSlot

                visible: page.filtersInHeader
                implicitWidth: filters.implicitWidth
                implicitHeight: filters.implicitHeight
            }

            AppButton {
                id: closeAllButton

                text: qsTr("全部关闭")
                enabled: page.connections.running && page.connections.total > 0
                onClicked: closeAllDialog.show(closeAllButton)
            }

            Loader {
                id: tabSlot

                sourceComponent: page.switcher
            }
        }

        Item {
            id: rowSlot

            Layout.fillWidth: true
            visible: !page.filtersInHeader
            implicitHeight: filters.implicitHeight
        }

        RowLayout {
            id: filters

            parent: page.filtersInHeader ? headerSlot : rowSlot
            spacing: Theme.space2

            SearchField {
                Layout.preferredWidth: Math.max(220, placeholderWidth)
                placeholderText: qsTr("搜索主机、进程或规则")
                text: page.connections.query
                onTextEdited: page.connections.setQuery(text)
            }

            SegmentedControl {
                options: page.connections.networkOptions
                current: page.connections.network
                accessibleName: qsTr("网络类型")
                onPicked: value => page.connections.setNetwork(value)
            }
        }

        // 实时速率: the last forty seconds' download and upload over the table.
        Group {
            Layout.fillWidth: true
            visible: page.overview !== null && page.overview.connected

            ColumnLayout {
                Layout.fillWidth: true
                Layout.margins: 14
                spacing: Theme.space2

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    UiText {
                        text: qsTr("实时速率")
                        role: Theme.type.labelSmStrong
                    }

                    UiText {
                        text: "↓ " + (page.overview?.downRate ?? "")
                        role: Theme.type.bodySm
                        color: Theme.textSecondary
                        tabular: true
                    }

                    UiText {
                        Layout.fillWidth: true
                        text: "↑ " + (page.overview?.upRate ?? "")
                        role: Theme.type.bodySm
                        color: Theme.textSecondary
                        tabular: true
                    }

                    UiText {
                        text: qsTr("最近 40 秒")
                        role: Theme.type.caption
                        color: Theme.textSecondary
                    }
                }

                TrafficChart {
                    Layout.fillWidth: true
                    implicitHeight: 72
                    down: page.overview?.downPoints ?? []
                    up: page.overview?.upPoints ?? []
                }
            }
        }

        // The table: a group-style container whose list keeps the header in view.
        Control {
            id: tableBox

            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 1
            focusPolicy: Qt.StrongFocus
            Accessible.role: Accessible.Table
            Accessible.name: qsTr("活动连接")

            Keys.onPressed: event => {
                if (event.key === Qt.Key_Up)
                    page.moveSelection(table.currentIndex - 1)
                else if (event.key === Qt.Key_Down)
                    page.moveSelection(table.currentIndex + 1)
                else if (event.key === Qt.Key_PageUp)
                    page.moveSelection(table.currentIndex - Math.floor(table.height / Theme.rowDouble))
                else if (event.key === Qt.Key_PageDown)
                    page.moveSelection(table.currentIndex + Math.floor(table.height / Theme.rowDouble))
                else if (event.key === Qt.Key_Home)
                    page.moveSelection(0)
                else if (event.key === Qt.Key_End)
                    page.moveSelection(table.count - 1)
                else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) && table.currentItem)
                    page.openDetail(table.currentItem as ConnectionRow, true)
                else if ((event.key === Qt.Key_Delete || event.key === Qt.Key_Backspace) && table.currentItem)
                    page.connections.closeConnection((table.currentItem as ConnectionRow).connectionId)
                else
                    return
                event.accepted = true
            }

            background: Rectangle {
                radius: Theme.radiusMd
                color: Theme.surface
                border.width: 1
                border.color: Theme.border

                FocusRing {
                    targetRadius: Theme.radiusMd
                    visible: tableBox.visualFocus
                }
            }

            contentItem: ListView {
                id: table

                clip: true
                model: page.connections.model
                currentIndex: page.connections.selectedIndex
                contentWidth: Math.max(width, page.tableMinWidth)
                flickableDirection: Flickable.AutoFlickIfNeeded
                boundsBehavior: Flickable.StopAtBounds
                headerPositioning: ListView.OverlayHeader
                highlightFollowsCurrentItem: false
                keyNavigationEnabled: false
                reuseItems: true

                ScrollBar.vertical: ScrollBar {}
                ScrollBar.horizontal: ScrollBar {
                    policy: table.contentWidth > table.width ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                }

                header: Rectangle {
                    z: 2
                    width: table.contentWidth
                    height: Theme.rowHeader
                    topLeftRadius: Theme.radiusMd - 1
                    topRightRadius: Theme.radiusMd - 1
                    color: Theme.surfaceSubtle

                    Row {
                        x: Theme.space4
                        height: parent.height
                        spacing: Theme.space3

                        HeaderLabel {
                            width: page.hostWidth
                            text: qsTr("主机")
                        }

                        HeaderLabel {
                            width: page.ruleWidth
                            text: qsTr("规则")
                        }

                        HeaderLabel {
                            width: page.chainWidth
                            text: qsTr("链路")
                        }

                        HeaderLabel {
                            width: page.processWidth
                            text: qsTr("进程")
                        }

                        SortHeader {
                            width: page.rateWidth
                            text: qsTr("速率")
                            alignment: Qt.AlignRight
                            sorted: page.connections.sortKey === "rate"
                            descending: page.connections.sortDescending
                            arrowShown: page.inView(Theme.space4 + x, table.contentY, width, height)
                            onClicked: page.connections.sortBy("rate")
                        }

                        SortHeader {
                            width: page.trafficWidth
                            text: qsTr("流量")
                            alignment: Qt.AlignRight
                            sorted: page.connections.sortKey === "traffic"
                            descending: page.connections.sortDescending
                            arrowShown: page.inView(Theme.space4 + x, table.contentY, width, height)
                            onClicked: page.connections.sortBy("traffic")
                        }

                        SortHeader {
                            width: page.durationWidth
                            text: qsTr("时长")
                            alignment: Qt.AlignRight
                            sorted: page.connections.sortKey === "duration"
                            descending: page.connections.sortDescending
                            arrowShown: page.inView(Theme.space4 + x, table.contentY, width, height)
                            onClicked: page.connections.sortBy("duration")
                        }
                    }
                }

                delegate: ConnectionRow {}
            }

            AccessibleText {
                parent: tableBox
                x: tableBox.leftPadding + Theme.space4
                y: tableBox.topPadding + Theme.rowHeader + Theme.space8
                visible: table.count === 0
                text: page.connections.emptyText
                role: Theme.type.bodySm
                color: Theme.textMuted
            }
        }
    }

    // One connection: host and protocol, rule, chain, process, rate, traffic, duration and
    // the close button.
    component ConnectionRow: AbstractButton {
        id: row

        required property int index
        required property string connectionId
        required property string host
        required property string protocol
        required property string ruleName
        required property string rule
        required property string chain
        required property string process
        required property string downRate
        required property string upRate
        required property string download
        required property string upload
        required property string duration
        readonly property alias hostCell: hostCell
        readonly property bool selected: index === table.currentIndex

        width: table.contentWidth
        height: Theme.rowDouble
        focusPolicy: Qt.NoFocus
        Accessible.role: Accessible.Row
        Accessible.name: qsTr("%1，%2").arg(host).arg(process || protocol)
        Accessible.description: qsTr("规则 %1，链路 %2，下载 %3，上传 %4，时长 %5").arg(ruleName ? qsTr("%1（%2）").arg(ruleName).arg(rule) : rule).arg(chain).arg(downRate).arg(upRate).arg(duration)
        Accessible.selected: selected
        onClicked: {
            tableBox.forceActiveFocus(Qt.MouseFocusReason)
            page.connections.select(connectionId)
            page.openDetail(row, false)
        }

        background: Rectangle {
            color: row.selected ? Theme.surfaceSelected : row.hovered ? Theme.surfaceSubtle : Theme.surface

            Rectangle {
                width: parent.width
                height: 1
                color: Theme.divider
            }
        }

        contentItem: Item {
            Row {
                x: Theme.space4
                height: parent.height
                spacing: Theme.space3

                Column {
                    id: hostCell

                    width: page.hostWidth
                    anchors.verticalCenter: parent.verticalCenter

                    UiText {
                        width: parent.width
                        text: row.host
                        role: row.selected ? Theme.type.bodyMdStrong : Theme.type.bodyMd
                        elide: Text.ElideRight
                    }

                    UiText {
                        width: parent.width
                        text: row.protocol
                        role: Theme.type.caption
                        color: Theme.textMuted
                        elide: Text.ElideRight
                    }
                }

                // The plan's rule entry over the core's rule (docs/routing.md §4.6).
                Column {
                    width: page.ruleWidth
                    anchors.verticalCenter: parent.verticalCenter

                    UiText {
                        width: parent.width
                        visible: row.ruleName !== ""
                        text: row.ruleName
                        role: Theme.type.bodySm
                        elide: Text.ElideRight
                    }

                    UiText {
                        width: parent.width
                        text: row.rule
                        role: Theme.type.dataSm
                        color: row.ruleName !== "" ? Theme.textMuted : Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }

                UiText {
                    width: page.chainWidth
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.chain
                    role: Theme.type.bodySm
                    elide: Text.ElideRight
                }

                UiText {
                    width: page.processWidth
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.process
                    role: Theme.type.bodySm
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                RatePair {
                    width: page.rateWidth
                    anchors.verticalCenter: parent.verticalCenter
                    down: row.downRate
                    up: row.upRate
                }

                RatePair {
                    width: page.trafficWidth
                    anchors.verticalCenter: parent.verticalCenter
                    down: row.download
                    up: row.upload
                }

                UiText {
                    width: page.durationWidth
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.duration
                    role: Theme.type.bodySm
                    tabular: true
                    color: Theme.textSecondary
                    horizontalAlignment: Text.AlignRight
                }

                IconButton {
                    id: closeButton

                    anchors.verticalCenter: parent.verticalCenter
                    opacity: page.inView(Theme.space4 + x, row.y + y, width, height) ? 1 : 0
                    iconName: "close"
                    focusPolicy: Qt.NoFocus
                    accessibleName: qsTr("关闭 %1 的连接").arg(row.host)
                    onClicked: page.connections.closeConnection(row.connectionId)
                }
            }
        }
    }

    // A table-header cell that does not sort.
    component HeaderLabel: UiText {
        height: Theme.rowHeader
        role: Theme.type.caption
        color: Theme.textMuted
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    // Two right-aligned values: download over upload, each after its coloured arrow. The
    // lines stay as the values change every second.
    component RatePair: Column {
        id: pair

        property string down
        property string up

        RateLine {
            glyph: "↓"
            glyphColor: Theme.primary
            value: pair.down
        }

        RateLine {
            glyph: "↑"
            glyphColor: Theme.chartUpload
            value: pair.up
        }
    }

    component RateLine: Row {
        id: line

        property string glyph
        property color glyphColor
        property string value

        anchors.right: parent.right
        spacing: Theme.space1

        UiText {
            text: line.glyph
            role: Theme.type.bodySm
            color: line.glyphColor
            Accessible.ignored: true
        }

        UiText {
            text: line.value
            role: Theme.type.bodySm
            color: Theme.textSecondary
            tabular: true
        }
    }

    ConnectionDetail {
        id: detail

        connections: page.connections
        returnFocusTo: tableBox
    }

    ConfirmDialog {
        id: closeAllDialog

        title: qsTr("关闭全部连接？")
        message: qsTr("将断开 %n 个连接，进行中的传输会中断。", "", page.connections.total)
        confirmText: qsTr("全部关闭")
        destructive: true
        onAccepted: page.connections.closeAll()
    }
}
