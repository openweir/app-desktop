import QtQuick
import OpenWeir

// region-flag (DESIGN.md "地区旗帜"): a region's round flag, fetched the first time it shows and
// kept on disk; until it is there, or when no host gives it, the region's two-letter code on a
// small block. Nothing shows for a node whose name gives no region.
Item {
    id: tile

    required property FlagsViewModel flags
    property string code
    // flagUrl asks for a flag it lacks; reading `revision` reads it again once one arrives.
    readonly property string flag: flags.revision >= 0 ? flags.flagUrl(code) : ""
    readonly property bool showsFlag: flag !== "" && image.status === Image.Ready

    visible: code !== "" && code !== "ZZ"
    implicitWidth: showsFlag ? Theme.flagSize : Theme.tileWidth
    implicitHeight: showsFlag ? Theme.flagSize : Theme.tileHeight
    Accessible.ignored: true

    Image {
        id: image

        anchors.fill: parent
        visible: tile.showsFlag
        source: tile.flag
        // Drawn at its size on screen, so it stays sharp; the image provider scales the size
        // by the screen's pixel ratio for an SVG.
        sourceSize: Qt.size(Theme.flagSize, Theme.flagSize)
        fillMode: Image.PreserveAspectFit
        smooth: true
        // Drawn off the GUI thread: the code shows until the flag is ready.
        asynchronous: true
    }

    // Keeps a white flag such as Japan's from melting into a light row.
    Rectangle {
        anchors.fill: parent
        visible: tile.showsFlag
        radius: width / 2
        color: "transparent"
        border.width: 1
        border.color: Theme.overlayLine
    }

    Rectangle {
        anchors.fill: parent
        visible: !tile.showsFlag
        radius: Theme.radiusXs
        color: Theme.tile

        UiText {
            anchors.centerIn: parent
            text: tile.code
            role: Theme.type.labelSmStrong
        }
    }
}
