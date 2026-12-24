import QtQuick

// A simple wheel, the same for every model. Places on it go from 0 to 1.
Item {
    id: picture
    property real angle: 0
    property bool leftPaddle: false
    property bool rightPaddle: false
    readonly property real unit: Math.min(width, height)

    Item {
        width: picture.unit
        height: picture.unit
        anchors.centerIn: parent
        rotation: picture.angle
        Behavior on rotation { SmoothedAnimation { velocity: 900 } }

        component Paddle: Rectangle {
            property bool on: false
            width: picture.unit * 0.1
            height: picture.unit * 0.24
            y: picture.unit * 0.3
            radius: 8
            color: on ? "#3ddc97" : "#303644"
        }
        Paddle { x: picture.unit * 0.17; on: picture.leftPaddle }
        Paddle { x: picture.unit * 0.73; on: picture.rightPaddle }

        // spokes
        Rectangle {
            width: parent.width * 0.9
            height: parent.height * 0.13
            anchors.horizontalCenter: parent.horizontalCenter
            y: parent.height * 0.435
            color: "#2b313d"
        }
        Rectangle {
            width: parent.width * 0.13
            height: parent.height * 0.4
            anchors.horizontalCenter: parent.horizontalCenter
            y: parent.height * 0.54
            color: "#2b313d"
        }
        Rectangle {
            width: parent.width * 0.56
            height: parent.height * 0.44
            anchors.centerIn: parent
            radius: width * 0.16
            color: "#222733"
            border.color: "#3b4252"
        }
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: "transparent"
            border.color: "#3b4252"
            border.width: width * 0.075
        }
        Rectangle {
            width: parent.width * 0.035
            height: parent.width * 0.075
            anchors.horizontalCenter: parent.horizontalCenter
            color: "#3ddc97"
        }
    }
}
