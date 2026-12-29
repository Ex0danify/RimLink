import QtCore
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import RimLink.Controls

ColumnLayout {
    id: page
    readonly property var now: bridge.state
    readonly property int limit: 5000
    readonly property var kinds: ({
        writeTuning: qsTrId("kindWriteTuning"), selectSetup: qsTrId("kindSelectSetup"),
        readTuning: qsTrId("kindReadTuning"), toggleMode: qsTrId("kindToggleMode"),
        enableReports: qsTrId("kindEnableReports"), readSystem: qsTrId("kindReadSystem"),
        tuningValues: qsTrId("kindTuningValues"), systemReport: qsTrId("kindSystemReport"),
        input: qsTrId("kindInput"), lightRevLeds: qsTrId("kindRevLeds")
    })
    readonly property var looks: ({
        "in": { mark: "←", color: "#3ddc97" }, "out": { mark: "→", color: "#7ab8ff" },
        "failed": { mark: "✗", color: "#ff7a7a" }
    })
    property bool paused: false
    property bool showsInputs: false
    property var held: []
    property string chosen: ""

    spacing: 12

    function spaced(hex) { return hex.replace(/(..)(?=.)/g, "$1 ") }

    function add(rows) {
        const follow = list.atYEnd
        traffic.append(rows)
        if (traffic.count > limit)
            traffic.remove(0, traffic.count - limit)
        if (follow)
            list.positionViewAtEnd()
    }

    function resume() {
        paused = false
        add(held)
        held = []
    }

    Connections {
        target: bridge
        function onStreamed(body) {
            if (body.Reset) {
                traffic.clear()
                page.held = []
                if (page.showsInputs)
                    bridge.act("MonitorInputs", { Show: true })
            }
            const rows = Array.from(body.Rows)  // a list from Python is not a real array
            if (page.paused)
                page.held = page.held.concat(rows).slice(-page.limit)
            else
                page.add(rows)
        }
    }

    ListModel { id: traffic }

    FolderDialog {
        id: folders
        property string action: "MonitorSave"
        function ask(next) {
            action = next
            currentFolder = page.now.monitorFolder
                            || StandardPaths.writableLocation(StandardPaths.DocumentsLocation)
            open()
        }
        onAccepted: bridge.act(action, { Folder: String(selectedFolder) })
    }

    function mark() {
        bridge.act("MonitorMark", { Note: note.text })
        note.clear()
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8

        Choice {
            label: page.paused ? qsTrId("resume") : qsTrId("pause")
            selected: page.paused
            onClicked: page.paused ? page.resume() : page.paused = true
        }
        Choice {
            label: qsTrId("clearView")
            onClicked: {
                traffic.clear()
                page.held = []
                page.chosen = ""
            }
        }
        Choice {
            label: qsTrId("showInputs")
            selected: page.showsInputs
            onClicked: {
                page.showsInputs = !page.showsInputs
                bridge.act("MonitorInputs", { Show: page.showsInputs })
            }
        }
        Item { Layout.fillWidth: true }
        Choice {
            label: page.now.monitorRecording ? qsTrId("stopRecording") : qsTrId("record")
            selected: page.now.monitorRecording
            enabled: page.now.serviceOnline
            onClicked: page.now.monitorRecording ? bridge.act("MonitorStop", {}) : folders.ask("MonitorRecord")
        }
        Choice {
            label: qsTrId("saveTraffic")
            enabled: page.now.serviceOnline
            onClicked: folders.ask("MonitorSave")
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8

        TextField {
            id: note
            Layout.fillWidth: true
            maximumLength: 500
            color: "white"
            placeholderText: qsTrId("notePlaceholder")
            placeholderTextColor: "#8b93a7"
            background: Rectangle { color: "#1b1f27"; radius: 8 }
            onAccepted: page.mark()
        }
        Choice {
            label: qsTrId("markMoment")
            enabled: page.now.serviceOnline
            onClicked: page.mark()
        }
    }

    Text {
        visible: text !== ""
        Layout.fillWidth: true
        wrapMode: Text.WrapAnywhere
        textFormat: Text.PlainText
        color: page.now.monitorError ? "#ff7a7a" : "#c6ccda"
        text: page.now.monitorError ? qsTrId("saveFailed").arg(page.now.monitorError)
              : page.now.monitorSaved ? qsTrId("savedTo").arg(page.now.monitorSaved)
              : page.now.monitorRecording ? qsTrId("recordingNow") : ""
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        color: "#1b1f27"
        radius: 14

        Text {
            anchors.centerIn: parent
            visible: traffic.count === 0
            color: "#8b93a7"
            text: qsTrId("noTraffic")
        }

        ListView {
            id: list
            anchors.fill: parent
            anchors.margins: 12
            clip: true
            model: traffic
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}

            delegate: Rectangle {
                id: entry
                required property double t
                required property string dir
                required property string hex
                required property string error
                required property string kind
                readonly property var look: page.looks[dir]

                width: list.width - 12
                height: 26
                radius: 6
                color: area.containsMouse ? "#262b36" : "transparent"

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 6
                    anchors.rightMargin: 6
                    spacing: 12

                    Text {
                        color: "#8b93a7"
                        font.family: "monospace"
                        text: Qt.formatTime(new Date(entry.t * 1000), "hh:mm:ss.zzz")
                    }
                    Text { color: entry.look.color; font.bold: true; text: entry.look.mark }
                    Text {
                        Layout.fillWidth: true
                        color: "white"
                        font.family: "monospace"
                        elide: Text.ElideRight
                        text: page.spaced(entry.hex)
                    }
                    Text {
                        Layout.maximumWidth: list.width / 3
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: entry.error ? "#ff7a7a" : "#8b93a7"
                        text: entry.error ? qsTrId("notSent").arg(entry.error) : page.kinds[entry.kind] || ""
                    }
                }
                MouseArea {
                    id: area
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: page.chosen = page.spaced(entry.hex)
                }
            }
        }
    }

    Card {
        visible: page.chosen !== ""
        title: qsTrId("allBytes")
        Layout.fillWidth: true

        RowLayout {
            width: parent.width
            spacing: 12
            TextEdit {
                id: bytes
                Layout.fillWidth: true
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: "white"
                selectionColor: "#3b4252"
                font.family: "monospace"
                text: page.chosen
            }
            Choice {
                label: qsTrId("copyBytes")
                onClicked: {
                    bytes.selectAll()
                    bytes.copy()
                    bytes.deselect()
                }
            }
        }
    }
}
