pragma Singleton
import QtQuick

// Colors for levels the ViewModels report as strings.
QtObject {
    // DESIGN.md "延迟": under 100 ms, 100–300 ms, over 300 ms or timed out, not tested.
    function latencyColor(level: string): color {
        if (level === "good")
            return Theme.successText
        if (level === "fair")
            return Theme.warningText
        if (level === "poor" || level === "timeout")
            return Theme.dangerText
        return Theme.textSecondary
    }

    // The home's state as a fill: the glow, the title's icon and the map's mark
    // (DESIGN.md "首页").
    function stateColor(state: string): color {
        if (state === "protected")
            return Theme.success
        if (state === "connecting")
            return Theme.info
        if (state === "waiting")
            return Theme.neutral
        return Theme.danger
    }

    function stateTextColor(state: string): color {
        if (state === "protected")
            return Theme.successText
        if (state === "connecting")
            return Theme.infoText
        if (state === "waiting")
            return Theme.neutralText
        return Theme.dangerText
    }
}
