import SwiftUI
import UniformTypeIdentifiers

struct GalaView: View {
    @ObservedObject var model: AppModel
    @State private var bootbasePickerShown = false
    @State private var imagebinPickerShown = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                header
                if let message = model.backendError, !model.backendReady {
                    InlineNotice(
                        text: message,
                        color: Palette.red,
                        icon: "exclamationmark.triangle.fill",
                        actionTitle: "Retry",
                        action: { model.retryBackend() }
                    )
                }
                if model.galaRunning && model.gala.retrying {
                    InlineNotice(
                        text: "Interface link or address is temporarily unavailable\(model.gala.lastError.isEmpty ? "" : " (\(model.gala.lastError))"). Retrying every 0.25 s \u{2014} the sender resumes automatically when the LAN link and IP return.",
                        color: Palette.amber,
                        icon: "exclamationmark.triangle.fill"
                    )
                }
                if let message = model.galaError {
                    InlineNotice(text: message)
                }
                networkCard
                filesCard
                statsGrid
                controls
                ActivityLogCard(
                    title: "Activity Log",
                    logs: model.logs(for: "gala"),
                    onClear: { model.clearLogs(scope: "gala") }
                )
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileImporter(
            isPresented: $bootbasePickerShown,
            allowedContentTypes: [.data],
            allowsMultipleSelection: false
        ) { result in
            if case .success(let urls) = result, let url = urls.first {
                model.setGalaFile(kind: "bootbase", url: url)
            }
        }
        .fileImporter(
            isPresented: $imagebinPickerShown,
            allowedContentTypes: [.data],
            allowsMultipleSelection: false
        ) { result in
            if case .success(let urls) = result, let url = urls.first {
                model.setGalaFile(kind: "imagebin", url: url)
            }
        }
    }

    // MARK: - Header

    private var header: some View {
        HStack(spacing: 14) {
            BrandIcon(size: 48)
            VStack(alignment: .leading, spacing: 3) {
                Text("Gala v1.3")
                    .font(.system(size: 26, weight: .bold, design: .rounded))
                    .foregroundStyle(Palette.textPrimary)
                Text("UDP multicast firmware sender · 225.0.0.0:9999")
                    .font(.system(size: 12.5, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
            }
            Spacer(minLength: 12)
            let retrying = model.galaRunning && model.gala.retrying
            StatusPill(
                text: retrying ? "Waiting for link" : (model.galaRunning ? "Transmitting" : "Idle"),
                color: retrying ? Palette.amber : (model.galaRunning ? Palette.green : Palette.textSecondary),
                icon: retrying ? "exclamationmark.triangle.fill" : (model.galaRunning ? "waveform.path.ecg" : "pause.circle"),
                compact: false
            )
        }
        .padding(.bottom, 2)
    }

    // MARK: - Network

    private var networkCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                CardTitle(
                    icon: "network",
                    title: "Network Interface",
                    subtitle: "Source adapter for the multicast sender",
                    tint: Palette.accent
                )
                Spacer()
                Button {
                    model.refreshInterfaces(showLog: true)
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .buttonStyle(.glass)
                .controlSize(.small)
                .disabled(!model.canRefreshInterfaces || !model.backendReady)
                .accessibilityLabel("Refresh interfaces")
            }

            let options = model.networkOptions
            if options.isEmpty {
                HStack(spacing: 10) {
                    Image(systemName: "wifi.exclamationmark")
                        .foregroundStyle(Palette.amber)
                    Text("No network interface with an IPv4 address was found.")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(Palette.amber.opacity(0.10))
                )
            } else {
                HStack(spacing: 12) {
                    Image(systemName: "dot.radiowaves.left.and.right")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.accent)
                        .frame(width: 22)
                    Picker("", selection: Binding(
                        get: { model.galaNetworkID },
                        set: { model.selectGalaNetwork($0) }
                    )) {
                        ForEach(options) { option in
                            Text("\(option.interfaceName) · \(option.ip) · \(option.interfaceKind)")
                                .tag(option.id)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .frame(maxWidth: 420)
                    .disabled(model.galaRunning)
                    Spacer(minLength: 0)
                    if let selected = model.selectedGalaNetwork {
                        InfoChip(icon: "number", text: selected.mac)
                        InfoChip(
                            icon: selected.isWifi ? "wifi" : "cable.connector",
                            text: selected.isWifi ? "Wi-Fi" : "Wired"
                        )
                    }
                }
                .padding(12)
                .background(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(Color.white.opacity(0.045))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
                )
            }

            if let selected = model.selectedGalaNetwork, selected.isWifi {
                InlineNotice(
                    text: "Wi-Fi is selected. Multicast frames are delivered more reliably over a wired Ethernet adapter; the sender binds to the selected interface's IPv4 address.",
                    color: Palette.amber,
                    icon: "exclamationmark.triangle.fill"
                )
            }

            HStack(spacing: 8) {
                InfoChip(icon: "arrow.up.right", text: "225.0.0.0")
                InfoChip(icon: "number", text: "port 9999")
                InfoChip(icon: "shippingbox", text: "frame 1062 B")
                InfoChip(icon: "square.stack.3d.up", text: "payload 1024 B")
                InfoChip(icon: "timer", text: model.galaIntervalLabel)
                InfoChip(icon: "point.3.connected.trianglepath.dotted", text: "TTL 2")
            }
        }
        .glassCard(radius: 24, padding: 18)
    }

    // MARK: - Files

    private var filesCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            CardTitle(
                icon: "folder.fill",
                title: "Firmware Files",
                subtitle: "BootBase is file type 0x100 · ImageBin is file type 0x200",
                tint: Palette.cyan
            )
            FileSelectionRow(
                title: "BootBase File",
                badge: "0x100",
                icon: "1.circle.fill",
                tint: Palette.accent,
                file: model.galaBootbase,
                enabled: !model.galaRunning,
                onChoose: { bootbasePickerShown = true },
                onClear: { model.clearGalaFile(kind: "bootbase") }
            )
            FileSelectionRow(
                title: "ImageBin / RAS File",
                badge: "0x200",
                icon: "2.circle.fill",
                tint: Palette.purple,
                file: model.galaImagebin,
                enabled: !model.galaRunning,
                onChoose: { imagebinPickerShown = true },
                onClear: { model.clearGalaFile(kind: "imagebin") }
            )
            Text("Select BootBase and/or ImageBin. For the AR auto-reset image, choose it as ImageBin / RAS File only. Each pass ends with one short chunk; the sender then cycles the file and resets the sequence number to 0.")
                .font(.system(size: 10.5, weight: .medium, design: .rounded))
                .foregroundStyle(Palette.textTertiary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .glassCard(radius: 24, padding: 18)
    }

    // MARK: - Stats

    private var statsGrid: some View {
        HStack(spacing: 12) {
            StatTile(
                title: "TX PACKETS",
                value: "\(model.gala.packets)",
                subtitle: "Sent locally",
                icon: "paperplane.fill",
                tint: Palette.accent
            )
            StatTile(
                title: "DATA",
                value: String(format: "%.1f KB", model.gala.payloadKB),
                subtitle: "Payload transmitted",
                icon: "arrow.up.circle.fill",
                tint: Palette.green
            )
            StatTile(
                title: "WIRE",
                value: String(format: "%.1f KB", model.gala.wireKB),
                subtitle: "Including frame headers",
                icon: "antenna.radiowaves.left.and.right",
                tint: Palette.purple
            )
            StatTile(
                title: "FILES DONE",
                value: "\(model.gala.filesCompleted)",
                subtitle: "Completed passes",
                icon: "checkmark.seal.fill",
                tint: Palette.amber
            )
        }
    }

    private var currentFileLine: String {
        if model.gala.fileLabel.isEmpty {
            return model.galaRunning ? "Waiting for first packet…" : "Ready when you are"
        }
        let type = hexString(model.gala.typeMask, width: 3)
        return "\(model.gala.fileLabel) · type \(type) · seq \(model.gala.sequence) · size \(FirmwareModel.formatBytes(model.gala.fileSize))"
    }

    // MARK: - Controls

    private var controls: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                if model.galaRunning {
                    Button {
                        model.stopGala()
                    } label: {
                        Label("Stop", systemImage: "stop.fill")
                            .frame(minWidth: 96)
                    }
                    .buttonStyle(.glassProminent)
                    .tint(Palette.red)
                    .controlSize(.large)
                    .accessibilityLabel("Stop Gala sender")
                } else {
                    Button {
                        model.startGala()
                    } label: {
                        Label("Start", systemImage: "play.fill")
                            .frame(minWidth: 96)
                    }
                    .buttonStyle(.glassProminent)
                    .tint(Palette.accent)
                    .controlSize(.large)
                    .disabled(!model.backendReady || model.selectedGalaNetwork == nil || (model.galaBootbase == nil && model.galaImagebin == nil))
                    .accessibilityLabel("Start Gala sender")
                }

                VStack(alignment: .leading, spacing: 2) {
                    Text(currentFileLine)
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Palette.textPrimary.opacity(0.9))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    if let selected = model.selectedGalaNetwork {
                        Text("Bind source \(selected.ip):999 → \(model.gala.destination)")
                            .font(.system(size: 10.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Palette.textSecondary)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(14)
            .background(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(Color.white.opacity(0.045))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
            )
        }
    }
}
