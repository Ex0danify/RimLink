import QtQuick
import QtQuick.Controls.Basic

// A light with the slider and the number that say when it comes on.
Column {
    id: step
    property int number: 1
    property int threshold: 0
    property int low: 0
    property int high: 100
    property int highest: 100  // what can be typed
    property int snap: 1
    property string unit: ""
    property alias hue: top.hue
    property alias lit: top.lit
    signal picked(Item light)
    signal moved(int value)

    spacing: 8

    LedLight {
        id: top
        anchors.horizontalCenter: parent.horizontalCenter
        Accessible.name: qsTrId("ledNumber").arg(step.number)
        onClicked: step.picked(top)
    }
    Slider {
        id: slider
        objectName: "threshold" + (step.number - 1)
        function follow() { value = Qt.binding(() => step.threshold) }
        function submit() {
            if (value !== step.threshold)
                step.moved(Math.round(value))
            follow()
        }
        anchors.horizontalCenter: parent.horizontalCenter
        orientation: Qt.Vertical
        height: 150
        from: step.low
        to: step.high
        stepSize: step.snap
        snapMode: Slider.SnapAlways
        value: step.threshold
        // a new range cuts the value
        onFromChanged: follow()
        onToChanged: follow()
        onPressedChanged: if (!pressed) submit()
        onMoved: if (!pressed) submit()
        Accessible.name: top.Accessible.name

        background: Rectangle {
            x: slider.leftPadding + slider.availableWidth / 2 - 2
            y: slider.topPadding
            width: 4
            height: slider.availableHeight
            radius: 2
            color: "#262b36"
            Rectangle {
                y: slider.visualPosition * parent.height
                width: parent.width
                height: parent.height - y
                radius: 2
                color: step.lit ? step.hue : "#6d7589"
            }
        }
        handle: Rectangle {
            x: slider.leftPadding + slider.availableWidth / 2 - 11
            y: slider.topPadding + slider.visualPosition * (slider.availableHeight - height)
            width: 22
            height: 10
            radius: 3
            color: "white"
            border.width: slider.visualFocus ? 2 : 0
            border.color: "#3ddc97"
        }
    }
    TextField {
        id: box
        objectName: "box" + (step.number - 1)
        function submit() {
            if (acceptableInput && Number(text) !== step.threshold)
                step.moved(Number(text))
            text = Qt.binding(() => String(Math.round(slider.value)))
        }
        width: 58
        height: 30
        horizontalAlignment: Text.AlignHCenter
        color: "white"
        font.pixelSize: 13
        selectByMouse: true
        inputMethodHints: Qt.ImhDigitsOnly
        validator: IntValidator { bottom: 0; top: step.highest }
        text: String(Math.round(slider.value))
        onAccepted: focus = false
        onActiveFocusChanged: if (!activeFocus) submit()
        background: Rectangle {
            color: "#12151b"
            radius: 6
            border.color: box.activeFocus ? "#3ddc97" : "#303644"
        }
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        color: "#8b93a7"
        font.pixelSize: 11
        text: step.unit
    }
}
