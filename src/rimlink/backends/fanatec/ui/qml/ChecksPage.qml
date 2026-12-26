import QtQuick
import QtQuick.Layouts
import RimLink.Controls

Flickable {
    id: page
    readonly property var found: bridge.checks
    readonly property bool isWaiting: found.rows.some(row => row.status === "waiting")
    readonly property var names: ({
        mosquitto: qsTrId("checkMosquitto"), driver: qsTrId("checkDriver"), loaded: qsTrId("checkLoaded"),
        wheel: qsTrId("checkWheel"), access: qsTrId("checkAccess"), winecarte: qsTrId("checkWinecarte")
    })
    readonly property var notes: ({
        mosquittoMissing: qsTrId("mosquittoMissing"), startFailed: qsTrId("startFailed"),
        driverMissing: qsTrId("driverMissing"), driverOtherKernel: qsTrId("driverOtherKernel"),
        loadedNeedsDriver: qsTrId("loadedNeedsDriver"), loadedWithWheel: qsTrId("loadedWithWheel"),
        loadedUnsigned: qsTrId("loadedUnsigned"), loadedFailed: qsTrId("loadedFailed"),
        wheelMissing: qsTrId("wheelMissing"), wheelWrongMode: qsTrId("wheelWrongMode"),
        wheelWithoutDriver: qsTrId("wheelWithoutDriver"), accessNoRule: qsTrId("accessNoRule"),
        accessReplug: qsTrId("accessReplug"), accessOldRule: qsTrId("accessOldRule"),
        winecarteMissing: qsTrId("winecarteMissing"), winecarteIncomplete: qsTrId("winecarteIncomplete"),
        winecarteReady: qsTrId("winecarteReady")
    })
    readonly property var looks: ({
        ok: { mark: "✓", color: "#3ddc97" }, waiting: { mark: "…", color: "#8b93a7" },
        problem: { mark: "!", color: "#ffb454" }, optional: { mark: "…", color: "#8b93a7" }
    })

    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    Timer {
        interval: 3000
        running: true
        repeat: true
        onTriggered: bridge.check()
    }

    // the only way to the clipboard without a class of our own
    TextEdit { id: clipboard; visible: false }

    ColumnLayout {
        id: column
        width: page.width
        spacing: 12

        UpdateCard {
            Layout.fillWidth: true
            updater: bridge.updater
            version: page.found.version
        }

        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "white"
            font.pixelSize: 16
            text: !page.found.ready ? qsTrId("checksProblem")
                  : page.isWaiting ? qsTrId("checksWaiting") : qsTrId("checksReady")
        }

        Repeater {
            model: page.found.rows.length
            Rectangle {
                id: row
                required property int index
                readonly property var check: page.found.rows[index]
                readonly property var look: page.looks[check.status]
                Layout.fillWidth: true
                implicitHeight: body.implicitHeight + 28
                color: "#1b1f27"
                radius: 14

                RowLayout {
                    id: body
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 14

                    Rectangle {
                        Layout.alignment: Qt.AlignTop
                        width: 28
                        height: 28
                        radius: 14
                        color: row.look.color
                        Text {
                            anchors.centerIn: parent
                            color: "#0f1218"
                            font.bold: true
                            font.pixelSize: 15
                            text: row.look.mark
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            Layout.minimumHeight: 28
                            verticalAlignment: Text.AlignVCenter
                            color: "white"
                            font.pixelSize: 15
                            text: page.names[row.check.name]
                        }
                        Text {
                            visible: text !== ""
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            color: "#c6ccda"
                            text: page.notes[row.check.note] || ""
                        }
                        Text {
                            visible: text !== ""
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            textFormat: Text.PlainText
                            color: "#ff7a7a"
                            text: row.check.detail
                        }
                        Rectangle {
                            visible: row.check.command !== ""
                            Layout.fillWidth: true
                            implicitHeight: command.implicitHeight + 16
                            radius: 8
                            color: "#12151b"
                            TextEdit {
                                id: command
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.margins: 10
                                readOnly: true
                                selectByMouse: true
                                wrapMode: TextEdit.Wrap
                                textFormat: TextEdit.PlainText
                                color: "white"
                                selectionColor: "#3b4252"
                                font.family: "monospace"
                                text: row.check.command
                            }
                        }
                        RowLayout {
                            visible: row.check.command !== "" || row.check.link !== ""
                            spacing: 8
                            Choice {
                                visible: row.check.command !== ""
                                label: qsTrId("copyCommand")
                                onClicked: {
                                    clipboard.text = row.check.command
                                    clipboard.selectAll()
                                    clipboard.copy()
                                }
                            }
                            Choice {
                                visible: row.check.link !== ""
                                label: qsTrId("openInstructions")
                                onClicked: Qt.openUrlExternally(row.check.link)
                            }
                        }
                    }
                }
            }
        }
    }
}
