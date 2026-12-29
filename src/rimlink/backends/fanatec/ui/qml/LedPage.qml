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
    readonly property string wheel: bridge.state.rimName

    readonly property bool inRpm: !!settings.inRpm
    readonly property bool perGear: !!settings.perGear
    readonly property var gears: settings.gears ?? ({})
    // what the chosen gear uses in the chosen mode
    readonly property var values: {
        const own = (perGear && gears[gear]) || gears.standard
        return own ? own[inRpm ? "rpm" : "percent"] : { thresholds: [], colours: [], flashFrom: 0, flashInterval: 0 }
    }
    readonly property int highest: inRpm ? 20000 : 100
    // wide enough for every value, even outside the chosen range
    readonly property int low: inRpm ? Math.min(settings.rpmLow, values.flashFrom, ...values.thresholds) : 0
    readonly property int high: inRpm ? Math.max(settings.rpmHigh, values.flashFrom, ...values.thresholds) : 100

    property string tab: "rev"
    property string gear: "1"
    property int revs: 0

    readonly property var notes: ({
        noLeds: qsTrId("ledsNone"), noAccess: qsTrId("tuningNoAccess"), untested: qsTrId("ledsUntested")
    })
    readonly property var errors: ({
        saveFailed: qsTrId("ledsSaveFailed"), writeFailed: qsTrId("ledsWriteFailed")
    })

    onWheelChanged: {
        revs = 0
        Qt.callLater(driveGear)
    }
    onPerGearChanged: Qt.callLater(driveGear)
    onInRpmChanged: revs = 0
    onNowChanged: if (now.error === "writeFailed") revs = 0

    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function change(name, value, light) {
        const change = { Name: name, Value: Math.round(value) }
        if (light !== undefined)
            change.Light = light
        bridge.act("RevLedsChange", change)
    }
    // for what every gear can have on its own
    function changeGear(name, value, light) {
        const change = { Name: name, Value: Math.round(value) }
        if (light !== undefined)
            change.Light = light
        if (perGear)
            change.Gear = gear
        bridge.act("RevLedsChange", change)
    }
    // the gear being edited is the one to try, until another fake gear is picked
    function driveGear() {
        if (perGear)
            bridge.act("RevLedsTry", { Gear: gear })
    }
    function tryRevs(value) {
        const rounded = Math.round(value)
        if (rounded !== revs) {
            revs = rounded
            bridge.act("RevLedsTry", { Revs: rounded })
        }
    }
    function pick(light, colour, send) {
        if (now.choices > 0) {
            picker.send = send
            picker.parent = light
            picker.open()
        } else {
            send(colour ? 0 : 1)
        }
    }
    function speed(number) { return inRpm ? qsTrId("rpmValue").arg(number) : qsTrId("percent").arg(number) }

    Popup {
        id: picker
        property var send: null
        y: parent ? parent.height + 6 : 0
        margins: 8
        padding: 10
        background: Rectangle { color: "#262b36"; radius: 10; border.color: "#6d7589" }
        contentItem: Grid {
            columns: 7
            spacing: 8
            Repeater {
                model: page.now.choices + 1
                LedLight {
                    required property int index
                    objectName: "colour" + index
                    lit: index > 0
                    hue: page.hues[index]
                    onClicked: {
                        picker.send(index)
                        picker.close()
                    }
                }
            }
        }
    }

    component Caption: Text { color: "#8b93a7"; font.pixelSize: 13 }
    component Hint: Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        color: "#8b93a7"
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
            Choice {
                objectName: "live"
                label: qsTrId("liveData")
                selected: !!page.settings.live
                onClicked: page.change("live", page.settings.live ? 0 : 1)
            }
            Item { Layout.fillWidth: true }
            Choice {
                objectName: "revTab"
                label: qsTrId("revLed")
                selected: page.tab === "rev"
                onClicked: page.tab = "rev"
            }
            Choice {
                objectName: "pitTab"
                label: qsTrId("pitLed")
                selected: page.tab === "pit"
                onClicked: page.tab = "pit"
            }
        }

        Hint {
            visible: page.ready
            text: !page.settings.live ? qsTrId("liveOff")
                  : page.now.game ? qsTrId("liveFrom").arg(page.now.game) : qsTrId("liveWaiting")
        }

        Card {
            visible: page.ready
            title: qsTrId("tryLeds")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12
                enabled: page.now.blocked === ""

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
                        objectName: "inPits"
                        label: qsTrId("inPits")
                        selected: page.now.inPits
                        onClicked: bridge.act("RevLedsTry", { InPits: !page.now.inPits })
                    }
                    Choice {
                        objectName: "limiterOn"
                        label: qsTrId("limiterOn")
                        selected: page.now.limiter
                        onClicked: bridge.act("RevLedsTry", { Limiter: !page.now.limiter })
                    }
                    Choice {
                        label: qsTrId("testLeds")
                        enabled: !page.now.testing
                        onClicked: bridge.act("RevLedsTest", {})
                    }
                }
                ValueSlider {
                    objectName: "fakeRevs"
                    Layout.fillWidth: true
                    label: qsTrId("fakeRevs")
                    numberWidth: 76
                    high: page.high
                    step: page.inRpm ? 50 : 1
                    value: page.revs
                    format: number => page.speed(number)
                    onDragged: value => page.tryRevs(value)
                    onMoved: value => page.tryRevs(value)
                }
                RowLayout {
                    visible: page.perGear
                    spacing: 6
                    Caption { text: qsTrId("fakeGear") }
                    Repeater {
                        model: bridge.state.gears
                        Choice {
                            required property string modelData
                            objectName: "fakeGear" + modelData
                            label: modelData
                            selected: page.now.gear === modelData
                            onClicked: bridge.act("RevLedsTry", { Gear: modelData })
                        }
                    }
                }
                Hint { text: qsTrId("tryHint") }
            }
        }

        Card {
            visible: page.ready && page.tab === "rev"
            title: qsTrId("ledThresholds")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12

                RowLayout {
                    spacing: 6
                    Caption { text: qsTrId("valueMode") }
                    Choice {
                        objectName: "percentMode"
                        label: qsTrId("percentage")
                        selected: !page.inRpm
                        onClicked: page.change("inRpm", 0)
                    }
                    Choice {
                        objectName: "rpmMode"
                        label: qsTrId("rpm")
                        selected: page.inRpm
                        onClicked: page.change("inRpm", 1)
                    }
                    Item { Layout.fillWidth: true }
                    Caption { text: qsTrId("gearMode") }
                    Choice {
                        objectName: "perGear"
                        label: qsTrId("perGear")
                        selected: page.perGear
                        onClicked: page.change("perGear", 1)
                    }
                    Choice {
                        objectName: "sameForAll"
                        label: qsTrId("sameForAll")
                        selected: !page.perGear
                        onClicked: page.change("perGear", 0)
                    }
                }
                RowLayout {
                    visible: page.perGear
                    spacing: 6
                    Caption { text: qsTrId("editGear") }
                    Repeater {
                        model: bridge.state.gears
                        Choice {
                            required property string modelData
                            objectName: "gear" + modelData
                            label: modelData
                            selected: page.gear === modelData
                            onClicked: {
                                page.gear = modelData
                                page.driveGear()
                            }
                        }
                    }
                }
                Hint {
                    visible: page.perGear && !page.gears[page.gear]
                    text: qsTrId("gearUsesStandard")
                }
                Row {
                    spacing: 14
                    Repeater {
                        model: page.now.steps
                        LedThreshold {
                            required property int index
                            readonly property int colour: page.values.colours[index] ?? 0
                            number: index + 1
                            threshold: page.values.thresholds[index] ?? 0
                            low: page.low
                            high: page.high
                            highest: page.highest
                            snap: page.inRpm ? 50 : 1
                            unit: page.inRpm ? qsTrId("rpm") : qsTrId("percentSign")
                            lit: colour > 0
                            hue: page.hues[colour]
                            onMoved: value => page.changeGear("thresholds", value, index)
                            onPicked: light => page.pick(light, colour,
                                                         value => page.changeGear("colours", value, index))
                        }
                    }
                }
                Hint {
                    text: [page.inRpm ? qsTrId("ledRpmHint") : qsTrId("ledThresholdHint"),
                           page.now.choices ? qsTrId("ledColourHint") : qsTrId("ledSwitchHint"),
                           page.now.steps !== page.now.lamps ? qsTrId("ledStageHint") : ""].join(" ")
                }
                LedRange {
                    visible: page.inRpm
                    Layout.fillWidth: true
                    low: page.settings.rpmLow ?? 0
                    high: page.settings.rpmHigh ?? 20000
                    onLowMoved: value => page.change("rpmLow", value)
                    onHighMoved: value => page.change("rpmHigh", value)
                }
                ValueSlider {
                    visible: page.now.hasBrightness
                    Layout.fillWidth: true
                    label: qsTrId("brightness")
                    numberWidth: 76
                    low: 10
                    step: 5
                    value: page.settings.brightness ?? 100
                    format: number => qsTrId("percent").arg(number)
                    onMoved: value => page.change("brightness", value)
                }
            }
        }

        Card {
            visible: page.ready && page.tab === "rev"
            title: qsTrId("rpmFlash")
            Layout.fillWidth: true

            LedPattern {
                width: parent.width
                prefix: "flash"
                on: !!page.settings.flash
                colours: page.settings.flashColours ?? []
                hues: page.hues
                intervals: bridge.state.intervals
                interval: page.values.flashInterval
                onSwitched: on => page.change("flash", on ? 1 : 0)
                onPicked: (light, index) => page.pick(light, colours[index],
                                                      value => page.change("flashColours", value, index))
                onIntervalMoved: value => page.changeGear("flashInterval", value)

                ValueSlider {
                    objectName: "flashFrom"
                    Layout.fillWidth: true
                    enabled: !!page.settings.flash
                    label: qsTrId("flashFrom")
                    numberWidth: 76
                    low: page.low
                    high: page.high
                    step: page.inRpm ? 50 : 1
                    value: page.values.flashFrom
                    format: number => page.speed(number)
                    onMoved: value => page.changeGear("flashFrom", value)
                }
            }
        }

        Repeater {
            model: [{ name: "pitLane", title: qsTrId("pitlane"), hint: qsTrId("pitlaneHint") },
                    { name: "pitLimiter", title: qsTrId("pitLimiter"), hint: qsTrId("pitLimiterHint") }]
            Card {
                id: pit
                required property var modelData
                readonly property string name: modelData.name
                visible: page.ready && page.tab === "pit"
                title: modelData.title
                Layout.fillWidth: true

                LedPattern {
                    width: parent.width
                    prefix: pit.name
                    on: !!page.settings[pit.name]
                    colours: page.settings[pit.name + "Colours"] ?? []
                    hues: page.hues
                    intervals: bridge.state.intervals
                    interval: page.settings[pit.name + "Interval"] ?? 0
                    onSwitched: on => page.change(pit.name, on ? 1 : 0)
                    onPicked: (light, index) => page.pick(light, colours[index],
                                                          value => page.change(pit.name + "Colours", value, index))
                    onIntervalMoved: value => page.change(pit.name + "Interval", value)

                    Hint { text: pit.modelData.hint }
                }
            }
        }
    }
}
