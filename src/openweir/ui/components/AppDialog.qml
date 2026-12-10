import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Templates as T
import QtQuick.Layouts

// dialog (DESIGN.md "Components → 对话框"): a modal box on the scrim with a one-line title,
// a body and a right-aligned button row in the platform's order (buttons are declared
// cancel first, as on macOS; Windows shows them mirrored). `leadingButtons`, such as a
// step's 上一步, sit apart at the row's left end on either platform.
//
// Esc rejects. Enter runs the focused button, or `defaultButton` when focus is elsewhere.
// Focus starts on `initialFocus`, stays inside while the dialog shows and goes back to
// `returnFocusTo` once it closes, or once it is on again when what it asked for keeps it off.
Dialog {
    id: dialog

    property bool wide
    property T.AbstractButton defaultButton
    property Item initialFocus: defaultButton
    property Item returnFocusTo
    property int returnFocusReason: Qt.OtherFocusReason
    default property alias content: body.data
    property alias buttons: buttonRow.data
    property alias leadingButtons: leadingRow.data
    property bool holdsFocus: false  // from opening until it starts to close
    property Item pendingReturn  // returnFocusTo, off (busy) when the dialog closed

    // Opens the dialog; `from` gets focus back afterwards, with its focus ring if it had one.
    function show(from: Item) {
        showFor(from, Focus.reasonAfter(from))
    }

    // Opens the dialog for a control that has handed its focus on, such as the trigger of the
    // menu the dialog was opened from: it gets focus back afterwards for `reason`.
    function showFor(from: Item, reason: int) {
        returnFocusTo = from
        returnFocusReason = reason
        open()
    }

    function activate(focused: Item) {
        const button = focused as T.AbstractButton
        if (button && button.enabled)
            button.click()
        else if (defaultButton && defaultButton.enabled)
            defaultButton.click()
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(wide ? Theme.dialogWidthWide : Theme.dialogWidth, parent.width - 2 * Theme.overlayMargin)
    height: Math.min(implicitHeight, parent.height - 2 * Theme.space10)
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    topPadding: 18
    bottomPadding: 18
    leftPadding: Theme.space5
    rightPadding: Theme.space5
    header: null
    footer: null

    onAboutToShow: {
        holdsFocus = true
        pendingReturn = null
        if (initialFocus)
            initialFocus.forceActiveFocus()
    }
    onAboutToHide: holdsFocus = false

    // A menu that opened the dialog and is still fading out hands focus back to the page
    // once it has gone; the dialog takes it back. Other overlays may hold it.
    readonly property Connections focusKeeper: Connections {
        // Null until the dialog is parented to the overlay; Connections would fall back to
        // the dialog itself.
        target: dialog.parent ? dialog.parent.Window.window : null

        function onActiveFocusItemChanged() {
            const focused = dialog.parent.Window.activeFocusItem
            if (dialog.holdsFocus && focused && !Focus.within(focused, dialog.parent))
                (dialog.initialFocus ?? dialog.contentItem).forceActiveFocus()
        }
    }
    // Qt may already have handed focus back to the window, but without the reason that
    // shows a focus ring, so focus is set again.
    onClosed: {
        if (!returnFocusTo)
            return
        returnFocusTo.focus = false
        returnFocusTo.forceActiveFocus(returnFocusReason)
        pendingReturn = returnFocusTo.enabled ? null : returnFocusTo
    }
    // A control that is off takes no focus: Qt gives it the focus once it is on again, but
    // without the reason that shows a focus ring, so focus is set again then.
    readonly property Connections pendingKeeper: Connections {
        target: dialog.pendingReturn
        enabled: target !== null

        function onEnabledChanged() {
            const item = dialog.pendingReturn
            if (!item?.enabled)
                return
            dialog.pendingReturn = null
            if (!item.activeFocus)
                return
            item.focus = false
            item.forceActiveFocus(dialog.returnFocusReason)
        }
    }

    contentItem: ColumnLayout {
        spacing: 0
        Keys.onReturnPressed: dialog.activate(Window.activeFocusItem)
        Keys.onEnterPressed: dialog.activate(Window.activeFocusItem)

        // A long name loses its middle, so the question or action around it stays.
        UiText {
            Layout.fillWidth: true
            text: dialog.title
            role: Theme.type.title
            elide: Text.ElideMiddle
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }

        ColumnLayout {
            id: body

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space3
            spacing: Theme.space3
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Theme.space5
            spacing: Theme.space2

            RowLayout {
                id: leadingRow

                spacing: Theme.space2
            }

            Item {
                Layout.fillWidth: true
            }

            RowLayout {
                id: buttonRow

                layoutDirection: Qt.platform.os === "windows" ? Qt.RightToLeft : Qt.LeftToRight
                spacing: Theme.space2
            }
        }
    }

    background: Item {
        OverlayShadow {
            anchors.fill: parent
            radius: Theme.radiusSheet
        }

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSheet
            color: Theme.surface
            border.width: 0.5
            border.color: Theme.overlayLine
        }
    }

    // Qt shows and hides the dimmer by setting its opacity; this fades it with the dialog.
    // The animation reads the old value when it starts: 0 when showing, 1 when hiding.
    Overlay.modal: Rectangle {
        id: scrim

        color: Theme.scrim

        Behavior on opacity {
            NumberAnimation {
                duration: scrim.opacity < 0.5 ? Motion.dialogIn : Motion.dialogOut
                easing.type: scrim.opacity < 0.5 ? Easing.OutCubic : Easing.InCubic
            }
        }
    }

    enter: Transition {
        NumberAnimation {
            property: "opacity"
            from: 0
            to: 1
            duration: Motion.dialogIn
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            property: "scale"
            from: 0.98
            to: 1
            duration: Motion.dialogIn
            easing.type: Easing.OutCubic
        }
    }

    exit: Transition {
        NumberAnimation {
            property: "opacity"
            from: 1
            to: 0
            duration: Motion.dialogOut
            easing.type: Easing.InCubic
        }
    }
}
