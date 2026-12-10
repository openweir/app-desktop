import QtQuick

UiText {
    role: Theme.type.sectionLabel
    color: Theme.textSecondary
    leftPadding: 4
    rightPadding: 4
    elide: Text.ElideRight  // a section named after a proxy group
    Accessible.role: Accessible.Heading
    Accessible.name: text
}
