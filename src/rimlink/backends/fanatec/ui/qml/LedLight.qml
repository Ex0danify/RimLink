import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: light
    property color hue: "transparent"
    property bool lit: false

    implicitWidth: 26
    implicitHeight: 26
    opacity: enabled ? 1 : 0.55
    background: Rectangle {
        radius: width / 2
        color: light.lit ? light.hue : "#262b36"
        border.width: light.visualFocus || light.hovered ? 3 : 1
        border.color: light.lit || light.hovered ? "white" : "#6d7589"
    }
}
