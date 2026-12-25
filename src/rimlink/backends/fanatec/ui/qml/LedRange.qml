import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// Which part of all revs the RPM sliders cover.
RowLayout {
    id: row
    property int low: 0
    property int high: 20000
    readonly property int smallest: 500
    signal lowMoved(int value)
    signal highMoved(int value)

    spacing: 12

    Text { color: "white"; font.pixelSize: 13; text: qsTrId("rpmRange") }
    RangeSlider {
        id: slider
        objectName: "rpmRange"
        function submit() {
            const low = Math.round(Math.min(first.value, 20000 - row.smallest))
            const high = Math.round(Math.max(second.value, low + row.smallest))
            const isLowMoved = low !== row.low, isHighMoved = high !== row.high
            const isUp = high > row.high
            // in this order the range is never empty in between
            if (isUp)
                row.highMoved(high)
            if (isLowMoved)
                row.lowMoved(low)
            if (isHighMoved && !isUp)
                row.highMoved(high)
            follow()
        }
        function follow() {
            first.value = Qt.binding(() => row.low)
            second.value = Qt.binding(() => row.high)
        }
        Layout.fillWidth: true
        from: 0
        to: 20000
        stepSize: 250
        snapMode: RangeSlider.SnapAlways
        first.value: row.low
        second.value: row.high
        first.onPressedChanged: if (!first.pressed) submit()
        second.onPressedChanged: if (!second.pressed) submit()
        first.onMoved: if (!first.pressed) submit()
        second.onMoved: if (!second.pressed) submit()
        Accessible.name: qsTrId("rpmRange")

        background: Rectangle {
            x: slider.leftPadding
            y: slider.topPadding + slider.availableHeight / 2 - 3
            width: slider.availableWidth
            height: 6
            radius: 3
            color: "#262b36"
            Rectangle {
                x: slider.first.visualPosition * parent.width
                width: slider.second.visualPosition * parent.width - x
                height: parent.height
                radius: 3
                color: "#3ddc97"
            }
        }
        first.handle: Rectangle {
            x: slider.leftPadding + slider.first.visualPosition * (slider.availableWidth - width)
            y: slider.topPadding + slider.availableHeight / 2 - 9
            width: 18
            height: 18
            radius: 9
            color: "white"
        }
        second.handle: Rectangle {
            x: slider.leftPadding + slider.second.visualPosition * (slider.availableWidth - width)
            y: slider.topPadding + slider.availableHeight / 2 - 9
            width: 18
            height: 18
            radius: 9
            color: "white"
        }
    }
    Text {
        Layout.preferredWidth: 100
        horizontalAlignment: Text.AlignRight
        color: "#c6ccda"
        font.pixelSize: 13
        text: qsTrId("fromTo").arg(Math.round(slider.first.value)).arg(Math.round(slider.second.value))
    }
}
