import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// Emits moved on release and keeps showing value until the owner changes it.
GridLayout {
    id: row
    property alias label: caption.text
    property real value: 0
    property real low: 0
    property real high: 100
    property real step: 1
    property int numberWidth: 56
    // a special value one step above the highest number
    property bool hasTop: false
    property string topText: ""
    property var format: number => String(number)
    readonly property real shown: hasTop && slider.value > high ? topValue : slider.value
    property real topValue: high
    signal moved(real value)
    signal dragged(real value)

    function submit() {
        if (shown !== value)
            moved(shown)
        slider.value = Qt.binding(() => row.position())
    }
    function position() { return hasTop && value >= topValue ? high + step : value }

    columns: 2
    columnSpacing: 12
    rowSpacing: 0
    opacity: enabled ? 1 : 0.55

    Text {
        id: caption
        Layout.columnSpan: 2
        Layout.fillWidth: true
        color: "white"
        font.pixelSize: 13
        elide: Text.ElideRight
    }
    Slider {
        id: slider
        Layout.fillWidth: true
        from: row.low
        to: row.hasTop ? row.high + row.step : row.high
        stepSize: row.step
        snapMode: Slider.SnapAlways
        value: row.position()
        // a new range cuts the value, so take it from the owner again
        onFromChanged: value = Qt.binding(() => row.position())
        onToChanged: value = Qt.binding(() => row.position())
        onPressedChanged: if (!pressed) row.submit()
        onMoved: pressed ? row.dragged(row.shown) : row.submit()
        Accessible.name: caption.text

        background: Rectangle {
            x: slider.leftPadding
            y: slider.topPadding + slider.availableHeight / 2 - 3
            width: slider.availableWidth
            height: 6
            radius: 3
            color: "#262b36"
            Rectangle {
                width: slider.visualPosition * parent.width
                height: parent.height
                radius: 3
                color: "#3ddc97"
            }
        }
        handle: Rectangle {
            x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
            y: slider.topPadding + slider.availableHeight / 2 - 9
            width: 18
            height: 18
            radius: 9
            color: "white"
            border.width: slider.visualFocus ? 3 : 0
            border.color: "#3ddc97"
        }
    }
    Text {
        Layout.preferredWidth: row.numberWidth
        horizontalAlignment: Text.AlignRight
        color: "#c6ccda"
        font.pixelSize: 13
        text: row.hasTop && row.shown >= row.topValue ? row.topText : row.format(row.shown)
    }
}
