import QtQuick
import QtQuick.Controls.Basic
import OpenWeir

// input: a surface field with a border-control outline and body-md text, the outline focus
// and a light halo while it has the focus; `error` turns the outline danger, and the caller
// writes the error under the field. Right-click opens the app's edit menu (DESIGN.md "右键菜单").
TextField {
    id: control

    property bool error
    readonly property bool editMenuOpen: editMenu.opened

    implicitHeight: Theme.fieldHeight
    leftPadding: 10
    rightPadding: 10
    topPadding: 0
    bottomPadding: 0
    verticalAlignment: TextInput.AlignVCenter
    color: Theme.text
    placeholderTextColor: Theme.textTertiary
    selectionColor: Theme.primary
    selectedTextColor: Theme.textOnPrimary
    font.family: Fonts.resolve(Theme.type.bodyMd.fontFamily)
    font.pixelSize: Theme.type.bodyMd.fontSize
    font.weight: Theme.type.bodyMd.fontWeight
    opacity: enabled ? 1 : Theme.disabledOpacity

    Keys.onPressed: event => {
        TextEditing.prepareDeletion(control, event.key, event.modifiers)
        event.accepted = false
    }

    ContextMenu.menu: null
    ContextMenu.onRequested: position => editMenu.open(position)

    EditContextMenu {
        id: editMenu

        editor: control
    }

    background: Rectangle {
        implicitWidth: 160
        radius: Theme.radiusMd
        color: Theme.surface
        border.width: 1
        border.color: control.error ? Theme.danger : control.activeFocus || control.editMenuOpen ? Theme.focus : Theme.borderControl

        // Its edit menu has the focus while it is open, on the field's behalf.
        FocusRing {
            anchors.margins: -3
            radius: Theme.radiusMd + 3
            border.width: 3
            border.color: Qt.alpha(Theme.focus, 0.28)
            visible: (control.activeFocus || control.editMenuOpen) && !control.error
        }
    }
}
