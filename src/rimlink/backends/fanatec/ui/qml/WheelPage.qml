import QtQuick
import QtQuick.Layouts
import RimLink.Controls

GridLayout {
    id: page
    readonly property var now: bridge.state

    columns: 3
    rowSpacing: 16
    columnSpacing: 16

    function isLit(index) { return now.lit.indexOf(index) >= 0 }

    // where a joystick key sits: 101..108 and 201..216 run clockwise from the top
    function stickOffset(key) {
        if (key === "001")
            return Qt.point(0, 0)
        const ring = key.charAt(0) === "1" ? { count: 8, radius: 32 } : { count: 16, radius: 62 }
        const angle = (Number(key.slice(1)) - 1) * 2 * Math.PI / ring.count
        return Qt.point(Math.sin(angle) * ring.radius, -Math.cos(angle) * ring.radius)
    }

    Card {
        title: qsTrId("steeringAngle")
        Layout.fillWidth: true
        Layout.fillHeight: true

        Item {
            width: 180
            height: 180
            Rectangle {
                anchors.fill: parent
                radius: width / 2
                color: "transparent"
                border.color: "#3b4252"
                border.width: 12
                rotation: page.now.hasAngle ? page.now.angle : 0
                Behavior on rotation { SmoothedAnimation { velocity: 900 } }
                Rectangle { width: 8; height: 30; radius: 4; color: "#3ddc97"; x: parent.width / 2 - 4; y: -2 }
            }
            Text {
                anchors.centerIn: parent
                color: "white"
                font.pixelSize: 28
                text: page.now.hasAngle ? qsTrId("degrees").arg(Number(page.now.angle).toLocaleString(Qt.locale(), "f", 0))
                                        : "–"
            }
        }
    }

    Card {
        title: qsTrId("joystick")
        Layout.fillWidth: true
        Layout.fillHeight: true

        Rectangle {
            width: 150
            height: 150
            radius: 75
            color: "#12151b"
            Repeater {
                model: page.now.joystick
                Rectangle {
                    required property string modelData
                    readonly property point at: page.stickOffset(modelData)
                    width: 16
                    height: 16
                    radius: 8
                    color: "#3ddc97"
                    x: 67 + at.x
                    y: 67 + at.y
                }
            }
        }
    }

    Card {
        title: qsTrId("shiftersAndEncoders")
        Layout.fillWidth: true
        Layout.fillHeight: true

        Column {
            spacing: 10
            Row {
                spacing: 8
                Lamp { on: page.now.sdv; label: qsTrId("shiftDown") }
                Lamp { on: page.now.suv; label: qsTrId("shiftUp") }
            }
            Row {
                visible: page.now.hasDial
                spacing: 8
                Lamp { on: page.now.elv; label: "◀" }
                Lamp { on: page.now.erv; label: "▶" }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    color: "#8b93a7"
                    text: qsTrId("rotaryDial")
                }
            }
            Repeater {
                model: page.now.rotaries
                Row {
                    id: rotary
                    required property int modelData
                    readonly property string key: "r" + modelData
                    spacing: 8
                    Lamp { on: page.now[rotary.key + "lv"]; label: "◀" }
                    Lamp { on: page.now[rotary.key + "rv"]; label: "▶" }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        color: "#8b93a7"
                        text: qsTrId("encoderNumber").arg(rotary.modelData)
                    }
                }
            }
        }
    }

    Card {
        title: qsTrId("buttons")
        Layout.columnSpan: 3
        Layout.fillWidth: true

        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: 128
                // the numbers are HID button numbers, one above the index
                Lamp {
                    required property int index
                    on: page.isLit(index)
                    label: index + 1
                }
            }
        }
    }
}
