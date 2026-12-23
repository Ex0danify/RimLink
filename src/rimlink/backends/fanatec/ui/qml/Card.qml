import QtQuick
import QtQuick.Layouts

Rectangle {
    default property alias content: body.data
    property alias title: heading.text

    color: "#1b1f27"
    radius: 14
    implicitWidth: column.implicitWidth + 32
    implicitHeight: column.implicitHeight + 32

    ColumnLayout {
        id: column
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        Text {
            id: heading
            color: "#8b93a7"
            font.pixelSize: 13
            font.capitalization: Font.AllUppercase
        }
        Item {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
        }
    }
}
