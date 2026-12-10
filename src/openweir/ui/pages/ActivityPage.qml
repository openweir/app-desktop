pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import OpenWeir
import "../components"

// 活动 (DESIGN.md "活动页"): the connections and the core's log, as two tabs that the header's
// segmented control switches between.
Item {
    id: page

    required property ConnectionsViewModel connections
    required property LogsViewModel logs
    // The live rates over the connections (DESIGN.md "活动页").
    required property OverviewViewModel overview
    property string tab: "connections"

    Component {
        id: tabs

        SegmentedControl {
            options: [
                {
                    "value": "connections",
                    "label": page.connections.total > 0 ? qsTr("连接 · %1").arg(page.connections.total) : qsTr("连接")
                },
                {
                    "value": "logs",
                    "label": qsTr("日志")
                }
            ]
            current: page.tab
            accessibleName: qsTr("活动")
            segmentRole: Accessible.PageTab
            Accessible.role: Accessible.PageTabList
            onPicked: value => page.tab = value
        }
    }

    StackLayout {
        anchors.fill: parent
        currentIndex: page.tab === "logs" ? 1 : 0

        ConnectionsPage {
            connections: page.connections
            overview: page.overview
            switcher: tabs
        }

        LogsPage {
            logs: page.logs
            switcher: tabs
        }
    }
}
