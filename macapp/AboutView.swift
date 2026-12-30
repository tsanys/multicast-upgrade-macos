import SwiftUI

struct AboutView: View {
    @ObservedObject var model: AppModel
    let onClose: () -> Void

    private var appVersion: String {
        (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0.4.1"
    }

    var body: some View {
        VStack(spacing: 16) {
            BrandIcon(size: 76)
                .padding(.top, 6)
            VStack(spacing: 4) {
                Text("Multicast Upgrade Tool")
                    .font(.system(size: 21, weight: .bold, design: .rounded))
                    .foregroundStyle(Palette.textPrimary)
                Text("Version \(appVersion)")
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
                Text("ONU firmware upgrade & factory reset for macOS")
                    .font(.system(size: 12, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
            }

            VStack(alignment: .leading, spacing: 10) {
                aboutRow(
                    icon: "dot.radiowaves.left.and.right",
                    tint: Palette.accent,
                    title: "Gala v1.3 protocol",
                    detail: "UDP multicast 225.0.0.0:9999 · 1062-byte frames · BootBase 0x100 / ImageBin 0x200 · 16-bit folded checksum"
                )
                aboutRow(
                    icon: "network",
                    tint: Palette.cyan,
                    title: "Legacy 0x88BE protocol",
                    detail: "Raw Ethernet discovery, batched firmware upgrade and factory reset via BPF/libpcap"
                )
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(Color.white.opacity(0.045))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
            )

            HStack(spacing: 8) {
                InfoChip(icon: "cpu", text: "Python backend \(model.backendVersion.isEmpty ? "not connected" : model.backendVersion)")
                InfoChip(icon: "swift", text: "SwiftUI native front-end")
            }

            Text("Reverse engineered from MulticastUpgradeTool.exe v1.3 (c) 2020 galachip. Intended for authorized device recovery and lab use.")
                .font(.system(size: 10, weight: .medium, design: .rounded))
                .foregroundStyle(Palette.textTertiary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)

            Button("Close", action: onClose)
                .buttonStyle(.glassProminent)
                .tint(Palette.accent)
                .controlSize(.large)
                .keyboardShortcut(.cancelAction)
        }
        .padding(26)
        .frame(width: 470)
        .background(LiquidBackground())
    }

    private func aboutRow(icon: String, tint: Color, title: String, detail: String) -> some View {
        HStack(alignment: .top, spacing: 11) {
            ZStack {
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(tint.opacity(0.18))
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(tint)
            }
            .frame(width: 30, height: 30)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(Palette.textPrimary)
                Text(detail)
                    .font(.system(size: 11, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
    }
}
