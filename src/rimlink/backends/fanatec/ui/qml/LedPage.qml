import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import RimLink.Controls

Flickable {
    id: page
    readonly property var now: bridge.state.leds
    readonly property var settings: now.settings
    readonly property var hues: bridge.state.palette
    readonly property bool ready: now.steps > 0
    property int revs: 0
    readonly property string wheel: bridge.state.rimName
    onWheelChanged: revs = 0
    onNowChanged: if (now.error === "writeFailed") revs = 0
    readonly property var notes: ({
        noLeds: qsTrId("ledsNone"), noAccess: qsTrId("tuningNoAccess"), untested: qsTrId("ledsUntested")
    })
    readonly property var errors: ({
        saveFailed: qsTrId("ledsSaveFailed"), writeFailed: qsTrId("ledsWriteFailed")
    })

    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function change(name, value, light) {
        const values = { Name: name, Value: Math.round(value) }
        if (light !== undefined)
            values.Light = light
        bridge.act("RevLedsChange", values)
    }
    function tryRevs(value) {
        const rounded = Math.round(value)
        if (rounded !== revs) {
            revs = rounded
            bridge.act("RevLedsTry", { Revs: rounded })
        }
    }
    function pick(light, list, index) {
        if (now.choices > 0) {
            picker.list = list
            picker.index = index
            picker.parent = light
            picker.open()
        } else {
            change(list, settings[list][index] ? 0 : 1, index)
        }
    }

    component Light: AbstractButton {
        id: light
        property int colour: 0
        implicitWidth: 26
        implicitHeight: 26
        background: Rectangle {
            radius: width / 2
            color: light.colour ? page.hues[light.colour] : "#262b36"
            border.width: light.visualFocus || light.hovered ? 3 : 1
            border.color: light.colour || light.hovered ? "white" : "#6d7589"
        }
    }

    Popup {
        id: picker
        property string list: ""
        property int index: 0
        y: parent ? parent.height + 6 : 0
        margins: 8
        padding: 10
        background: Rectangle { color: "#262b36"; radius: 10; border.color: "#6d7589" }
        contentItem: Grid {
            columns: 7
            spacing: 8
            Repeater {
                model: page.now.choices + 1
                Light {
                    required property int index
                    colour: index
                    onClicked: {
                        page.change(picker.list, index, picker.index)
                        picker.close()
                    }
                }
            }
        }
    }

    ColumnLayout {
        id: column
        width: page.width
        spacing: 16

        Text {
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#ff7a7a"
            text: page.errors[page.now.error] || ""
        }
        RowLayout {
            visible: note.text !== ""
            Layout.fillWidth: true
            spacing: 12
            Text {
                id: note
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#ffb454"
                text: page.notes[page.now.blocked] || ""
            }
            Choice {
                visible: page.now.blocked === "untested"
                label: qsTrId("allowLeds")
                onClicked: bridge.act("RevLedsAllow", {})
            }
        }

        RowLayout {
            visible: page.ready
            spacing: 8
            Choice {
                label: page.settings.enabled ? qsTrId("ledsEnabled") : qsTrId("ledsDisabled")
                selected: !!page.settings.enabled
                onClicked: page.change("enabled", page.settings.enabled ? 0 : 1)
            }
            Choice {
                label: qsTrId("resetToDefault")
                onClicked: bridge.act("RevLedsReset", {})
            }
        }

        Card {
            visible: page.ready
            title: qsTrId("tryLeds")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12
                RowLayout {
                    spacing: 10
                    Repeater {
                        model: page.now.lamps
                        Rectangle {
                            required property int index
                            readonly property int colour: page.now.shown[index] || 0
                            implicitWidth: 20
                            implicitHeight: 20
                            radius: 10
                            color: colour ? page.hues[colour] : "#262b36"
                        }
                    }
                    Item { Layout.fillWidth: true }
                    Choice {
                        label: qsTrId("testLeds")
                        enabled: page.now.blocked === "" && !page.now.testing
                        onClicked: bridge.act("RevLedsTest", {})
                    }
                }
                ValueSlider {
                    objectName: "fakeRevs"
                    Layout.fillWidth: true
                    enabled: page.now.blocked === ""
                    label: qsTrId("fakeRevs")
                    value: page.revs
                    format: number => qsTrId("percent").arg(number)
                    onDragged: value => page.tryRevs(value)
                    onMoved: value => page.tryRevs(value)
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#8b93a7"
                    text: qsTrId("tryHint")
                }
            }
        }

        Card {
            visible: page.ready
            title: qsTrId("ledThresholds")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12

                Row {
                    spacing: 14
                    Repeater {
                        model: page.now.steps
                        Column {
                            id: step
                            required property int index
                            readonly property int threshold: page.settings.thresholds
                                                             ? page.settings.thresholds[index] ?? 0 : 0
                            readonly property int colour: page.settings.colours
                                                          ? page.settings.colours[index] ?? 0 : 0
                            spacing: 8

                            Light {
                                id: top
                                anchors.horizontalCenter: parent.horizontalCenter
                                colour: step.colour
                                Accessible.name: qsTrId("ledNumber").arg(step.index + 1)
                                onClicked: page.pick(top, "colours", step.index)
                            }
                            Slider {
                                id: slider
                                objectName: "threshold" + step.index
                                function submit() {
                                    if (value !== step.threshold)
                                        page.change("thresholds", value, step.index)
                                    value = Qt.binding(() => step.threshold)
                                }
                                anchors.horizontalCenter: parent.horizontalCenter
                                orientation: Qt.Vertical
                                height: 150
                                from: 0
                                to: 100
                                stepSize: 1
                                snapMode: Slider.SnapAlways
                                value: step.threshold
                                onPressedChanged: if (!pressed) submit()
                                onMoved: if (!pressed) submit()
                                Accessible.name: qsTrId("ledNumber").arg(step.index + 1)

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
                                        color: step.colour ? page.hues[step.colour] : "#6d7589"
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
                                objectName: "box" + step.index
                                function submit() {
                                    if (acceptableInput && Number(text) !== step.threshold)
                                        page.change("thresholds", Number(text), step.index)
                                    text = Qt.binding(() => String(Math.round(slider.value)))
                                }
                                width: 48
                                height: 30
                                horizontalAlignment: Text.AlignHCenter
                                color: "white"
                                font.pixelSize: 13
                                selectByMouse: true
                                inputMethodHints: Qt.ImhDigitsOnly
                                validator: IntValidator { bottom: 0; top: 100 }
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
                                text: qsTrId("percentSign")
                            }
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#8b93a7"
                    text: [qsTrId("ledThresholdHint"),
                           page.now.choices ? qsTrId("ledColourHint") : qsTrId("ledSwitchHint"),
                           page.now.steps !== page.now.lamps ? qsTrId("ledStageHint") : ""].join(" ")
                }
                ValueSlider {
                    visible: page.now.hasBrightness
                    Layout.fillWidth: true
                    label: qsTrId("brightness")
                    low: 10
                    step: 5
                    value: page.settings.brightness ?? 100
                    format: number => qsTrId("percent").arg(number)
                    onMoved: value => page.change("brightness", value)
                }
            }
        }

        Card {
            visible: page.ready
            title: qsTrId("rpmFlash")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12
                RowLayout {
                    spacing: 8
                    Choice {
                        label: page.settings.flash ? qsTrId("flashOn") : qsTrId("flashOff")
                        selected: !!page.settings.flash
                        onClicked: page.change("flash", page.settings.flash ? 0 : 1)
                    }
                    Item { Layout.fillWidth: true }
                    Repeater {
                        model: page.now.lamps
                        Light {
                            id: flashLight
                            objectName: "flash" + index
                            required property int index
                            enabled: !!page.settings.flash
                            colour: page.settings.flashColours ? page.settings.flashColours[index] ?? 0 : 0
                            Accessible.name: qsTrId("ledNumber").arg(index + 1)
                            onClicked: page.pick(flashLight, "flashColours", index)
                        }
                    }
                }
                ValueSlider {
                    Layout.fillWidth: true
                    enabled: !!page.settings.flash
                    label: qsTrId("flashFrom")
                    value: page.settings.flashFrom ?? 0
                    format: number => qsTrId("percent").arg(number)
                    onMoved: value => page.change("flashFrom", value)
                }
                ValueSlider {
                    Layout.fillWidth: true
                    enabled: !!page.settings.flash
                    label: qsTrId("flashInterval")
                    high: 1000
                    step: 25
                    value: page.settings.flashInterval ?? 0
                    format: number => number ? qsTrId("milliseconds").arg(number) : qsTrId("flashStatic")
                    onMoved: value => page.change("flashInterval", value)
                }
            }
        }
    }
}
