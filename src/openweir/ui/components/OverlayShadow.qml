pragma ComponentBehavior: Bound
import QtQuick

// A soft shadow without a shader effect (DESIGN.md "Elevation & Depth"): overlay-shadow under a
// menu, popover or dialog by default, or the connection card's with its own values. A CSS blur
// of b px is a Gaussian with sigma b/2; rings at its quantiles, each a share of the colour's
// alpha, approximate it.
Item {
    id: shadow

    property real radius: Theme.radiusMd
    property real blur: Theme.overlayShadowBlur
    property real offsetY: Theme.overlayShadowY
    property color color: Theme.shadowOverlay
    // Wide shadows on light backgrounds show their steps with eight rings; sixteen hide them.
    property bool fine: blur > Theme.overlayShadowBlur

    readonly property real sigma: blur / 2
    readonly property var quantiles: fine
        ? [-1.863, -1.318, -1.010, -0.776, -0.579, -0.402, -0.237, -0.078, 0.078, 0.237, 0.402, 0.579, 0.776, 1.010, 1.318, 1.863]
        : [-1.534, -0.887, -0.489, -0.157, 0.157, 0.489, 0.887, 1.534]
    readonly property color ring: Qt.rgba(color.r, color.g, color.b, 1 - Math.pow(1 - color.a, 1 / quantiles.length))

    Repeater {
        model: shadow.quantiles

        Rectangle {
            required property real modelData
            readonly property real spread: modelData * shadow.sigma

            x: -spread
            y: -spread + shadow.offsetY
            width: shadow.width + 2 * spread
            height: shadow.height + 2 * spread
            radius: Math.max(shadow.radius + spread, 0)
            color: shadow.ring
        }
    }
}
