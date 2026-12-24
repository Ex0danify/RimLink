import QtCore
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import RimLink.Controls

RowLayout {
    id: page
    readonly property var now: bridge.state
    readonly property var controls: now.controls
    readonly property var chosen: controls.find(control => control.key === chosenKey)
    property string chosenKey: ""
    readonly property int named: controls.filter(control => control.label || kinds[control.kind]).length
    property real placeX: -1
    property real placeY: -1

    spacing: 16

    readonly property var arrows: ({ up: "▲", right: "▶", down: "▼", left: "◀" })
    readonly property var kinds: ({
        shiftUp: qsTrId("shiftUp"), shiftDown: qsTrId("shiftDown"), dialLeft: qsTrId("dialLeft"),
        dialRight: qsTrId("dialRight"), joystickButton: qsTrId("joystickButton"),
        gearShifter: qsTrId("gearShifter"), toggleSwitch: qsTrId("toggleSwitch"),
        thumbWheel: qsTrId("thumbWheel"), knob1: qsTrId("knob1"), knob2: qsTrId("knob2"),
        knob3: qsTrId("knob3"), knob4: qsTrId("knob4"), dpadUp: qsTrId("dpadUp"), dpadRight: qsTrId("dpadRight"),
        dpadDown: qsTrId("dpadDown"), dpadLeft: qsTrId("dpadLeft")
    })

    function isOn(kind) { return controls.some(control => control.kind === kind && control.on) }
    function shortName(key) { return arrows[key] || key }
    function nameOf(control) {
        return control.label || kinds[control.kind] || qsTrId("buttonNumber").arg(control.key)
    }
    // names other than the plain ones get the number games show as well
    function fullName(control) {
        const isPlain = !control.label && !kinds[control.kind]
        return isPlain || isNaN(control.key) ? nameOf(control)
                                             : qsTrId("nameAndNumber").arg(nameOf(control)).arg(control.key)
    }
    function choose(control) {
        chosenKey = control.key
        placeX = control.x ?? -1
        placeY = control.y ?? -1
        name.text = control.label
        name.forceActiveFocus()
    }
    function save() {
        const isPlaced = placeX >= 0
        bridge.act("ControlName", { Key: chosenKey, Label: name.text,
                                    X: isPlaced ? placeX : null, Y: isPlaced ? placeY : null })
        chosenKey = ""
    }

    FolderDialog {
        id: folders
        onAccepted: bridge.act("ControlsExport", { Folder: String(selectedFolder) })
    }

    Card {
        title: page.now.rimName
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredWidth: 1

        WheelPicture {
            id: picture
            anchors.fill: parent
            leftPaddle: page.isOn("shiftDown")
            rightPaddle: page.isOn("shiftUp")

            Item {
                id: surface
                width: picture.unit
                height: picture.unit
                anchors.centerIn: parent

                MouseArea {
                    anchors.fill: parent
                    enabled: page.chosenKey !== ""
                    cursorShape: enabled ? Qt.CrossCursor : Qt.ArrowCursor
                    onClicked: mouse => {
                        page.placeX = mouse.x / width
                        page.placeY = mouse.y / height
                    }
                }

                component Mark: Rectangle {
                    property real placeX: 0
                    property real placeY: 0
                    property alias label: caption.text
                    property bool on: false
                    width: Math.max(30, caption.implicitWidth + 14)
                    height: 30
                    radius: 15
                    x: placeX * surface.width - width / 2
                    y: placeY * surface.height - height / 2
                    color: on ? "#3ddc97" : "#12151b"
                    border.width: 2
                    border.color: on ? "#3ddc97" : "#8b93a7"
                    Text {
                        id: caption
                        anchors.centerIn: parent
                        textFormat: Text.PlainText
                        color: parent.on ? "#0f1218" : "white"
                        font.pixelSize: 12
                        font.bold: true
                    }
                }

                Repeater {
                    model: page.controls.length  // a number, so nothing is rebuilt on every press
                    Mark {
                        required property int index
                        readonly property var control: page.controls[index]
                        visible: control?.x != null && control.key !== page.chosenKey
                        placeX: control?.x ?? 0
                        placeY: control?.y ?? 0
                        label: control ? control.label || page.shortName(control.key) : ""
                        on: control?.on ?? false
                    }
                }
                Mark {
                    visible: page.chosenKey !== "" && page.placeX >= 0
                    placeX: page.placeX
                    placeY: page.placeY
                    label: name.text || page.shortName(page.chosenKey)
                    border.color: "#ffb454"
                }
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredWidth: 1
        spacing: 16

        Card {
            title: qsTrId("pressedSoFar")
            Layout.fillWidth: true
            Layout.fillHeight: true

            ColumnLayout {
                anchors.fill: parent
                spacing: 12
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#c6ccda"
                    text: page.now.canName ? qsTrId("pressHint") : qsTrId("pressHintNoNames")
                }
                Flickable {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentHeight: chips.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    Flow {
                        id: chips
                        width: parent.width
                        spacing: 8
                        Repeater {
                            model: page.controls.length
                            Choice {
                                required property int index
                                readonly property var control: page.controls[index]
                                visible: control !== undefined && control.seen
                                label: control ? page.fullName(control) : ""
                                selected: control?.on ?? false
                                onClicked: if (page.now.canName) page.choose(control)
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Choice {
                        label: qsTrId("startOver")
                        onClicked: bridge.act("ControlsClear", {})
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        color: "#8b93a7"
                        text: page.now.canName && page.controls.length
                              ? qsTrId("namedCount").arg(page.named).arg(page.controls.length) : ""
                    }
                    Choice {
                        visible: page.now.canName
                        enabled: page.controls.length > 0
                        label: qsTrId("exportNames")
                        onClicked: {
                            folders.currentFolder = page.now.exportFolder
                                    || StandardPaths.writableLocation(StandardPaths.DownloadLocation)
                            folders.open()
                        }
                    }
                }
            }
        }

        Card {
            visible: page.chosenKey !== ""
            title: page.chosen ? page.fullName(page.chosen) : page.chosenKey
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 12
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#c6ccda"
                    text: qsTrId("placeHint")
                }
                TextField {
                    id: name
                    Layout.fillWidth: true
                    maximumLength: 24
                    placeholderText: qsTrId("labelPlaceholder")
                    placeholderTextColor: "#6d7589"
                    color: "white"
                    background: Rectangle { radius: 8; color: "#12151b"; border.color: "#3b4252" }
                    onAccepted: page.save()
                }
                RowLayout {
                    spacing: 8
                    Choice { label: qsTrId("saveName"); onClicked: page.save() }
                    Choice { label: qsTrId("cancel"); onClicked: page.chosenKey = "" }
                    Choice {
                        visible: page.chosen !== undefined && (page.chosen.label !== "" || page.chosen.x != null)
                        label: qsTrId("forgetName")
                        onClicked: {
                            bridge.act("ControlForget", { Key: page.chosenKey })
                            page.chosenKey = ""
                        }
                    }
                }
            }
        }

        Card {
            visible: page.now.hasJoystick && page.chosenKey === ""
            title: qsTrId("joystick")
            Layout.fillWidth: true

            Rectangle {
                id: stick
                // 101..108 and 201..216 run clockwise from the top
                function place(key) {
                    if (key === "001")
                        return Qt.point(0, 0)
                    const ring = key.charAt(0) === "1" ? { count: 8, radius: 25 } : { count: 16, radius: 48 }
                    const angle = (Number(key.slice(1)) - 1) * 2 * Math.PI / ring.count
                    return Qt.point(Math.sin(angle) * ring.radius, -Math.cos(angle) * ring.radius)
                }
                width: 120
                height: 120
                radius: 60
                color: "#12151b"
                Repeater {
                    model: page.now.joystick
                    Rectangle {
                        required property string modelData
                        readonly property point at: stick.place(modelData)
                        width: 16
                        height: 16
                        radius: 8
                        color: "#3ddc97"
                        x: 52 + at.x
                        y: 52 + at.y
                    }
                }
            }
        }

        RowLayout {
            visible: message.text !== ""
            Layout.fillWidth: true
            spacing: 12
            Text {
                id: message
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: page.now.namesFailed || page.now.exportError ? "#ff7a7a" : "#c6ccda"
                text: page.now.namesFailed ? qsTrId("namesFailed")
                      : page.now.exportError ? qsTrId("saveFailed").arg(page.now.exportError)
                      : page.now.namesExported ? qsTrId("namesExported").arg(page.now.namesExported) : ""
            }
            Choice {
                visible: page.now.namesExported !== ""
                label: qsTrId("openFolder")
                onClicked: Qt.openUrlExternally(page.now.exportFolder)
            }
        }
    }
}
