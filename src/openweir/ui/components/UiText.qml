pragma ComponentBehavior: Bound
import QtQuick

// Text in one of DESIGN.md's type roles (Theme.type.*). Text that wraps has the role's line
// height, which is the font size times the factor as in CSS: Qt's proportional line height
// would scale the font's own, taller line instead. A single line keeps the font's own height,
// so that it centres in its row or control.
//
// Text cut short with an ellipsis shows whole in a tooltip on hover (DESIGN.md "长名称");
// nothing is made for the text that fits.
Text {
    id: label

    property var role: Theme.type.bodyMd
    // Figures of one width, for numbers that change (DESIGN.md "Typography").
    property bool tabular: false

    color: Theme.text
    textFormat: Text.PlainText
    font.family: Fonts.resolve(role.fontFamily)
    font.pixelSize: role.fontSize
    font.weight: role.fontWeight
    font.features: tabular ? {
        "tnum": 1
    } : {}
    lineHeightMode: wrapMode === Text.NoWrap ? Text.ProportionalHeight : Text.FixedHeight
    lineHeight: wrapMode === Text.NoWrap ? 1.0 : Math.round(role.fontSize * role.lineHeight)

    Loader {
        anchors.fill: parent
        active: label.truncated

        sourceComponent: Item {
            HoverHandler {
                id: hover
            }

            AppToolTip {
                text: label.text
                visible: hover.hovered
            }
        }
    }
}
