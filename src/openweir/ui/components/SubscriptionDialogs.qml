pragma ComponentBehavior: Bound
import QtQuick
import OpenWeir

// The dialogs a page's subscription menus open (SubscriptionList): 编辑信息…, 编辑覆写…, and
// the confirmations of 删除 and 退出「示例服务商」. A page has one set, which outlives its lists,
// and opens a dialog for what one of its own menus asked: ProfilesViewModel answers every page
// alike. What no menu asked for, such as the view model's own request, the shown page opens.
Item {
    id: dialogs

    required property ProfilesViewModel profiles
    // What was asked last: "edit", "remove", "signOut" or "override", "" once answered; the
    // list whose menu asked, and the control that gets the focus back.
    property string asked
    property SubscriptionList asker
    property Item trigger
    property int triggerReason: Qt.OtherFocusReason
    // Whether the page is the one on show, which opens what no page's menu asked for.
    property bool current: false

    function ask(what: string, list: SubscriptionList, from: Item, reason: int) {
        asked = what
        asker = list
        trigger = from
        triggerReason = reason
    }

    // A row that went held the focus: a confirmation still closing hands it to `next` instead.
    function handFocus(next: Item): bool {
        const closing = removeDialog.visible ? removeDialog : signOutDialog.visible ? signOutDialog : null
        if (closing)
            closing.returnFocusTo = next
        return closing !== null
    }

    // Whether a confirmation still closing gives the focus back into `item`.
    function returnsInto(item: Item): bool {
        return [removeDialog, signOutDialog].some(dialog => dialog.visible && Focus.within(dialog.returnFocusTo, item))
    }

    function answered(what: string): bool {
        if (asked === what) {
            asked = ""
            return true
        }
        if (asked !== "" || !current)
            return false
        trigger = null
        triggerReason = Qt.OtherFocusReason
        return true
    }

    visible: false

    Connections {
        target: dialogs.profiles

        function onEditOpened() {
            if (dialogs.answered("edit"))
                profileDialog.showFor(dialogs.trigger, dialogs.triggerReason)
        }

        function onEditSaved() {
            profileDialog.close()
        }

        function onRemovalRequested() {
            if (dialogs.answered("remove"))
                removeDialog.showFor(dialogs.trigger, dialogs.triggerReason)
        }

        function onSignOutRequested() {
            if (dialogs.answered("signOut"))
                signOutDialog.showFor(dialogs.trigger, dialogs.triggerReason)
        }

        function onOverrideOpened() {
            if (dialogs.answered("override"))
                overrideDialog.showFor(dialogs.trigger, dialogs.triggerReason)
        }

        function onOverrideSaved() {
            overrideDialog.close()
        }
    }

    ConfirmDialog {
        id: removeDialog

        title: dialogs.profiles.removalTitle
        message: dialogs.profiles.removalText
        confirmText: qsTr("删除")
        destructive: true
        onAccepted: {
            dialogs.asker?.confirmed("remove")
            dialogs.profiles.confirmRemove()
        }
        onRejected: dialogs.profiles.cancelRemove()
    }

    ConfirmDialog {
        id: signOutDialog

        title: dialogs.profiles.signOutTitle
        message: dialogs.profiles.signOutText
        confirmText: qsTr("退出登录")
        destructive: true
        onAccepted: {
            dialogs.asker?.confirmed("signOut")
            dialogs.profiles.confirmSignOut()
        }
        onRejected: dialogs.profiles.cancelSignOut()
    }

    OverrideDialog {
        id: overrideDialog

        profiles: dialogs.profiles
    }

    ProfileDialog {
        id: profileDialog

        profiles: dialogs.profiles
    }
}
