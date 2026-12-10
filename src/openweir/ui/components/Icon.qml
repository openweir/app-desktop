pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

Item {
    id: icon

    property string name
    property color color: Theme.textMuted
    property real size: 18
    // The line's width on the 24-unit grid (DESIGN.md "Shapes").
    property real stroke: 1.8

    implicitWidth: size
    implicitHeight: size
    Accessible.ignored: true

    // Made again after the window gives its graphics back (Graphics.qml).
    Loader {
        active: Graphics.shapes

        sourceComponent: Shape {
            width: 24
            height: 24
            scale: icon.size / 24
            transformOrigin: Item.TopLeft
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                strokeColor: icon.color
                strokeWidth: icon.stroke
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin

                PathSvg {
                    path: Icons.paths[icon.name] ?? ""
                }
            }

            ShapePath {
                strokeColor: "transparent"
                fillColor: icon.color

                PathSvg {
                    path: Icons.fills[icon.name] ?? ""
                }
            }
        }
    }
}
