import AppKit
import SwiftUI

extension Color {
    init(_ hex: UInt32, opacity: Double = 1) {
        self.init(
            .sRGB, red: Double(hex >> 16) / 255, green: Double((hex >> 8) & 255) / 255,
            blue: Double(hex & 255) / 255, opacity: opacity)
    }
    static let ink = Color(0x192C32)
    static let secondaryInk = Color(0x56686D)
    static let softInk = Color(0x657476)
    static let paper = Color(0xFCFBF7)
    static let well = Color(0xF0F1EC)
    static let hairline = Color(0xE3E6DF)
    static let greenInk = Color(0x006E62)
    static let mint = Color(0x52E6C1)
    static let amber = Color(0xA5540A)
    static let orange = Color(0xFFAD53)
    static let coral = Color(0xB3412F)
    static let blueInk = Color(0x345F96)
    static let violet = Color(0x70509E)
    static let night = Color(0x162C31)
    static let pond = Color(0x244047)
}

extension Font {
    static func leo(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .rounded)
    }
}

extension Session {
    var tint: Color {
        switch state {
        case "approval", "error", "blocked": return .coral
        case "question", "unverified", "drift", "unfinished": return .amber
        case "running": return .greenInk
        case "waiting": return .blueInk
        case "done": return .greenInk
        default: return .secondaryInk
        }
    }
    var glyph: String {
        switch state {
        case "question": return "questionmark.circle.fill"
        case "approval": return "lock.fill"
        case "done": return "checkmark.circle.fill"
        case "paused": return "pause.circle.fill"
        case "waiting", "quiet": return "clock.fill"
        case "terminal": return "terminal"
        case "offline": return "bolt.slash.fill"
        case "running": return "waveform"
        case "idle": return "circle.dashed"
        default: return "exclamationmark.circle.fill"
        }
    }
}

extension GPU {
    var tint: Color {
        switch activity {
        case "Active": return .greenInk
        case "Resident": return .blueInk
        default: return .secondaryInk
        }
    }
}

struct Artwork {
    // Sample one transparent cell from the atlas. The bottom edges align with the compact control bar.
    static let poses: [NSImage] = {
        guard let resource = Bundle.main.url(forResource: "Leo", withExtension: "png"),
            let ref = NSImage(contentsOf: resource)?.cgImage(forProposedRect: nil, context: nil, hints: nil)
        else { return [] }
        let regions = [
            CGRect(x: 17, y: 0, width: 603, height: 607),
            CGRect(x: 640, y: 0, width: 597, height: 607),
            CGRect(x: 6, y: 616, width: 603, height: 631),
            CGRect(x: 619, y: 627, width: 628, height: 583),
        ]
        return regions.compactMap { rect in
            guard let cut = ref.cropping(to: rect) else { return nil }
            return NSImage(cgImage: cut, size: rect.size)
        }
    }()
}

struct Lion: View {
    var pose: Int
    var size: CGFloat
    var body: some View {
        Group {
            if Artwork.poses.indices.contains(pose) {
                Image(nsImage: Artwork.poses[pose]).resizable().interpolation(.high).scaledToFit()
            } else {
                Image(systemName: "pawprint.fill").resizable().scaledToFit().foregroundStyle(Color.orange)
            }
        }.frame(width: size, height: size, alignment: .bottom).accessibilityHidden(true)
    }
}

struct CapsuleTag: View {
    let title: String
    var color: Color = .greenInk
    var icon: String?
    var body: some View {
        HStack(spacing: 4) {
            if let icon { Image(systemName: icon).font(.system(size: 10, weight: .semibold)) }
            Text(title).lineLimit(1)
        }
        .font(.leo(11.5, .semibold)).foregroundStyle(color)
        .padding(.horizontal, 8).frame(height: 23)
        .background(Capsule().fill(color.opacity(0.095)))
        .fixedSize()
    }
}

struct ActionStyle: ButtonStyle {
    var tint: Color = .greenInk
    var filled = false
    var small = false
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.leo(small ? 12 : 13, .semibold))
            .foregroundStyle(filled ? .white : tint)
            .padding(.horizontal, small ? 10 : 13)
            .frame(height: small ? 27 : 33)
            .background(
                RoundedRectangle(cornerRadius: small ? 8 : 10)
                    .fill(filled ? tint : tint.opacity(configuration.isPressed ? 0.16 : 0.085))
            )
            .opacity(enabled ? (configuration.isPressed ? 0.75 : 1) : 0.45)
            .contentShape(Rectangle())
    }
}

struct IconButton: View {
    var icon: String
    var label: String
    var tint: Color = .secondaryInk
    var size: CGFloat = 29
    var active: Bool = false
    var action: () -> Void
    @State private var hover = false
    var body: some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: 13.5, weight: .semibold))
                .foregroundStyle(tint)
                .frame(width: size, height: size)
                .background(Circle().fill(tint.opacity(hover || active ? 0.13 : 0)))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(label).accessibilityLabel(label)
        .onHover { hover = $0 }
    }
}

struct LabelHeading: View {
    var label: String
    var amount: String? = nil
    var body: some View {
        HStack(spacing: 6) {
            Text(label).font(.leo(14, .bold)).foregroundStyle(Color.ink)
            if let amount {
                Text(amount).monospacedDigit().font(.leo(12, .semibold))
                    .foregroundStyle(Color.softInk)
            }
            Spacer()
        }
    }
}

struct Card<Content: View>: View {
    var pad: CGFloat = 14
    @ViewBuilder var content: () -> Content
    var body: some View {
        content().frame(maxWidth: .infinity, alignment: .leading).padding(pad)
            .background(RoundedRectangle(cornerRadius: 15, style: .continuous).fill(Color.white))
            .overlay(RoundedRectangle(cornerRadius: 15, style: .continuous).strokeBorder(Color.hairline))
    }
}

struct Meter: View {
    var value: Double?
    var tint: Color = .greenInk
    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.hairline)
                if let value {
                    Capsule().fill(tint).frame(width: g.size.width * min(max(value / 100, 0), 1))
                }
            }
        }.frame(height: 5)
    }
}

struct EmptyState: View {
    var pose: Int
    var title: String
    var bodyText: String
    var body: some View {
        VStack(spacing: 7) {
            Lion(pose: pose, size: 80).padding(.bottom, 6)
            Text(title).font(.leo(17, .bold)).foregroundStyle(Color.ink)
            Text(bodyText).font(.leo(13)).foregroundStyle(Color.secondaryInk)
                .lineSpacing(2).multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity).padding(.horizontal, 30).padding(.vertical, 26)
    }
}

struct Rule: View {
    var body: some View { Rectangle().fill(Color.hairline).frame(height: 1) }
}

struct BackButton: View {
    var text: String
    var action: () -> Void
    var body: some View {
        HStack {
            Button(action: action) {
                HStack(spacing: 5) {
                    Image(systemName: "chevron.left").font(.system(size: 10, weight: .heavy))
                    Text(text).font(.leo(13, .semibold))
                }.foregroundStyle(Color.greenInk)
            }.buttonStyle(.plain)
            Spacer()
        }
    }
}

struct RowButton<Content: View>: View {
    let action: () -> Void
    @ViewBuilder var content: () -> Content
    @State private var hover = false
    var body: some View {
        Button(action: action) {
            content().frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
                .background(
                    RoundedRectangle(cornerRadius: 10).fill(hover ? Color.greenInk.opacity(0.048) : .clear)
                        .padding(.horizontal, -7).padding(.vertical, -4))
        }.buttonStyle(.plain).onHover { hover = $0 }
    }
}

struct HeaderText: View {
    var title: String
    var subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.leo(19, .bold)).foregroundStyle(Color.ink)
            Text(subtitle).font(.leo(12.5, .medium)).foregroundStyle(Color.secondaryInk)
                .fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

extension View {
    func inspectorSurface() -> some View {
        self.font(.leo(13)).foregroundStyle(Color.ink).tint(.greenInk)
            .background(RoundedRectangle(cornerRadius: 23, style: .continuous).fill(Color.paper))
            .clipShape(RoundedRectangle(cornerRadius: 23, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 23, style: .continuous).strokeBorder(Color.ink.opacity(0.14)))
            .environment(\.colorScheme, .light)
    }
    func scrollBody() -> some View {
        self.padding(.horizontal, 19).padding(.vertical, 16).frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct LeoSwitch: ToggleStyle {
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        Button {
            configuration.isOn.toggle()
        } label: {
            HStack(spacing: 12) {
                configuration.label
                    .font(.leo(13.5, .semibold))
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                ZStack(alignment: configuration.isOn ? .trailing : .leading) {
                    Capsule().fill(configuration.isOn ? Color.greenInk : Color(0xA0AEAE))
                        .frame(width: 39, height: 23)
                    Circle().fill(.white).frame(width: 17, height: 17)
                        .shadow(color: .black.opacity(0.12), radius: 1, y: 1)
                        .padding(.horizontal, 3)
                }
            }
            .contentShape(Rectangle())
        }.buttonStyle(.plain).opacity(enabled ? 1 : 0.5)
            .accessibilityValue(configuration.isOn ? "On" : "Off")
            .accessibilityAddTraits(configuration.isOn ? .isSelected : [])
    }
}
