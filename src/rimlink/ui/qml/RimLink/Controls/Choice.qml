import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button
    property alias label: caption.text
    property bool selected: false

    implicitWidth: Math.max(44, caption.implicitWidth + 28)
    implicitHeight: 34
    opacity: enabled ? 1 : 0.45

    background: Rectangle {
        radius: 10
        color: button.selected ? "#3ddc97" : button.hovered ? "#303644" : "#262b36"
        border.width: button.visualFocus ? 2 : 0
        border.color: "white"
    }
    contentItem: Item {
        Text {
            id: caption
            anchors.centerIn: parent
            color: button.selected ? "#0f1218" : "white"
            font.pixelSize: 13
            font.bold: button.selected
        }
    }
    Accessible.name: caption.text
}
