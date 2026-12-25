import QtQuick
import QtQuick.Layouts
import RimLink.Controls

// A switch, the lights that show up and how fast they blink.
ColumnLayout {
    id: pattern
    property bool on: false
    property var colours: []
    property var hues: []
    property var intervals: [0]
    property int interval: 0
    property string prefix: ""
    signal switched(bool on)
    signal picked(Item light, int index)
    signal intervalMoved(int value)
    default property alias content: extra.data

    spacing: 12

    RowLayout {
        spacing: 8
        Choice {
            label: pattern.on ? qsTrId("flashOn") : qsTrId("flashOff")
            selected: pattern.on
            onClicked: pattern.switched(!pattern.on)
        }
        Item { Layout.fillWidth: true }
        Repeater {
            model: pattern.colours.length
            LedLight {
                id: light
                required property int index
                objectName: pattern.prefix + index
                enabled: pattern.on
                lit: !!pattern.colours[index]
                hue: pattern.hues[pattern.colours[index] ?? 0]
                Accessible.name: qsTrId("ledNumber").arg(index + 1)
                onClicked: pattern.picked(light, index)
            }
        }
    }
    ColumnLayout {
        id: extra
        visible: children.length > 0
        Layout.fillWidth: true
    }
    ValueSlider {
        Layout.fillWidth: true
        enabled: pattern.on
        label: qsTrId("flashInterval")
        numberWidth: 76
        high: pattern.intervals.length - 1
        value: Math.max(0, pattern.intervals.indexOf(pattern.interval))
        format: at => pattern.intervals[at] ? qsTrId("milliseconds").arg(pattern.intervals[at])
                                            : qsTrId("flashStatic")
        onMoved: at => pattern.intervalMoved(pattern.intervals[Math.round(at)])
    }
}
