pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Templates as T
import OpenWeir

// Signing in to an OpenWeir provider, in place on the 账号 page (DESIGN.md "服务商登录",
// docs/accounts.md §7.3): one step at a time, which ProviderSignInViewModel decides, under a
// heading that says what the step does, in a group with its buttons at the bottom. Errors go
// under the field they belong to, and into its description; what no field caused goes above
// the buttons. While a request runs, fields and buttons wait and Esc still cancels, which
// drops its answer. Enter runs the focused button, or the step's default one. A focus scope:
// the focus stays with the steps while their controls wait, so that Esc reaches them.
FocusScope {
    id: steps

    required property ProviderSignInViewModel signIn
    // Whether the steps can be put away: not on the first step while there is no account, as
    // they are all the page has then.
    property bool cancellable: true
    readonly property string step: signIn.step
    readonly property bool busy: signIn.busy
    readonly property bool emailCode: signIn.method === "email_code"
    readonly property bool webOnly: signIn.unavailable !== ""
    readonly property bool canCancel: cancellable || step !== "address"
    // Opened with the address filled in (an openweir://provider link, 重新登录…): 继续 has the
    // focus, so the user checks the address and goes on (docs/accounts.md §7.3).
    property bool startOnContinue: false
    readonly property T.AbstractButton defaultButton: step === "address" ? continueButton
        : step === "sign_in" ? (webOnly ? linkImportButton : signInButton)
        : step === "two_factor" ? verifyButton
        : step === "replace" ? cancelButton
        : step === "pick" ? useButton : doneButton

    // A flow starts, or one at its first step takes another address: the fields show it, and
    // the focus goes to the step.
    function open() {
        addressField.text = signIn.address
        startOnContinue = signIn.address !== ""
        for (const field of [identifierField, passwordField, emailField, codeField, twoFactorField])
            field.clear()
        Qt.callLater(focusStep)
    }

    function submit() {
        if (step === "address") {
            // With no account, the first step shows before any flow does.
            signIn.start()
            signIn.submitAddress(addressField.text)
        } else if (step === "sign_in" && emailCode) {
            signIn.signInEmailCode(emailField.text, codeField.text)
        } else if (step === "sign_in") {
            signIn.signInPassword(identifierField.text, passwordField.text)
        } else if (step === "two_factor") {
            signIn.verify(twoFactorField.text)
        }
    }

    function activate(focused: Item) {
        const button = focused as T.AbstractButton
        if (button && button.enabled && Focus.within(button, steps))
            button.click()
        else if (defaultButton.enabled)
            defaultButton.click()
    }

    // The control a step starts on: a field with an error first, then the one to fill in.
    function stepFocus(): Item {
        switch (step) {
        case "address":
            return startOnContinue && signIn.addressError === "" ? continueButton : addressField
        case "sign_in":
            if (webOnly)
                return linkImportButton
            if (emailCode)
                return signIn.codeSent && signIn.emailError === "" ? codeField : emailField
            if (signIn.passwordError === "" && (signIn.identifierError !== "" || identifierField.text.trim() === ""))
                return identifierField
            return passwordField
        case "two_factor":
            return twoFactorField
        case "replace":
            return cancelButton
        case "pick":
            return picker
        default:
            return doneButton
        }
    }

    // Focus goes to the step's control as the step shows, and back to it after a request:
    // fields and buttons that waited have given their focus up. A field with an error has
    // its text selected, to be typed over.
    function focusStep() {
        if (!visible)
            return
        const item = stepFocus()
        if (!item || !item.visible || !item.enabled)
            return
        item.forceActiveFocus(Qt.OtherFocusReason)
        const field = item as AppTextField
        if (field?.error)
            field.selectAll()
        if (item === picker)
            picker.reveal(picker.selectedIndex())
    }

    function pickMethod(method: string) {
        // The email typed to sign in with a password is the one to send a code to.
        if (method === "email_code" && emailField.text === "" && identifierField.text.indexOf("@") > 0)
            emailField.text = identifierField.text.trim()
        signIn.setMethod(method)
        Qt.callLater(focusStep)
    }

    implicitWidth: column.implicitWidth
    implicitHeight: column.implicitHeight
    onStepChanged: {
        if (step === "two_factor")
            twoFactorField.clear()
        if (step !== "address")
            startOnContinue = false
        Qt.callLater(focusStep)
    }
    onBusyChanged: {
        if (!busy)
            Qt.callLater(focusStep)
    }
    Keys.onEscapePressed: event => {
        event.accepted = canCancel
        if (canCancel)
            signIn.cancel()
    }

    Connections {
        target: steps.signIn

        function onCloseRequested() {
            passwordField.clear()
            codeField.clear()
            twoFactorField.clear()
        }
    }

    ColumnLayout {
        id: column

        width: steps.width
        spacing: Theme.space2

        // 登录服务商, 登录「示例服务商」, 两步验证, …
        UiText {
            Layout.fillWidth: true
            leftPadding: 4
            rightPadding: 4
            text: steps.signIn.title
            role: Theme.type.headline
            elide: Text.ElideMiddle
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }

        Group {
            Layout.fillWidth: true

            ColumnLayout {
                Layout.fillWidth: true
                Layout.margins: Theme.space4
                spacing: Theme.space4
                Keys.onReturnPressed: steps.activate(Window.activeFocusItem)
                Keys.onEnterPressed: steps.activate(Window.activeFocusItem)

                // 1 服务商地址
                Field {
                    visible: steps.step === "address"
                    label: qsTr("服务商地址")
                    error: steps.signIn.addressError

                    AppTextField {
                        id: addressField

                        Layout.fillWidth: true
                        enabled: !steps.busy
                        placeholderText: "https://example.com"
                        inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
                        error: steps.signIn.addressError !== ""
                        Accessible.name: qsTr("服务商地址")
                        Accessible.description: steps.signIn.addressError
                        onTextEdited: steps.startOnContinue = false
                    }
                }

                // 2 登录「示例服务商」
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: steps.step === "sign_in"
                    spacing: Theme.space4

                    UiText {
                        Layout.fillWidth: true
                        text: steps.signIn.host
                        role: Theme.type.caption
                        color: Theme.textMuted
                        elide: Text.ElideMiddle
                    }

                    SegmentedControl {
                        visible: steps.signIn.methodOptions.length > 0
                        enabled: !steps.busy
                        options: steps.signIn.methodOptions
                        current: steps.signIn.method
                        accessibleName: qsTr("登录方式")
                        onPicked: value => steps.pickMethod(value)
                    }

                    // The provider signs in on its web pages only: why, and 从链接导入 below.
                    AccessibleText {
                        Layout.fillWidth: true
                        visible: steps.webOnly
                        text: steps.signIn.unavailable
                        role: Theme.type.bodySm
                        color: Theme.textSecondary
                        wrapMode: Text.Wrap
                    }

                    Field {
                        visible: !steps.webOnly && !steps.emailCode
                        label: steps.signIn.identifierLabel
                        error: steps.signIn.identifierError

                        AppTextField {
                            id: identifierField

                            Layout.fillWidth: true
                            enabled: !steps.busy
                            inputMethodHints: Qt.ImhEmailCharactersOnly | Qt.ImhNoAutoUppercase
                            error: steps.signIn.identifierError !== ""
                            Accessible.name: steps.signIn.identifierLabel
                            Accessible.description: steps.signIn.identifierError
                        }
                    }

                    Field {
                        visible: !steps.webOnly && !steps.emailCode
                        label: qsTr("密码")
                        error: steps.signIn.passwordError

                        AppTextField {
                            id: passwordField

                            Layout.fillWidth: true
                            enabled: !steps.busy
                            echoMode: TextInput.Password
                            inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                            error: steps.signIn.passwordError !== ""
                            Accessible.name: qsTr("密码")
                            Accessible.description: steps.signIn.passwordError
                        }
                    }

                    Field {
                        visible: !steps.webOnly && steps.emailCode
                        label: qsTr("邮箱")
                        error: steps.signIn.emailError

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2

                            AppTextField {
                                id: emailField

                                Layout.fillWidth: true
                                enabled: !steps.busy
                                inputMethodHints: Qt.ImhEmailCharactersOnly | Qt.ImhNoAutoUppercase
                                error: steps.signIn.emailError !== ""
                                Accessible.name: qsTr("邮箱")
                                Accessible.description: steps.signIn.emailError
                                // Enter sends the code until there is one to sign in with.
                                onAccepted: {
                                    if (!steps.signIn.codeSent)
                                        steps.signIn.sendCode(text)
                                }
                            }

                            // 发送验证码, then 重新发送（42） for a minute; the seconds keep their width.
                            AppButton {
                                variant: "compact"
                                text: steps.signIn.sendLabel
                                font.features: ({
                                        "tnum": 1
                                    })
                                enabled: !steps.busy && steps.signIn.resendSeconds === 0 && emailField.text.trim() !== ""
                                onClicked: steps.signIn.sendCode(emailField.text)
                            }
                        }
                    }

                    Field {
                        visible: !steps.webOnly && steps.emailCode && steps.signIn.codeSent
                        label: qsTr("验证码")
                        error: steps.signIn.codeError

                        AppTextField {
                            id: codeField

                            Layout.fillWidth: true
                            enabled: !steps.busy
                            inputMethodHints: Qt.ImhDigitsOnly | Qt.ImhNoPredictiveText
                            // As long as the provider's codes, and the spaces a pasted one brings.
                            validator: RegularExpressionValidator {
                                regularExpression: new RegExp(`\\s*\\S{0,${steps.signIn.codeLength}}\\s*`)
                            }
                            error: steps.signIn.codeError !== ""
                            Accessible.name: qsTr("验证码")
                            Accessible.description: steps.signIn.codeError
                        }
                    }
                }

                // 3 两步验证
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: steps.step === "two_factor"
                    spacing: Theme.space4

                    AccessibleText {
                        Layout.fillWidth: true
                        text: steps.signIn.message
                        role: Theme.type.bodySm
                        color: Theme.textSecondary
                        wrapMode: Text.Wrap
                    }

                    Field {
                        label: qsTr("验证码")
                        error: steps.signIn.twoFactorError

                        AppTextField {
                            id: twoFactorField

                            Layout.fillWidth: true
                            enabled: !steps.busy
                            inputMethodHints: Qt.ImhDigitsOnly | Qt.ImhNoPredictiveText
                            error: steps.signIn.twoFactorError !== ""
                            Accessible.name: qsTr("验证码")
                            Accessible.description: steps.signIn.twoFactorError
                        }
                    }
                }

                // 替换「a@example.com」？ and 这个账户还没有订阅: a sentence each.
                AccessibleText {
                    Layout.fillWidth: true
                    visible: steps.step === "replace" || steps.step === "empty"
                    text: steps.signIn.message
                    role: Theme.type.bodySm
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                }

                // 5 选择要使用的订阅: one Tab stop; ↑ ↓ move the choice past the subscriptions that
                // cannot be used, whose 续费 buttons follow the list in the Tab order. The focus stays
                // on the list, so screen readers are told the row the choice moves to. No FocusScope:
                // Tab back to the list would hand its focus on to the 续费 last focused.
                Item {
                    id: picker

                    readonly property var rows: steps.signIn.subscriptions

                    function selectedIndex(): int {
                        return rows.findIndex(row => row.remoteId === steps.signIn.selected)
                    }

                    function move(delta: int) {
                        for (let i = selectedIndex() + delta; i >= 0 && i < rows.length; i += delta) {
                            if (!rows[i].usable)
                                continue
                            steps.signIn.select(rows[i].remoteId)
                            reveal(i)
                            ScreenReader.announce(picker, ScreenReader.join([rows[i].name, rows[i].status, rows[i].details]))
                            return
                        }
                    }

                    // Scrolls the list so that row `index` shows whole.
                    function reveal(index: int) {
                        if (index < 0)
                            return
                        const top = index * Theme.rowDouble
                        if (top < pickerView.contentY)
                            pickerView.contentY = top
                        else if (top + Theme.rowDouble > pickerView.contentY + pickerView.height)
                            pickerView.contentY = top + Theme.rowDouble - pickerView.height
                    }

                    Layout.fillWidth: true
                    // Five rows at most; more scroll inside the box.
                    Layout.preferredHeight: Math.min(Math.max(rows.length, 1), 5) * Theme.rowDouble + 2
                    visible: steps.step === "pick"
                    enabled: !steps.busy
                    activeFocusOnTab: true
                    Accessible.role: Accessible.List
                    Accessible.name: qsTr("订阅")
                    // The arrows are the list's own, not its 续费 buttons'.
                    Keys.onUpPressed: event => {
                        event.accepted = Window.activeFocusItem === picker
                        if (event.accepted)
                            move(-1)
                    }
                    Keys.onDownPressed: event => {
                        event.accepted = Window.activeFocusItem === picker
                        if (event.accepted)
                            move(1)
                    }

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radiusSm
                        color: Theme.surface
                        border.width: 1
                        border.color: Theme.border

                        FocusRing {
                            targetRadius: Theme.radiusSm
                            visible: picker.activeFocus
                        }
                    }

                    Flickable {
                        id: pickerView

                        anchors.fill: parent
                        anchors.margins: 1
                        clip: true
                        contentHeight: pickerColumn.height
                        boundsBehavior: Flickable.StopAtBounds

                        ScrollBar.vertical: ScrollBar {}

                        Column {
                            id: pickerColumn

                            width: pickerView.width

                            Repeater {
                                model: picker.rows

                                delegate: Item {
                                    id: row

                                    required property var modelData
                                    required property int index
                                    readonly property bool usable: modelData.usable
                                    readonly property bool chosen: modelData.remoteId === steps.signIn.selected

                                    width: pickerColumn.width
                                    height: Theme.rowDouble

                                    // The row itself: chosen by a click, never a Tab stop of its own.
                                    AbstractButton {
                                        id: choice

                                        anchors.fill: parent
                                        focusPolicy: Qt.NoFocus
                                        enabled: row.usable
                                        checkable: false
                                        checked: row.chosen  // what screen readers hear
                                        Accessible.role: Accessible.RadioButton
                                        Accessible.name: row.modelData.name
                                        Accessible.description: ScreenReader.join([row.modelData.status, row.modelData.details])
                                        onClicked: {
                                            steps.signIn.select(row.modelData.remoteId)
                                            picker.forceActiveFocus(Qt.MouseFocusReason)
                                        }

                                        background: Rectangle {
                                            color: row.chosen && picker.activeFocus ? Theme.surfaceSelected
                                                : choice.hovered ? Theme.surfaceSubtle : Theme.surface

                                            Rectangle {
                                                visible: row.index > 0
                                                width: parent.width
                                                height: 1
                                                color: Theme.divider
                                            }
                                        }
                                    }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: Theme.space4
                                        anchors.rightMargin: Theme.space4
                                        spacing: Theme.space3

                                        // No ring for one that cannot be chosen; its place stays, so
                                        // the names line up.
                                        Item {
                                            implicitWidth: 18
                                            implicitHeight: 18

                                            RadioMark {
                                                visible: row.usable
                                                checked: row.chosen
                                            }
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 0

                                            UiText {
                                                Layout.fillWidth: true
                                                text: row.modelData.name
                                                role: row.chosen ? Theme.type.bodyMdStrong : Theme.type.bodyMd
                                                color: row.usable ? Theme.text : Theme.textMuted
                                                elide: Text.ElideRight
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 0

                                                UiText {
                                                    text: row.modelData.status
                                                    role: Theme.type.caption
                                                    color: row.modelData.tone === "danger" ? Theme.dangerText
                                                        : row.modelData.tone === "warning" ? Theme.warningText : Theme.textMuted
                                                }

                                                UiText {
                                                    Layout.fillWidth: true
                                                    visible: row.modelData.details !== ""
                                                    text: " · " + row.modelData.details
                                                    role: Theme.type.caption
                                                    color: Theme.textMuted
                                                    elide: Text.ElideRight
                                                }
                                            }
                                        }

                                        ExternalButton {
                                            visible: !row.usable
                                            variant: "compact"
                                            text: qsTr("续费")
                                            accessibleName: qsTr("续费 %1").arg(row.modelData.name)
                                            onClicked: steps.signIn.renew(row.modelData.remoteId)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    ScrollToFocus {
                        flickable: pickerView
                    }
                }

                // What no field caused, such as no connection to the provider.
                AccessibleText {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: steps.signIn.error
                    role: Theme.type.caption
                    color: Theme.dangerText
                    wrapMode: Text.Wrap
                }

                // 上一步 apart at the left end; the others at the right, in the platform's order
                // (DESIGN.md "对话框").
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: Theme.space1
                    spacing: Theme.space2

                    AppButton {
                        text: qsTr("上一步")
                        visible: steps.step === "sign_in" || steps.step === "two_factor"
                        enabled: !steps.busy
                        onClicked: steps.signIn.back()
                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    RowLayout {
                        layoutDirection: Qt.platform.os === "windows" ? Qt.RightToLeft : Qt.LeftToRight
                        spacing: Theme.space2

                        AppButton {
                            id: cancelButton

                            text: qsTr("取消")
                            visible: steps.canCancel && ["address", "sign_in", "two_factor", "replace"].includes(steps.step)
                            // A replace is destructive: 取消 is its default (DESIGN.md "破坏性确认框").
                            variant: steps.step === "replace" ? "primary" : "secondary"
                            enabled: !steps.busy
                            onClicked: steps.signIn.cancel()
                        }

                        AppButton {
                            text: qsTr("稍后")
                            visible: steps.step === "pick"
                            enabled: !steps.busy
                            onClicked: steps.signIn.later()
                        }

                        ExternalButton {
                            text: qsTr("选购套餐")
                            visible: steps.step === "empty"
                            onClicked: steps.signIn.browsePlans()
                        }

                        AppButton {
                            id: continueButton

                            text: steps.busy ? qsTr("正在检查…") : qsTr("继续")
                            visible: steps.step === "address"
                            variant: "primary"
                            enabled: !steps.busy && addressField.text.trim() !== ""
                            onClicked: steps.submit()
                        }

                        AppButton {
                            id: signInButton

                            text: steps.busy && !steps.signIn.sending ? qsTr("正在登录…") : qsTr("登录")
                            visible: steps.step === "sign_in" && !steps.webOnly
                            variant: "primary"
                            enabled: !steps.busy && (steps.emailCode
                                ? steps.signIn.codeSent && emailField.text.trim() !== "" && codeField.text.trim() !== ""
                                : identifierField.text.trim() !== "" && passwordField.text !== "")
                            onClicked: steps.submit()
                        }

                        AppButton {
                            id: linkImportButton

                            text: qsTr("从链接导入")
                            visible: steps.step === "sign_in" && steps.webOnly
                            variant: "primary"
                            enabled: !steps.busy
                            onClicked: steps.signIn.importFromLink()
                        }

                        AppButton {
                            id: verifyButton

                            text: steps.busy ? qsTr("正在验证…") : qsTr("验证")
                            visible: steps.step === "two_factor"
                            variant: "primary"
                            enabled: !steps.busy && twoFactorField.text.trim() !== ""
                            onClicked: steps.submit()
                        }

                        AppButton {
                            text: steps.busy ? qsTr("正在替换…") : qsTr("替换")
                            visible: steps.step === "replace"
                            variant: "destructive"
                            enabled: !steps.busy
                            onClicked: steps.signIn.confirmReplace()
                        }

                        AppButton {
                            id: useButton

                            text: steps.busy ? qsTr("正在应用…") : qsTr("使用")
                            visible: steps.step === "pick"
                            variant: "primary"
                            enabled: steps.signIn.canUse
                            onClicked: steps.signIn.use()
                        }

                        AppButton {
                            id: doneButton

                            text: qsTr("完成")
                            visible: steps.step === "empty"
                            variant: "primary"
                            onClicked: steps.signIn.later()
                        }
                    }
                }
            }
        }

    }

    // A labelled field (DESIGN.md "条件编辑表单"): the label 6px above the control, the error
    // under it in input-error.
    component Field: ColumnLayout {
        id: field

        property string label
        property string error
        default property alias control: holder.data

        Layout.fillWidth: true
        spacing: 6

        UiText {
            text: field.label
            role: Theme.type.caption
            color: Theme.textTertiary
        }

        ColumnLayout {
            id: holder

            Layout.fillWidth: true
            spacing: 0
        }

        AccessibleText {
            Layout.fillWidth: true
            visible: text !== ""
            text: field.error
            role: Theme.type.caption
            color: Theme.dangerText
            wrapMode: Text.Wrap
        }
    }
}
