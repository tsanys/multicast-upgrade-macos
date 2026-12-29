import SwiftUI

struct ContentView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        ZStack {
            LiquidBackground()
            HStack(spacing: 0) {
                sidebar
                Rectangle()
                    .fill(Color.white.opacity(0.08))
                    .frame(width: 1)
                detail
            }
        }
        .frame(minWidth: 1040, minHeight: 720)
        .preferredColorScheme(.dark)
        .sheet(isPresented: $model.showAbout) {
            AboutView(model: model, onClose: { model.showAbout = false })
        }
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                BrandIcon(size: 36)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Multicast")
                        .font(.system(size: 13.5, weight: .bold, design: .rounded))
                        .foregroundStyle(Palette.textPrimary)
                    Text("Upgrade Tool")
                        .font(.system(size: 13.5, weight: .bold, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                }
                Spacer(minLength: 0)
            }
            .padding(.top, 18)
            .padding(.horizontal, 14)

            VStack(spacing: 6) {
                ForEach(AppSection.allCases) { item in
                    sidebarButton(item)
                }
            }
            .padding(.horizontal, 10)

            Spacer(minLength: 0)

            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    Circle()
                        .fill(model.backendReady ? Palette.green : Palette.red)
                        .frame(width: 7, height: 7)
                    Text(model.backendReady ? "Backend ready" : "Backend offline")
                        .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(Palette.textSecondary)
                    Spacer(minLength: 0)
                }
                if !model.backendVersion.isEmpty {
                    Text("Protocol engine v\(model.backendVersion)")
                        .font(.system(size: 10, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textTertiary)
                }
                Button {
                    model.showAbout = true
                } label: {
                    Label("About", systemImage: "info.circle")
                        .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .buttonStyle(.glass)
                .controlSize(.regular)
                .accessibilityLabel("About")
            }
            .padding(12)
            .background(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(Color.white.opacity(0.04))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(Color.white.opacity(0.09), lineWidth: 0.7)
            )
            .padding(.horizontal, 12)
            .padding(.bottom, 14)
        }
        .frame(width: 224)
        .background(Color.white.opacity(0.025))
    }

    private func sidebarButton(_ item: AppSection) -> some View {
        let selected = model.section == item
        return Button {
            withAnimation(.snappy(duration: 0.22)) {
                model.section = item
            }
        } label: {
            HStack(spacing: 10) {
                Image(systemName: item.icon)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(selected ? Palette.accent : Palette.textSecondary)
                    .frame(width: 20)
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.title)
                        .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(selected ? Palette.textPrimary : Palette.textSecondary)
                    Text(item.subtitle)
                        .font(.system(size: 9.5, weight: .medium, design: .rounded))
                        .foregroundStyle(Palette.textTertiary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
                if item == .gala && model.galaRunning {
                    Circle().fill(Palette.green).frame(width: 6, height: 6)
                }
                if item == .legacy && model.legacyState.sending {
                    Circle().fill(Palette.green).frame(width: 6, height: 6)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 13, style: .continuous)
                    .fill(selected ? Color.white.opacity(0.10) : Color.clear)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 13, style: .continuous)
                    .strokeBorder(
                        selected ? Palette.accent.opacity(0.35) : Color.clear,
                        lineWidth: 0.8
                    )
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(item.title)
        .keyboardShortcut(item == .gala ? "1" : "2", modifiers: .command)
    }

    // MARK: - Detail

    @ViewBuilder
    private var detail: some View {
        switch model.section {
        case .gala:
            GalaView(model: model)
        case .legacy:
            LegacyView(model: model)
        }
    }
}
