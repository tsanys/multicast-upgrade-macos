import SwiftUI

struct CardTitle: View {
    let icon: String
    let title: String
    var subtitle: String? = nil
    var tint: Color = Palette.accent

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            ZStack {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(tint.opacity(0.18))
                Image(systemName: icon)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(tint)
            }
            .frame(width: 32, height: 32)
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(.system(size: 15, weight: .semibold, design: .rounded))
                    .foregroundStyle(Palette.textPrimary)
                if let subtitle {
                    Text(subtitle)
                        .font(.system(size: 11, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                }
            }
            Spacer(minLength: 0)
        }
    }
}

struct BrandIcon: View {
    var size: CGFloat = 44

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.265, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [
                            Color(red: 0.30, green: 0.68, blue: 1.00),
                            Color(red: 0.10, green: 0.32, blue: 0.96)
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            RoundedRectangle(cornerRadius: size * 0.265, style: .continuous)
                .strokeBorder(Color.white.opacity(0.28), lineWidth: max(1, size * 0.025))
            Image(systemName: "arrow.up.arrow.down")
                .font(.system(size: size * 0.44, weight: .semibold))
                .foregroundStyle(Color.white)
        }
        .frame(width: size, height: size)
        .shadow(color: Color(red: 0.10, green: 0.36, blue: 1.00).opacity(0.45), radius: size * 0.28, x: 0, y: size * 0.14)
    }
}

struct InlineNotice: View {
    let text: String
    var color: Color = Palette.red
    var icon: String = "exclamationmark.triangle.fill"
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(color)
                .padding(.top, 1)
            Text(text)
                .font(.system(size: 12, weight: .medium, design: .rounded))
                .foregroundStyle(Palette.textPrimary.opacity(0.92))
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.glass)
                    .controlSize(.small)
            }
        }
        .padding(11)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(color.opacity(0.12))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(color.opacity(0.30), lineWidth: 0.8)
        )
    }
}

struct StatTile: View {
    let title: String
    let value: String
    var subtitle: String? = nil
    var icon: String
    var tint: Color = Palette.accent

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(tint)
                Spacer()
                Text(title)
                    .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(Palette.textSecondary)
            }
            Text(value)
                .font(.system(size: 24, weight: .bold, design: .rounded))
                .foregroundStyle(Palette.textPrimary)
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.65)
            if let subtitle {
                Text(subtitle)
                    .font(.system(size: 10.5, weight: .medium, design: .rounded))
                    .foregroundStyle(Palette.textTertiary)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .fill(Color.white.opacity(0.05))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
        )
    }
}

struct FileSelectionRow: View {
    let title: String
    let badge: String
    let icon: String
    let tint: Color
    let file: SelectedFile?
    let enabled: Bool
    let onChoose: () -> Void
    let onClear: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .fill(tint.opacity(0.18))
                Image(systemName: icon)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(tint)
            }
            .frame(width: 36, height: 36)

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 7) {
                    Text(title)
                        .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Palette.textPrimary)
                    Text(badge)
                        .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                        .foregroundStyle(tint)
                        .padding(.horizontal, 5)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(tint.opacity(0.14)))
                }
                if let file {
                    Text(file.name)
                        .font(.system(size: 12, weight: .medium, design: .monospaced))
                        .foregroundStyle(Palette.textPrimary.opacity(0.92))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text(file.sizeText)
                        .font(.system(size: 10.5, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                } else {
                    Text("No file selected")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textTertiary)
                    Text("Click Choose to browse")
                        .font(.system(size: 10.5, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textTertiary)
                }
            }
            Spacer(minLength: 6)
            if file != nil {
                Button(action: onClear) {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .bold))
                }
                .buttonStyle(.glass)
                .controlSize(.small)
                .disabled(!enabled)
                .help("Clear selected file")
                .accessibilityLabel("Clear \(title)")
            }
            Button(file == nil ? "Choose…" : "Change…", action: onChoose)
                .buttonStyle(.glass)
                .controlSize(.small)
                .disabled(!enabled)
                .accessibilityLabel(file == nil ? "Choose \(title)" : "Change \(title)")
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(Color.white.opacity(0.045))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(Color.white.opacity(0.10), lineWidth: 0.7)
        )
    }
}

private let activityTimeFormatter: DateFormatter = {
    let formatter = DateFormatter()
    formatter.dateFormat = "HH:mm:ss"
    return formatter
}()

struct ActivityLogCard: View {
    let title: String
    let logs: [LogEntry]
    let onClear: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                CardTitle(
                    icon: "terminal.fill",
                    title: title,
                    subtitle: "\(logs.count) message\(logs.count == 1 ? "" : "s")",
                    tint: Palette.cyan
                )
                Spacer()
                Button("Clear", action: onClear)
                    .buttonStyle(.glass)
                    .controlSize(.small)
                    .disabled(logs.isEmpty)
                    .accessibilityLabel("Clear log")
            }

            Divider().overlay(Color.white.opacity(0.10))

            if logs.isEmpty {
                VStack(spacing: 8) {
                    Image(systemName: "text.alignleft")
                        .font(.system(size: 20, weight: .medium))
                        .foregroundStyle(Palette.textTertiary)
                    Text("No activity yet")
                        .font(.system(size: 12, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                }
                .frame(maxWidth: .infinity, minHeight: 150)
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 6) {
                            ForEach(logs) { entry in
                                HStack(alignment: .top, spacing: 8) {
                                    Circle()
                                        .fill(levelColor(entry.level))
                                        .frame(width: 6, height: 6)
                                        .padding(.top, 4.5)
                                    Text(activityTimeFormatter.string(from: entry.date))
                                        .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                                        .foregroundStyle(Palette.textTertiary)
                                    Text(entry.message)
                                        .font(.system(size: 11.5, weight: .regular, design: .monospaced))
                                        .foregroundStyle(
                                            entry.level == "error"
                                                ? Palette.red.opacity(0.95)
                                                : (entry.level == "warning" ? Palette.amber.opacity(0.95) : Palette.textPrimary.opacity(0.88))
                                        )
                                        .textSelection(.enabled)
                                        .fixedSize(horizontal: false, vertical: true)
                                    Spacer(minLength: 0)
                                }
                                .id(entry.id)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    .frame(minHeight: 145, maxHeight: 195)
                    .onChange(of: logs.count) { _, _ in
                        if let last = logs.last {
                            withAnimation(.easeOut(duration: 0.18)) {
                                proxy.scrollTo(last.id, anchor: .bottom)
                            }
                        }
                    }
                }
            }
        }
        .glassCard(radius: 24, padding: 18)
    }
}

struct FieldLabel: View {
    let text: String
    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .semibold, design: .rounded))
            .foregroundStyle(Palette.textSecondary)
    }
}
