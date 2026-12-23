import QtQuick

Rectangle {
    property bool on: false
    property alias label: caption.text

    width: Math.max(34, caption.implicitWidth + 18)
    height: 30
    radius: 8
    color: on ? "#3ddc97" : "#262b36"
    Behavior on color { ColorAnimation { duration: 90 } }

    Text {
        id: caption
        anchors.centerIn: parent
        color: parent.on ? "#0f1218" : "#6d7589"
        font.pixelSize: 12
        font.bold: parent.on
    }
}
