import QtCore
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import RimLink.Controls

ColumnLayout {
    id: page
    readonly property var now: bridge.state
    property var parts: ["base", "rim", "pedals"]

    spacing: 12

    function toggle(part) {
        parts = parts.includes(part) ? parts.filter(other => other !== part) : parts.concat(part)
    }

    function finish(action) {
        bridge.act(action, { Note: note.text })
        note.clear()
    }

    FolderDialog {
        id: folders
        onAccepted: bridge.act("GuideStart", { Folder: String(selectedFolder), Parts: page.parts })
    }

    Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: "#c6ccda"
        text: qsTrId("guideIntro")
    }
    Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        color: "#8b93a7"
        text: page.now.guideDevices.length ? qsTrId("guideFound").arg(page.now.guideDevices.join(", "))
                                           : qsTrId("guideNothing")
    }

    RowLayout {
        visible: !page.now.guideRunning
        spacing: 8

        Repeater {
            model: [{ part: "base", label: qsTrId("partBase") }, { part: "rim", label: qsTrId("partRim") },
                    { part: "pedals", label: qsTrId("partPedals") }]
            Choice {
                required property var modelData
                label: modelData.label
                selected: page.parts.includes(modelData.part)
                onClicked: page.toggle(modelData.part)
            }
        }
        Choice {
            label: qsTrId("guideStart")
            enabled: page.now.serviceOnline && !page.now.monitorRecording && page.parts.length > 0
                     && page.now.guideDevices.length > 0
            onClicked: {
                folders.currentFolder = page.now.monitorFolder
                                        || StandardPaths.writableLocation(StandardPaths.DocumentsLocation)
                folders.open()
            }
        }
    }

    Text {
        visible: page.now.monitorRecording && !page.now.guideRunning
        color: "#ffb454"
        text: qsTrId("guideBusy")
    }

    Card {
        visible: page.now.guideRunning
        title: qsTrId("guideStep").arg(page.now.guideNumber).arg(page.now.guideTotal)
        Layout.fillWidth: true

        ColumnLayout {
            width: parent.width
            spacing: 12

            Text {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: "white"
                font.pixelSize: 18
                text: page.now.guideText
            }
            TextField {
                id: note
                Layout.fillWidth: true
                maximumLength: 500
                color: "white"
                placeholderText: qsTrId("guideNote")
                placeholderTextColor: "#8b93a7"
                background: Rectangle { color: "#262b36"; radius: 8 }
                onAccepted: page.finish("GuideDone")
            }
            RowLayout {
                spacing: 8
                Choice { label: qsTrId("guideDone"); onClicked: page.finish("GuideDone") }
                Choice { label: qsTrId("guideSkip"); onClicked: page.finish("GuideSkip") }
                Item { Layout.fillWidth: true }
                Choice { label: qsTrId("guideStop"); onClicked: bridge.act("GuideStop", {}) }
            }
        }
    }

    Text {
        visible: text !== ""
        Layout.fillWidth: true
        wrapMode: Text.WrapAnywhere
        textFormat: Text.PlainText
        color: page.now.monitorError ? "#ff7a7a" : "#c6ccda"
        text: page.now.monitorError ? qsTrId("saveFailed").arg(page.now.monitorError)
              : page.now.monitorSaved ? qsTrId("savedTo").arg(page.now.monitorSaved) : ""
    }

    Item { Layout.fillHeight: true }
}
