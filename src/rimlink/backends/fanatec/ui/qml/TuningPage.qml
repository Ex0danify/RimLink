import QtQuick
import QtQuick.Layouts
import RimLink.Controls

Flickable {
    id: page
    readonly property var now: bridge.state
    readonly property bool ready: now.setup >= 0
    // a fixed model, so a slider is not recreated while it is held
    readonly property var names: ["SEN", "INT", "FFB", "FEI", "FUL", "FFS", "DRI", "FOR", "NDP", "SPR", "NFR",
                                  "DPR", "NIN"]
    readonly property var percentages: ["FFB", "FUL", "NDP", "NFR", "NIN", "FOR", "SPR", "DPR"]
    readonly property var labels: ({
        SEN: qsTrId("settingSEN"), FFB: qsTrId("settingFFB"), FUL: qsTrId("settingFUL"),
        NDP: qsTrId("settingNDP"), NFR: qsTrId("settingNFR"), NIN: qsTrId("settingNIN"),
        INT: qsTrId("settingINT"), FEI: qsTrId("settingFEI"), FOR: qsTrId("settingFOR"),
        SPR: qsTrId("settingSPR"), DPR: qsTrId("settingDPR"), DRI: qsTrId("settingDRI"),
        FFS: qsTrId("settingFFS")
    })
    readonly property var notes: ({
        noAccess: qsTrId("tuningNoAccess"), noValues: qsTrId("tuningNoValues"),
        unsupported: qsTrId("tuningUnsupported"), compatibility: qsTrId("tuningCompatibility"),
        unconfirmed: qsTrId("tuningUnconfirmed"), auto: qsTrId("tuningAuto")
    })
    readonly property var errors: ({
        noReply: qsTrId("errorNoReply"), refused: qsTrId("errorRefused"), busy: qsTrId("errorBusy"),
        setupChanged: qsTrId("errorSetupChanged"), backupFailed: qsTrId("errorBackupFailed"),
        writeFailed: qsTrId("errorWriteFailed")
    })

    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function valueText(name, number) {
        if (name === "SEN")
            return qsTrId("degrees").arg(number)
        if (name === "FFS")
            return number ? qsTrId("scalingPeak") : qsTrId("scalingLinear")
        if (number === 0 && name !== "FEI")
            return qsTrId("valueOff")
        return percentages.indexOf(name) >= 0 ? qsTrId("percent").arg(number) : String(number)
    }

    ColumnLayout {
        id: column
        width: page.width
        spacing: 16

        Card {
            title: qsTrId("setup")
            Layout.fillWidth: true

            RowLayout {
                width: parent.width
                spacing: 8

                Repeater {
                    model: page.now.standard ? 2 : 6
                    Choice {
                        required property int index
                        label: index === 0 ? qsTrId("autoSetup")
                               : page.now.standard ? qsTrId("customSetup") : index
                        enabled: page.now.tuningBlocked === ""
                        selected: page.now.setup === index
                        onClicked: bridge.act("TuningIndexChanged", { UserSetupIndex: index })
                    }
                }
                Item { Layout.fillWidth: true }
                Text {
                    visible: page.ready
                    color: "#c6ccda"
                    text: (page.now.highTorque ? qsTrId("maxTorqueHigh") : qsTrId("maxTorque"))
                          .arg(Number(page.now.torque).toLocaleString(Qt.locale(), "f", 1))
                }
                Choice {
                    label: qsTrId("standardMode")
                    enabled: page.now.tuningBlocked === ""
                    selected: page.ready && page.now.standard
                    onClicked: bridge.act("TuningIndexChanged", { SimplifiedMode: 1 })
                }
                Choice {
                    label: qsTrId("advancedMode")
                    enabled: page.now.tuningBlocked === ""
                    selected: page.ready && !page.now.standard
                    onClicked: bridge.act("TuningIndexChanged", { SimplifiedMode: 0 })
                }
            }
        }

        Text {
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#ff7a7a"
            text: page.errors[page.now.tuningError] || ""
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
                text: page.notes[page.now.tuningLocked]
                      || (page.ready && page.now.standard ? qsTrId("tuningStandard") : "")
            }
            Choice {
                visible: page.now.tuningBlocked === "unconfirmed"
                label: qsTrId("allowTuning")
                onClicked: bridge.act("TuningAllow", {})
            }
        }

        Card {
            visible: page.ready
            title: qsTrId("values")
            Layout.fillWidth: true

            GridLayout {
                width: parent.width
                columns: 2
                columnSpacing: 40
                rowSpacing: 12

                Repeater {
                    model: page.names
                    ValueSlider {
                        id: slider
                        required property string modelData
                        readonly property var setting: page.now.settings[modelData]
                        readonly property bool isAngle: modelData === "SEN"

                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        visible: setting !== undefined
                        enabled: page.now.tuningLocked === ""
                        label: page.labels[modelData]
                        // the highest angle means automatic
                        hasTop: isAngle
                        topText: qsTrId("automatic")
                        topValue: setting ? setting.high : 100
                        low: setting ? setting.low : 0
                        high: topValue - (isAngle ? 10 : 0)
                        step: setting ? setting.step : 1
                        value: setting ? setting.value : 0
                        format: number => page.valueText(modelData, number)
                        onMoved: value => {
                            const change = { UserIndex: page.now.setup }
                            change[modelData] = Math.round(value)
                            bridge.act("TuningSettings", change)
                        }
                    }
                }
            }
        }

        RowLayout {
            visible: page.now.hasBackup
            spacing: 12
            Choice {
                label: qsTrId("restoreBackup")
                onClicked: bridge.act("TuningRestore", {})
            }
            Text { color: "#8b93a7"; text: qsTrId("restoreHint") }
        }
    }
}
