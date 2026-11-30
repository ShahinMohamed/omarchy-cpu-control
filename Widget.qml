import QtQuick
import QtQuick.Controls as QQC
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

Ui.BarWidget {
    id: root
    moduleName: "shahin.thermal"
    property bool opened: false
    property bool popoutSwitchClosing: false
    property var readings: ({})
    property string feedback: ""
    property bool failed: false
    property bool busy: worker.running
    property int cpuTarget: 90
    property int slowPower: 35
    property int fastPower: 45
    property bool limitCpuPower: false
    property bool installing: false
    property var pendingRequest: null
    property var currentRequest: ({})
    property string selectedPreset: "manual"
    property var draft: ({})
    property bool editingPreset: false
    property bool presetDirty: false
    property string draftName: ""
    property string pendingSavedId: ""
    readonly property var presetOptions: [{value: "manual", label: strings.t("manualOption")}].concat((readings.presets || []).map(p => ({value: p.id, label: p.name})))
    readonly property var presetFields: [
        {key:"tctl-temp",label:"CPU temperature (°C)",min:60,max:95},
        {key:"apu-skin-temp",label:"APU skin temperature (°C)",min:20,max:95},
        {key:"stapm-limit",label:"STAPM power (mW)",min:5000,max:80000},
        {key:"fast-limit",label:"Fast power (mW)",min:5000,max:80000},
        {key:"slow-limit",label:"Slow power (mW)",min:5000,max:80000},
        {key:"stapm-time",label:"STAPM time (s)",min:1,max:3600},
        {key:"slow-time",label:"Slow time (s)",min:1,max:3600},
        {key:"vrm-current",label:"CPU current (mA)",min:1000,max:180000},
        {key:"vrmmax-current",label:"CPU max current (mA)",min:1000,max:180000},
        {key:"vrmsoc-current",label:"SoC current (mA)",min:1000,max:180000},
        {key:"vrmsocmax-current",label:"SoC max current (mA)",min:1000,max:180000}
    ]
    function selectPreset(ident) {
        selectedPreset = ident
        const item = (readings.presets || []).find(p => p.id === ident)
        if (item) {
            draft = JSON.parse(JSON.stringify(item.config))
            draftName = item.builtin ? item.name + " Custom" : item.name
        }
        presetDirty = false
        editingPreset = false
    }
    function changePresetField(key, value) {
        const copy = Object.assign({}, draft)
        copy[key] = value
        draft = copy
        presetDirty = true
    }
    function presetLabel() {
        const item = (readings.presets || []).find(p => p.id === selectedPreset)
        return presetDirty ? (presetName.text.trim() || "Custom") : (item ? item.name : "Custom")
    }
    function collectDraft() {
        const copy = Object.assign({}, draft)
        for (let i = 0; i < fieldRepeater.count; i++) {
            const row = fieldRepeater.itemAt(i)
            if (row) copy[row.fieldKey] = enteredValue(row.editor)
        }
        return copy
    }

    readonly property string helper: decodeURIComponent(Qt.resolvedUrl("backend.py").toString().replace(/^file:\/\//, ""))
    readonly property real openPanelIndicatorWidth: button.labelWidth
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

    function num(value, decimals) {
        return value === undefined || value === null ? "—" : Commons.I18n.formatNumber(value, decimals || 0)
    }
    function enteredValue(control) {
        const value = Number.fromLocaleString(control.field.locale, control.field.contentItem.text)
        return Number.isFinite(value) ? value : null
    }
    function send(request) {
        if (worker.running) {
            // Keep user requests; routine polling may simply wait for its next tick.
            if (request.action !== "status" || request.manual)
                pendingRequest = request
            return
        }
        currentRequest = request
        worker.command = ["/usr/bin/python3", "-B", helper, JSON.stringify(request)]
        worker.running = true
    }
    function refresh(manual) { send({action: "status", manual: manual === true}) }
    function act(request) {
        feedback = ""
        failed = false
        send(request)
    }
    function installCpu() {
        if (installing) return
        installing = true
        installDebounce.restart()
        Quickshell.execDetached(["omarchy", "launch", "terminal", "/bin/bash",
            decodeURIComponent(Qt.resolvedUrl("install-cpu.sh").toString().replace(/^file:\/\//, ""))])
    }
    function open() { opened = true }
    function close() { opened = false }
    function toggle() { opened = !opened }
    function closeForPopoutSwitch() {
        popoutSwitchClosing = true
        close()
        Qt.callLater(() => { root.popoutSwitchClosing = false })
    }
    onOpenedChanged: if (opened) refresh()
    Component.onCompleted: refresh()

    Process {
        id: worker
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const result = JSON.parse(text)
                    if (!result.ok) {
                        root.feedback = String(result.error || "Request failed").slice(0, 900)
                        root.failed = true
                    } else if (result.cpuAvailable !== undefined) {
                        root.readings = result
                        if (root.pendingSavedId) {
                            root.selectPreset(root.pendingSavedId)
                            root.pendingSavedId = ""
                        } else if (root.selectedPreset !== "manual" && !(result.presets || []).some(p => p.id === root.selectedPreset)) {
                            root.selectedPreset = "manual"
                        }
                        if (root.currentRequest.manual) {
                            root.failed = false
                            root.feedback = strings.t("refreshDone")
                        }
                        if (result.cpuAvailable) root.installing = false
                    } else {
                        root.feedback = String(result.message || "").slice(0, 900)
                        root.failed = !!result.warning
                        if (result.savedId) root.pendingSavedId = result.savedId
                    }
                } catch (e) {
                    root.feedback = "Could not read the thermal helper response."
                    root.failed = true
                }
            }
        }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            if (code !== 0) {
                root.failed = true
                root.feedback = "Thermal helper exited unexpectedly."
            }
            if (root.pendingRequest || (root.opened && root.currentRequest.action !== "status"))
                refreshAfterAction.restart()
        }
    }
    Timer { interval: root.opened ? 3000 : 10000; repeat: true; running: true; onTriggered: root.refresh() }
    Timer { id: installDebounce; interval: 3000; onTriggered: root.installing = false }
    Timer { id: refreshAfterAction; interval: 100; onTriggered: {
        if (root.pendingRequest) {
            const request = root.pendingRequest
            root.pendingRequest = null
            root.send(request)
        } else if (root.opened) root.refresh()
    } }


    Ui.WidgetButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: root.vertical ? "󰔏" : "󰔏 " + root.num(root.readings.cpuTemp) + "°"
        active: root.opened
        activeColor: Commons.Color.accent
        tooltipText: strings.t("title")
        onPressed: root.toggle()
    }
    Ui.KeyboardPanel {
        id: popup
        anchorItem: button
        bar: root.bar
        owner: root
        open: root.opened
        popoutSwitchClosing: root.popoutSwitchClosing
        padding: Style.space(18)
        contentWidth: Math.min(Style.space(480), screen ? screen.width - Style.space(60) : 480)
        contentHeight: Math.min(column.implicitHeight + padding * 2 + Style.space(6), screen ? screen.height - Style.space(100) : 650)
        focusTarget: body
        Flickable {
            id: body
            anchors.fill: parent
            contentWidth: width
            contentHeight: column.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            QQC.ScrollBar.vertical: QQC.ScrollBar {}
            Keys.onEscapePressed: root.close()
            Column {
                id: column
                width: body.width
                spacing: Style.space(12)
                Row {
                    spacing: Style.space(12)
                    PlainText { text: strings.t("title"); font.pixelSize: Style.font.heading; font.bold: true }
                    Ui.Button { text: strings.t("close"); focusable: true; onClicked: root.close() }
                }
                PlainText { width: parent.width; visible: (root.busy && root.currentRequest.action !== "status") || root.feedback !== ""
                    text: root.busy && root.currentRequest.action !== "status" ? strings.t("busy") : root.feedback
                    color: root.failed ? "#ef8888" : Commons.Color.accent }
                PlainText { text: strings.t("liveCpu").arg(root.num(root.readings.cpuTemp)); font.pixelSize: Style.font.heading }
                PlainText {
                    width: parent.width
                    text: root.readings.cpuLimits
                        ? strings.t("cpuReadings").arg(root.num(root.readings.cpuLimits.temp)).arg(root.num(root.readings.cpuLimits.slow, 1)).arg(root.num(root.readings.cpuLimits.fast, 1))
                        : strings.t("cpuUnknown")
                    font.pixelSize: Style.font.bodySmall
                }
                Ui.Dropdown {
                    width: parent.width
                    showLabel: false
                    value: root.selectedPreset
                    options: root.presetOptions
                    onChanged: value => root.selectPreset(value)
                }
                PlainText {
                    width: parent.width
                    visible: root.selectedPreset !== "manual"
                    text: root.num(root.draft["tctl-temp"]) + "°C · " + root.num((root.draft["stapm-limit"] || 0)/1000) + " / " + root.num((root.draft["slow-limit"] || 0)/1000) + " / " + root.num((root.draft["fast-limit"] || 0)/1000) + " W"
                }
                PlainText {
                    width: parent.width; font.pixelSize: Style.font.bodySmall
                    visible: !!root.readings.presetAttempt
                    text: root.readings.presetAttempt ? String(root.readings.presetAttempt.message || "").slice(0, 1500) : ""
                    color: root.readings.presetAttempt && root.readings.presetAttempt.status !== "verified" ? "#ef8888" : Commons.Color.accent
                }
                Ui.Button {
                    visible: root.selectedPreset !== "manual"
                    text: strings.t("customize"); bordered: true; focusable: true
                    selected: root.editingPreset
                    onClicked: root.editingPreset = !root.editingPreset
                }
                Column {
                    width: parent.width
                    spacing: Style.space(10)
                    visible: root.selectedPreset !== "manual" && root.editingPreset
                    Ui.TextField {
                        id: presetName
                        width: parent.width
                        text: root.draftName
                        placeholderText: strings.t("presetName")
                        maximumLength: 40
                    }
                    Repeater {
                        id: fieldRepeater
                        model: root.presetFields
                        Row {
                            required property var modelData
                            property string fieldKey: modelData.key
                            property alias editor: presetValue
                            width: parent.width
                            spacing: Style.space(10)
                            PlainText {
                                width: parent.width - presetValue.width - Style.space(10)
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.label
                                font.pixelSize: Style.font.bodySmall
                            }
                            Ui.NumberField {
                                id: presetValue
                                from: modelData.min; to: modelData.max
                                value: root.draft[modelData.key] || modelData.min
                                field.live: true
                                enabled: !root.busy
                                onModified: value => root.changePresetField(modelData.key, value)
                            }
                        }
                    }
                    Flow {
                        width: parent.width; spacing: Style.space(8)
                        Ui.Button {
                            text: strings.t("savePreset"); bordered: true; focusable: true
                            enabled: !root.busy
                            onClicked: root.act({action:"save-preset", name:presetName.text.trim(), config:root.collectDraft()})
                        }
                        Ui.Button {
                            text: strings.t("deletePreset"); bordered: true; focusable: true
                            visible: root.selectedPreset.indexOf("custom-") === 0
                            enabled: !root.busy
                            onClicked: root.act({action:"delete-preset", id:root.selectedPreset})
                        }
                    }
                }
                Ui.NumberField {
                    id: cpuTargetField
                    visible: root.selectedPreset === "manual"
                    field.live: true
                    label: strings.t("cpuTarget"); from: 75; to: 95; value: root.cpuTarget
                    enabled: !!root.readings.cpuAvailable && !root.busy
                    onModified: value => root.cpuTarget = value
                }
                Ui.Button {
                    visible: root.selectedPreset === "manual"
                    text: (root.limitCpuPower ? "☑ " : "☐ ") + strings.t("powerToggle")
                    selected: root.limitCpuPower
                    enabled: !!root.readings.cpuAvailable && !root.busy
                    focusable: true
                    onClicked: root.limitCpuPower = !root.limitCpuPower
                }
                Row {
                    visible: root.selectedPreset === "manual" && root.limitCpuPower
                    spacing: Style.space(24)
                    Ui.NumberField {
                        id: slowField
                        field.live: true
                        label: strings.t("sustained"); from: 15; to: 45; value: root.slowPower
                        enabled: !root.busy
                        onModified: value => root.slowPower = value
                    }
                    Ui.NumberField {
                        id: fastField
                        field.live: true
                        label: strings.t("boost"); from: 15; to: 54; value: root.fastPower
                        enabled: !root.busy
                        onModified: value => root.fastPower = value
                    }
                }
                Flow {
                    width: parent.width; spacing: Style.space(8)
                    Ui.Button { text: strings.t("readCpu"); bordered: true; focusable: true
                        enabled: !!root.readings.cpuAvailable && !root.busy
                        onClicked: root.act({action: "inspect-cpu"}) }
                    Ui.Button { text: strings.t("applyCpu"); bordered: true; focusable: true
                        enabled: !!root.readings.cpuAvailable && !root.busy
                        onClicked: {
                            if (root.selectedPreset === "manual") root.act({action: "apply-cpu", temp: root.enteredValue(cpuTargetField), limitPower: root.limitCpuPower, slow: root.enteredValue(slowField), fast: root.enteredValue(fastField)})
                            else root.act({action:"apply-preset", name:root.presetLabel(), config:root.editingPreset ? root.collectDraft() : root.draft})
                        } }
                    Ui.Button { text: strings.t("restoreCpu"); bordered: true; focusable: true
                        enabled: !!root.readings.cpuOriginal && !root.busy
                        onClicked: root.act({action: "restore-cpu"}) }
                }
                PlainText { width: parent.width; visible: !root.readings.cpuAvailable; text: strings.t("cpuMissing") }
                Ui.Button { visible: !root.readings.cpuAvailable; text: strings.t("install"); bordered: true; focusable: true
                    onClicked: root.installCpu() }

            }
        }
    }
    IpcHandler {
        target: "shahin.thermal"
        function show(): void { root.open() }
        function hide(): void { root.close() }
        function toggle(): void { root.toggle() }
        function status(): string { return JSON.stringify({opened: root.opened, busy: root.busy, readings: root.readings, feedback: root.feedback, failed: root.failed, request: root.currentRequest}) }
        function installCpu(): void { root.installCpu() }
        function refresh(): void { root.refresh(true) }
        function selectPreset(ident: string): void { root.selectPreset(ident) }
        function editPreset(): void { root.editingPreset = true }
    }
}
