import QtQuick
import QtQuick.Layouts

Card {
    id: card
    required property var updater
    property string version: ""
    readonly property string now: updater ? updater.state : "hidden"
    readonly property bool hasFailed: now === "failed" || now === "unreachable"
    readonly property var texts: ({
        idle: "", checking: qsTrId("updateChecking"), current: qsTrId("updateCurrent"),
        available: qsTrId("updateAvailable"), unpublished: qsTrId("updateUnpublished"),
        unreachable: qsTrId("updateUnreachable"), updating: qsTrId("updateRunning"),
        failed: qsTrId("updateFailed"), done: qsTrId("updateDone")
    })

    title: qsTrId("versionNumber").arg(version)

    ColumnLayout {
        width: parent.width
        spacing: 10

        Text {
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: card.hasFailed ? "#ffb454" : "white"
            text: card.texts[card.now] || ""
        }
        Text {
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: "#8b93a7"
            text: card.now === "updating" ? card.updater.step : card.now === "failed" ? card.updater.output : ""
        }
        RowLayout {
            visible: card.now !== "hidden" && card.now !== "updating"
            spacing: 8
            Choice {
                visible: card.now === "available" || card.now === "failed"
                selected: true
                label: card.now === "failed" ? qsTrId("updateAgain") : qsTrId("updateNow")
                onClicked: card.updater.install()
            }
            Choice {
                visible: card.now === "done"
                selected: true
                label: qsTrId("restartApp")
                onClicked: card.updater.restart()
            }
            Choice {
                visible: card.now !== "done"
                enabled: card.now !== "checking"
                label: qsTrId("updateCheck")
                onClicked: card.updater.check()
            }
        }
    }
}
