import SwiftUI

enum Palette {
    static let accent = Color(red: 0.30, green: 0.66, blue: 1.00)
    static let cyan = Color(red: 0.20, green: 0.86, blue: 0.94)
    static let green = Color(red: 0.28, green: 0.90, blue: 0.62)
    static let amber = Color(red: 1.00, green: 0.76, blue: 0.30)
    static let red = Color(red: 1.00, green: 0.39, blue: 0.44)
    static let purple = Color(red: 0.66, green: 0.50, blue: 1.00)
    static let pink = Color(red: 1.00, green: 0.45, blue: 0.72)

    static let textPrimary = Color.white
    static let textSecondary = Color.white.opacity(0.68)
    static let textTertiary = Color.white.opacity(0.44)
    static let hairline = Color.white.opacity(0.12)
    static let cardFill = Color.white.opacity(0.035)
}

struct LiquidBackground: View {
    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(red: 0.035, green: 0.070, blue: 0.145),
                    Color(red: 0.030, green: 0.115, blue: 0.205),
                    Color(red: 0.070, green: 0.055, blue: 0.175)
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            Circle()
                .fill(Color(red: 0.10, green: 0.50, blue: 1.00).opacity(0.42))
                .frame(width: 540, height: 540)
                .blur(radius: 110)
                .offset(x: -430, y: -300)
            Circle()
                .fill(Palette.purple.opacity(0.36))
                .frame(width: 560, height: 560)
                .blur(radius: 130)
                .offset(x: 470, y: -240)
            Circle()
                .fill(Color(red: 0.00, green: 0.74, blue: 0.68).opacity(0.28))
                .frame(width: 500, height: 500)
                .blur(radius: 120)
                .offset(x: 360, y: 330)
            RadialGradient(
                colors: [Color.white.opacity(0.05), Color.clear],
                center: .topLeading,
                startRadius: 20,
                endRadius: 700
            )
        }
        .ignoresSafeArea()
    }
}

struct GlassCardModifier: ViewModifier {
    var radius: CGFloat = 26
    var padding: CGFloat = 20
    var tint: Color? = nil

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .padding(padding)
            .background(shape.fill(Palette.cardFill))
            .glassEffect(
                tint.map { Glass.regular.tint($0) } ?? .regular,
                in: shape
            )
            .overlay(
                shape.strokeBorder(
                    LinearGradient(
                        colors: [Color.white.opacity(0.28), Color.white.opacity(0.05)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 0.8
                )
                .allowsHitTesting(false)
            )
            .shadow(color: Color.black.opacity(0.26), radius: 24, x: 0, y: 12)
    }
}

extension View {
    func glassCard(radius: CGFloat = 26, padding: CGFloat = 20, tint: Color? = nil) -> some View {
        modifier(GlassCardModifier(radius: radius, padding: padding, tint: tint))
    }
}

struct StatusPill: View {
    let text: String
    let color: Color
    var icon: String? = nil
    var compact: Bool = false

    var body: some View {
        HStack(spacing: 5) {
            if let icon {
                Image(systemName: icon)
                    .font(.system(size: compact ? 9 : 10, weight: .bold))
            }
            Text(text)
                .font(.system(size: compact ? 10.5 : 12, weight: .semibold, design: .rounded))
                .lineLimit(1)
        }
        .foregroundStyle(color)
        .padding(.horizontal, compact ? 8 : 11)
        .padding(.vertical, compact ? 4 : 6)
        .background(Capsule().fill(color.opacity(0.14)))
        .overlay(Capsule().strokeBorder(color.opacity(0.32), lineWidth: 0.8))
    }
}

struct InfoChip: View {
    let icon: String
    let text: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: icon)
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(Palette.textSecondary)
            Text(text)
                .font(.system(size: 11, weight: .medium, design: .rounded))
                .foregroundStyle(Palette.textSecondary)
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 5)
        .background(Capsule().fill(Color.white.opacity(0.06)))
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.10), lineWidth: 0.6))
    }
}

func statusColor(_ device: DeviceModel) -> Color {
    if device.isSuccess { return Palette.green }
    if device.isTimeout { return Palette.amber }
    if device.isFailure { return Palette.red }
    if device.isActive { return Palette.accent }
    return Color.white.opacity(0.58)
}

func statusIcon(_ device: DeviceModel) -> String {
    if device.isSuccess { return "checkmark.circle.fill" }
    if device.isTimeout { return "clock.badge.exclamationmark.fill" }
    if device.isFailure { return "xmark.octagon.fill" }
    if device.isActive { return "arrow.triangle.2.circlepath" }
    return "circle.dashed"
}

func levelColor(_ level: String) -> Color {
    switch level.lowercased() {
    case "error": return Palette.red
    case "warning": return Palette.amber
    case "success": return Palette.green
    default: return Palette.accent
    }
}

func hexString(_ value: Int, width: Int = 4) -> String {
    String(format: "0x%0\(width)x", UInt32(truncatingIfNeeded: value))
}
