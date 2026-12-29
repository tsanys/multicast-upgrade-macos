import SwiftUI
import UniformTypeIdentifiers

struct LegacyView: View {
    @ObservedObject var model: AppModel
    @State private var firmwarePickerShown = false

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
                if !model.rawAccess, !model.rawAccessHelp.isEmpty {
                    InlineNotice(
                        text: model.rawAccessHelp,
                        color: Palette.amber,
                        icon: "lock.trianglebadge.exclamationmark.fill"
                    )
                }
                if let message = model.legacyError {
                    InlineNotice(text: message)
                }
                setupCard
                modeCard
                deviceCard
                controls
                ActivityLogCard(
                    title: "Activity Log",
                    logs: model.logs(for: "legacy"),
                    onClear: { model.clearLogs(scope: "legacy") }
                )
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileImporter(
            isPresented: $firmwarePickerShown,
            allowedContentTypes: [.data],
            allowsMultipleSelection: false
        ) { result in
            if case .success(let urls) = result, let url = urls.first {
                model.inspectFirmware(url: url)
            }
        }
    }

    // MARK: - Header

    private var header: some View {
        HStack(spacing: 14) {
            BrandIcon(size: 48)
            VStack(alignment: .leading, spacing: 3) {
                Text("Legacy 0x88BE")
                    .font(.system(size: 26, weight: .bold, design: .rounded))
                    .foregroundStyle(Palette.textPrimary)
                Text("Raw Ethernet discovery, firmware upgrade & factory reset")
                    .font(.system(size: 12.5, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
            }
            Spacer(minLength: 12)
            StatusPill(
                text: badgeText,
                color: badgeColor,
                icon: badgeIcon,
                compact: false
            )
        }
        .padding(.bottom, 2)
    }

    private var badgeText: String {
        if model.legacyState.sending { return "Sending" }
        if model.legacyState.bound && model.legacyState.ready { return "Listening" }
        if model.legacyState.bound { return "Binding…" }
        return "Unbound"
    }

    private var badgeColor: Color {
        if model.legacyState.sending { return Palette.green }
        if model.legacyState.bound && model.legacyState.ready { return Palette.accent }
        if model.legacyState.bound { return Palette.amber }
        return Palette.textSecondary
    }

    private var badgeIcon: String {
        if model.legacyState.sending { return "arrow.up.circle.fill" }
        if model.legacyState.bound && model.legacyState.ready { return "ear.fill" }
        if model.legacyState.bound { return "hourglass" }
        return "circle.dashed"
    }

    // MARK: - Setup

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                CardTitle(
                    icon: "cable.connector",
                    title: "Interface & Package",
                    subtitle: "Bind a wired adapter and inspect the firmware package",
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

            if model.interfaces.isEmpty {
                HStack(spacing: 10) {
                    Image(systemName: "network.slash")
                        .foregroundStyle(Palette.amber)
                    Text("No Ethernet interface with a MAC address was found.")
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
                    Image(systemName: "network")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.accent)
                        .frame(width: 22)
                    Picker("", selection: $model.legacySelectedInterface) {
                        ForEach(model.interfaces) { iface in
                            Text(iface.pickerLabel).tag(iface.name)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .frame(maxWidth: 420)
                    .disabled(model.legacyState.bound || model.legacyBinding)
                    Spacer(minLength: 0)
                    if let iface = model.selectedLegacyInterface {
                        InfoChip(icon: "number", text: iface.mac)
                        InfoChip(
                            icon: iface.addresses.isEmpty ? "wifi.slash" : "globe",
                            text: iface.addresses.first ?? "no IPv4"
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

            if let iface = model.selectedLegacyInterface, !model.legacyState.bound {
                if iface.isWifi {
                    InlineNotice(
                        text: "\(iface.name) is a Wi-Fi interface. Raw EtherType 0x88be frames usually do not pass over Wi-Fi — use a wired adapter or USB Ethernet.",
                        color: Palette.amber,
                        icon: "exclamationmark.triangle.fill"
                    )
                }
                if !iface.linkUp {
                    InlineNotice(
                        text: "\(iface.name) link is down (cable disconnected?).",
                        color: Palette.amber,
                        icon: "cable.connector.slash"
                    )
                }
            }

            HStack(spacing: 12) {
                if let firmware = model.legacyFirmware {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 8) {
                            Text(firmware.name)
                                .font(.system(size: 12.5, weight: .semibold, design: .monospaced))
                                .foregroundStyle(Palette.textPrimary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Text(firmware.fileType)
                                .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                                .foregroundStyle(Palette.cyan)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Capsule().fill(Palette.cyan.opacity(0.14)))
                        }
                        Text("\(firmware.formattedSize) · v\(firmware.version) · \(firmware.totalChunks) pieces · CRC32 \(firmware.crcHex)")
                            .font(.system(size: 10.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Palette.textSecondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Text("MD5 \(firmware.md5)")
                            .font(.system(size: 10, weight: .medium, design: .monospaced))
                            .foregroundStyle(Palette.textTertiary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .fill(Color.white.opacity(0.045))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
                    )
                    Button("Change…") { firmwarePickerShown = true }
                        .buttonStyle(.glass)
                        .controlSize(.small)
                        .disabled(model.legacyState.sending)
                        .accessibilityLabel("Choose upgrade package")
                } else {
                    HStack(spacing: 10) {
                        Image(systemName: "shippingbox")
                            .foregroundStyle(Palette.textTertiary)
                        Text("No upgrade package selected")
                            .font(.system(size: 12, weight: .medium, design: .rounded))
                            .foregroundStyle(Palette.textTertiary)
                        Spacer()
                        Button("Choose Package…") { firmwarePickerShown = true }
                            .buttonStyle(.glass)
                            .controlSize(.small)
                            .disabled(!model.backendReady || model.legacyState.sending)
                            .accessibilityLabel("Choose upgrade package")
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
            }
        }
        .glassCard(radius: 24, padding: 18)
    }

    // MARK: - Mode

    private var modeCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            CardTitle(
                icon: "switch.2",
                title: "Operation Mode",
                subtitle: "Choose upgrade and/or factory reset before starting",
                tint: Palette.purple
            )
            HStack(spacing: 12) {
                modeToggle(
                    title: "Upgrade Firmware",
                    detail: "Stream package chunks to discovered ONUs",
                    icon: "arrow.up.doc.fill",
                    tint: Palette.accent,
                    isOn: Binding(
                        get: { model.legacyUpgrade },
                        set: { model.setLegacyMode(upgrade: $0, reset: model.legacyReset) }
                    )
                )
                modeToggle(
                    title: "Reset to Factory",
                    detail: "Send restore-default packets before/without upgrade",
                    icon: "arrow.counterclockwise.circle.fill",
                    tint: Palette.amber,
                    isOn: Binding(
                        get: { model.legacyReset },
                        set: { model.setLegacyMode(upgrade: model.legacyUpgrade, reset: $0) }
                    )
                )
            }
            .disabled(model.legacyState.sending || model.legacyState.bound)
            .opacity(model.legacyState.bound ? 0.72 : 1.0)
            if model.legacyState.bound {
                Text("Unbind the interface to change the operation mode.")
                    .font(.system(size: 10.5, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textTertiary)
            }
        }
        .glassCard(radius: 24, padding: 18)
    }

    private func modeToggle(
        title: String,
        detail: String,
        icon: String,
        tint: Color,
        isOn: Binding<Bool>
    ) -> some View {
        Button {
            isOn.wrappedValue.toggle()
        } label: {
            HStack(spacing: 11) {
                Image(systemName: icon)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 22)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Palette.textPrimary)
                    Text(detail)
                        .font(.system(size: 10.5, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: 4)
                Image(systemName: isOn.wrappedValue ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(isOn.wrappedValue ? tint : Palette.textTertiary)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(isOn.wrappedValue ? tint.opacity(0.12) : Color.white.opacity(0.045))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(
                        isOn.wrappedValue ? tint.opacity(0.45) : Color.white.opacity(0.10),
                        lineWidth: 0.8
                    )
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }

    // MARK: - Devices

    private var deviceCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                CardTitle(
                    icon: "desktopcomputer",
                    title: "Discovered ONUs",
                    subtitle: "\(model.legacyDevices.count) device\(model.legacyDevices.count == 1 ? "" : "s") tracked",
                    tint: Palette.cyan
                )
                Spacer()
                if model.legacyState.bound && model.legacyState.ready {
                    StatusPill(
                        text: model.legacyState.sending ? "Sending" : "Listening",
                        color: model.legacyState.sending ? Palette.green : Palette.accent,
                        icon: model.legacyState.sending ? "arrow.up.circle.fill" : "ear.fill",
                        compact: true
                    )
                }
            }

            if model.legacyDevices.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "dot.radiowaves.left.and.right")
                        .font(.system(size: 22, weight: .medium))
                        .foregroundStyle(Palette.textTertiary)
                    Text(model.legacyState.bound ? "Waiting for ONU status replies…" : "Bind an interface to start discovery")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                    Text(model.legacyState.bound
                         ? "ONUs answer the status query with their MAC, serial number and current state."
                         : "Discovered devices, serial numbers and upgrade progress appear here.")
                        .font(.system(size: 10.5, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textTertiary)
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity, minHeight: 120)
            } else {
                VStack(spacing: 0) {
                    deviceHeaderRow
                    ForEach(model.legacyDevices) { device in
                        Divider().overlay(Color.white.opacity(0.08))
                        deviceRow(device)
                    }
                }
                .background(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(Color.white.opacity(0.035))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
                )
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
            }

            if !model.legacyProgress.isEmpty {
                HStack(spacing: 9) {
                    ProgressView()
                        .controlSize(.small)
                    Text(model.legacyProgress)
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Palette.accent)
                    Spacer()
                }
                .padding(10)
                .background(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Palette.accent.opacity(0.10))
                )
            }
        }
        .glassCard(radius: 24, padding: 18)
    }

    private var deviceHeaderRow: some View {
        HStack(spacing: 10) {
            Text("STATUS")
                .frame(width: 112, alignment: .leading)
            Text("MAC ADDRESS")
                .frame(width: 138, alignment: .leading)
            Text("SERIAL NUMBER")
                .frame(maxWidth: .infinity, alignment: .leading)
            Text("BLOCKS")
                .frame(width: 60, alignment: .trailing)
        }
        .font(.system(size: 9.5, weight: .bold, design: .rounded))
        .foregroundStyle(Palette.textTertiary)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
    }

    private func deviceRow(_ device: DeviceModel) -> some View {
        HStack(spacing: 10) {
            HStack(spacing: 6) {
                Image(systemName: statusIcon(device))
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(statusColor(device))
                Text(device.statusLabel)
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(statusColor(device))
                    .lineLimit(1)
            }
            .frame(width: 112, alignment: .leading)

            Text(device.mac)
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundStyle(Palette.textPrimary.opacity(0.9))
                .frame(width: 138, alignment: .leading)

            Text(device.displaySN)
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundStyle(Palette.textPrimary.opacity(0.88))
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(maxWidth: .infinity, alignment: .leading)

            Text("\(device.receivedBlocks)")
                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                .foregroundStyle(Palette.textSecondary)
                .frame(width: 60, alignment: .trailing)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
    }

    // MARK: - Controls

    private var controls: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                if !model.legacyState.bound {
                    Button {
                        model.bindLegacy()
                    } label: {
                        Label(model.legacyBinding ? "Binding…" : "Bind Interface", systemImage: "link")
                            .frame(minWidth: 120)
                    }
                    .buttonStyle(.glassProminent)
                    .tint(Palette.accent)
                    .controlSize(.large)
                    .disabled(model.legacyBinding || model.selectedLegacyInterface == nil || !model.backendReady)
                    .accessibilityLabel("Bind Interface")
                } else {
                    if model.legacyState.sending {
                        Button {
                            model.stopLegacy()
                        } label: {
                            Label("Stop", systemImage: "stop.fill")
                                .frame(minWidth: 110)
                        }
                        .buttonStyle(.glassProminent)
                        .tint(Palette.red)
                        .controlSize(.large)
                        .accessibilityLabel("Stop legacy operation")
                    } else {
                        Button {
                            model.startLegacy()
                        } label: {
                            Label("Start", systemImage: "play.fill")
                                .frame(minWidth: 110)
                        }
                        .buttonStyle(.glassProminent)
                        .tint(Palette.green)
                        .controlSize(.large)
                        .disabled(
                            !model.legacyState.ready
                            || (!model.legacyUpgrade && !model.legacyReset)
                            || (model.legacyUpgrade && model.legacyFirmware == nil)
                        )
                        .accessibilityLabel("Start legacy operation")
                    }
                    Button {
                        model.unbindLegacy()
                    } label: {
                        Label("Unbind", systemImage: "link.badge.plus")
                    }
                    .buttonStyle(.glass)
                    .controlSize(.large)
                    .disabled(model.legacyState.sending)
                    .accessibilityLabel("Unbind Interface")
                }

                VStack(alignment: .leading, spacing: 2) {
                    if let iface = model.legacyState.interface {
                        Text("Bound to \(iface.name) · \(iface.mac)")
                            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                            .foregroundStyle(Palette.textPrimary.opacity(0.9))
                        Text(model.legacyState.sending
                             ? "Sending frames · \(model.legacyReset ? "reset" : "")\(model.legacyReset && model.legacyUpgrade ? " + " : "")\(model.legacyUpgrade ? "upgrade" : "")"
                             : "Filters: ether proto 0x88be and ether dst host \(iface.mac)")
                            .font(.system(size: 10.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Palette.textSecondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    } else {
                        Text("No interface bound")
                            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                            .foregroundStyle(Palette.textSecondary)
                        Text("Select an adapter, then bind to begin discovery.")
                            .font(.system(size: 10.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Palette.textTertiary)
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
