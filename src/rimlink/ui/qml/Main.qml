import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import RimLink.Controls

Window {
    id: window
    readonly property var now: bridge.state
    readonly property bool showsPage: now.connected || !bridge.needsDevice

    width: 1100
    height: 720
    minimumWidth: 900
    minimumHeight: 600
    visible: true
    title: "RimLink"
    color: "#12151b"
    onClosing: close => { close.accepted = !bridge.updater.isBusy }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 180
            color: "#171a21"

            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 16
                enabled: !(bridge?.updater.locksPages ?? false)

                Text { text: "RimLink"; color: "white"; font.pixelSize: 22; font.bold: true }
                Repeater {
                    model: bridge.titles
                    Choice {
                        required property string modelData
                        required property int index
                        width: parent.width
                        height: 40
                        label: qsTrId(modelData)
                        selected: bridge.current === index
                        onClicked: bridge.open(index)
                    }
                }
            }
            Choice {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 16
                visible: bridge?.updater.state === "available"
                label: qsTrId("updateHint")
                onClicked: bridge.openChecks()
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: 24
            spacing: 16

            RowLayout {
                spacing: 12

                Column {
                    Layout.fillWidth: true
                    Text {
                        text: window.now.connected ? window.now.baseName
                              : window.now.noPermission ? qsTrId("noPermission") : qsTrId("noDevice")
                        color: "white"
                        font.pixelSize: 24
                        font.bold: true
                    }
                    Text {
                        visible: window.now.connected
                        color: "#8b93a7"
                        text: [window.now.rimName || qsTrId("noSteering"),
                               window.now.firmware ? qsTrId("firmwareVersion").arg(window.now.firmware)
                                                   : qsTrId("modelUnknown")].join("  ·  ")
                    }
                }
                Lamp { visible: window.now.connected && window.now.readOnly; label: qsTrId("readOnly") }
            }

            Text {
                visible: window.now.serviceOnline && !window.now.connected && !window.now.noPermission
                text: qsTrId("connectHint")
                color: "#8b93a7"
            }
            Text {
                visible: !window.now.serviceOnline
                text: qsTrId("serviceOffline")
                color: "#ffb454"
            }

            Loader {
                Layout.fillWidth: true
                Layout.fillHeight: true
                source: bridge.page
                visible: window.showsPage
            }
            Item { Layout.fillHeight: true; visible: !window.showsPage }
        }
    }
}
