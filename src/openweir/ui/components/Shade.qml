pragma Singleton
import QtQuick

// Hover and press on a filled control (DESIGN.md "按钮"): the fill one step darker in light,
// one step lighter in dark, 6% for each step.
QtObject {
    function press(base: color, steps: int): color {
        if (steps <= 0)
            return base
        const a = 0.06 * steps
        return Qt.tint(base, Theme.dark ? Qt.rgba(1, 1, 1, a) : Qt.rgba(0, 0, 0, a))
    }
}
