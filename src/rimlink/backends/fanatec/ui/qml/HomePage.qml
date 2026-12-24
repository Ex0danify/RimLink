import QtQuick
import QtQuick.Layouts
import RimLink.Controls

RowLayout {
    id: page
    readonly property var now: bridge.state
    readonly property bool ready: now.setup >= 0

    spacing: 16

    function setupName() {
        if (now.setup === 0)
            return qsTrId("autoSetup")
        return now.standard ? qsTrId("customSetup") : String(now.setup)
    }
    function setting(name) { return now.settings[name] }
    function sensitivity() {
        const sen = setting("SEN")
        return !sen ? "–" : sen.value >= sen.high ? qsTrId("automatic") : qsTrId("degrees").arg(sen.value)
    }
    function strength() {
        const ffb = setting("FFB")
        return !ffb ? "–" : ffb.value ? qsTrId("percent").arg(ffb.value) : qsTrId("valueOff")
    }
    function openPage(title) { bridge.open(bridge.titles.indexOf(title)) }

    component Fact: RowLayout {
        property alias label: name.text
        property alias value: number.text
        Layout.fillWidth: true
        Text { id: name; Layout.fillWidth: true; color: "#8b93a7"; font.pixelSize: 15 }
        Text { id: number; color: "white"; font.pixelSize: 18; font.bold: true }
    }

    Card {
        title: qsTrId("steeringAngle")
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredWidth: 3

        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            WheelPicture {
                Layout.fillWidth: true
                Layout.fillHeight: true
                angle: page.now.hasAngle ? page.now.angle : 0
            }
            Text {
                Layout.alignment: Qt.AlignHCenter
                color: "white"
                font.pixelSize: 28
                text: page.now.hasAngle ? qsTrId("degrees").arg(Number(page.now.angle).toLocaleString(Qt.locale(), "f", 0))
                                        : "–"
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.preferredWidth: 2
        Layout.alignment: Qt.AlignTop
        spacing: 16

        Card {
            title: qsTrId("currentSettings")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 14
                Text {
                    visible: !page.ready
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#ffb454"
                    text: qsTrId("noSettingsYet")
                }
                Fact { visible: page.ready; label: qsTrId("setup"); value: page.setupName() }
                Fact { visible: page.ready; label: qsTrId("settingSEN"); value: page.sensitivity() }
                Fact { visible: page.ready; label: qsTrId("settingFFB"); value: page.strength() }
                Fact {
                    visible: page.ready
                    label: qsTrId("maxTorqueLabel")
                    value: qsTrId("newtonMetres").arg(Number(page.now.torque).toLocaleString(Qt.locale(), "f", 1))
                }
                Choice {
                    label: qsTrId("changeSettings")
                    onClicked: page.openPage("tuning")
                }
            }
        }

        Card {
            title: qsTrId("buttons")
            Layout.fillWidth: true

            ColumnLayout {
                width: parent.width
                spacing: 14
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#c6ccda"
                    text: qsTrId("buttonsIntro")
                }
                Choice {
                    label: qsTrId("testButtons")
                    onClicked: page.openPage("buttons")
                }
            }
        }
    }
}
