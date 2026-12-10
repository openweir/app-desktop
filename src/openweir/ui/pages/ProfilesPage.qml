pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import OpenWeir
import "../components"

ScrollView {
    id: page

    required property ProfilesViewModel profiles
    property bool importOpen: false
    // The page's one primary action (DESIGN.md "添加菜单"); the focus goes there when there is
    // nowhere else, such as after the last row went.
    readonly property alias addButton: addMenuButton

    function openImport() {
        importOpen = true
        urlField.forceActiveFocus()
    }

    // Closing the form hands its focus back to the button whose menu opened it.
    function closeImport() {
        const focused = Window.activeFocusItem
        const refocus = Focus.within(focused, importForm)
        importOpen = false
        urlField.clear()
        nameField.clear()
        autoUpdate.setInterval(true, 0)
        page.profiles.clearImportError()
        if (refocus)
            addMenuButton.forceActiveFocus(Focus.reasonAfter(focused))
    }

    // The import form as the user left it, which the window keeps while it lets the page go
    // (Main.qml); null while the form is closed.
    function importDraft(): var {
        if (!importOpen)
            return null
        return { url: urlField.text, name: nameField.text, autoUpdate: autoUpdate.checked, interval: autoUpdate.intervalText }
    }

    // The form as importDraft() kept it, as the page loads again; the focus stays where it is.
    function restoreImport(draft: var) {
        if (!draft)
            return
        urlField.text = draft.url
        nameField.text = draft.name
        autoUpdate.checked = draft.autoUpdate
        autoUpdate.intervalText = draft.interval ?? ""
        importOpen = true
    }

    function submitImport() {
        if (urlField.text.trim() !== "" && !page.profiles.importing && autoUpdate.acceptableInput)
            page.profiles.importUrl(urlField.text, nameField.text, autoUpdate.checked, autoUpdate.hours, autoUpdate.suggested)
    }

    contentWidth: availableWidth
    clip: true

    ScrollToFocus {
        flickable: page.contentItem as Flickable
    }

    Connections {
        target: page.profiles

        function onImported() {
            if (nodeLinksDialog.visible) {
                nodeLinksDialog.close()
                return
            }
            if (page.importOpen)
                page.closeImport()
        }

        // An install link (docs/release.md §7): the form, filled in, for the user to check.
        function onImportPrefilled() {
            urlField.text = page.profiles.prefillUrl
            nameField.text = page.profiles.prefillName
            page.openImport()
        }

    }

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.space5

        PageHeader {
            Layout.fillWidth: true
            Layout.topMargin: Theme.titlebarPageTop
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            title: qsTr("订阅")
            detail: page.profiles.summary
            detailColor: page.profiles.hasError ? Theme.dangerText : Theme.textMuted

            // Every way to add a subscription (DESIGN.md "添加菜单"). It is the page's one
            // primary action; the form's own button takes over while the form is open.
            MenuButton {
                id: addMenuButton

                text: qsTr("添加")
                variant: page.importOpen ? "secondary" : "primary"
                menu: addMenu
            }
        }

        ColumnLayout {
            id: importForm

            Layout.fillWidth: true
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            visible: page.importOpen
            spacing: Theme.space2

            SectionLabel {
                text: qsTr("从链接导入")
            }

            Group {
                Layout.fillWidth: true

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.space4
                    Layout.rightMargin: Theme.space4
                    Layout.topMargin: 14
                    Layout.bottomMargin: 14
                    spacing: Theme.space3

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space3

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 320
                            spacing: 6

                            UiText {
                                text: qsTr("订阅链接")
                                role: Theme.type.caption
                                color: Theme.textTertiary
                            }

                            AppTextField {
                                id: urlField

                                Layout.fillWidth: true
                                placeholderText: "https://sub.example.com/…"
                                inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
                                enabled: !page.profiles.importing
                                Accessible.name: qsTr("订阅链接")
                                onAccepted: page.submitImport()
                                Keys.onEscapePressed: page.closeImport()
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 160
                            Layout.maximumWidth: 240
                            spacing: 6

                            UiText {
                                text: qsTr("名称")
                                role: Theme.type.caption
                                color: Theme.textTertiary
                            }

                            AppTextField {
                                id: nameField

                                Layout.fillWidth: true
                                placeholderText: qsTr("可选")
                                enabled: !page.profiles.importing
                                Accessible.name: qsTr("名称")
                                onAccepted: page.submitImport()
                                Keys.onEscapePressed: page.closeImport()
                            }
                        }

                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            text: qsTr("取消")
                            onClicked: page.closeImport()
                        }

                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            text: page.profiles.importing ? qsTr("正在导入…") : qsTr("导入")
                            variant: "primary"
                            enabled: urlField.text.trim() !== "" && !page.profiles.importing && autoUpdate.acceptableInput
                            onClicked: page.submitImport()
                        }
                    }

                    AutoUpdateField {
                        id: autoUpdate

                        allowSuggestion: true
                        defaultHours: page.profiles.defaultAutoUpdateHours
                        checked: true
                        enabled: !page.profiles.importing
                        onAccepted: page.submitImport()
                    }

                    AccessibleText {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: page.profiles.importError
                        role: Theme.type.caption
                        color: Theme.dangerText
                        wrapMode: Text.Wrap
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            spacing: Theme.space2

            SectionLabel {
                text: qsTr("外部订阅")
            }

            SubscriptionList {
                Layout.fillWidth: true
                profiles: page.profiles
                dialogs: subscriptionDialogs
                model: page.profiles.external
                accessibleName: qsTr("外部订阅")
                emptyText: qsTr("还没有外部订阅")
                fallbackFocus: addMenuButton
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            Layout.bottomMargin: Theme.pageBottom
            spacing: Theme.space2

            SectionLabel {
                text: qsTr("覆写")
            }

            Group {
                Layout.fillWidth: true

                GroupRow {
                    divider: false

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        UiText {
                            Layout.fillWidth: true
                            text: qsTr("全局覆写")
                            role: Theme.type.labelMd
                        }

                        AccessibleText {
                            Layout.fillWidth: true
                            text: page.profiles.globalOverrideDetail
                            role: Theme.type.caption
                            color: Theme.textMuted
                            elide: Text.ElideRight
                        }
                    }

                    // The global override is checked with the routing in use, so it needs
                    // something to route with.
                    AppButton {
                        id: globalOverrideButton

                        variant: "compact"
                        text: qsTr("编辑")
                        enabled: page.profiles.canEditGlobalOverride
                        Accessible.name: qsTr("编辑全局覆写")
                        onClicked: {
                            subscriptionDialogs.ask("override", null, globalOverrideButton, Focus.reasonAfter(globalOverrideButton))
                            page.profiles.editGlobalOverride()
                        }
                    }
                }
            }
        }
    }

    AppMenu {
        id: addMenu

        AppMenuItem {
            text: qsTr("从链接导入…")
            enabled: !page.profiles.importing
            onTriggered: page.openImport()
        }

        AppMenuItem {
            text: qsTr("导入文件…")
            enabled: !page.profiles.importing
            onTriggered: fileDialog.open()
        }

        AppMenuItem {
            text: qsTr("导入节点…")
            enabled: !page.profiles.importing
            onTriggered: nodeLinksDialog.showFor(addMenu.trigger, addMenu.triggerFocusReason)
        }
    }

    SubscriptionDialogs {
        id: subscriptionDialogs

        profiles: page.profiles
        current: page.visible
    }

    NodeLinksDialog {
        id: nodeLinksDialog
        profiles: page.profiles
    }

    FileDialog {
        id: fileDialog

        title: qsTr("导入订阅文件")
        nameFilters: [qsTr("订阅文件 (*.yaml *.yml *.json *.txt)"), qsTr("所有文件 (*)")]
        onAccepted: page.profiles.importFile(selectedFile.toString())
    }
}
