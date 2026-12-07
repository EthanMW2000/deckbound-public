import SwiftUI

/// The web app's look (PR #6): near-black backdrop, translucent surfaces, gold accent, pill controls.
enum Theme {
    static let bg = Color(hex: 0x0a0c13)
    static let surface = Color.white.opacity(0.035)
    static let surface2 = Color.white.opacity(0.06)
    static let surface3 = Color.white.opacity(0.1)
    static let line = Color.white.opacity(0.07)
    static let line2 = Color.white.opacity(0.13)
    static let text = Color(hex: 0xeef0f7)
    static let muted = Color(hex: 0x8d94aa)
    static let faint = Color(hex: 0x5d6479)
    static let accent = Color(hex: 0xe8bb5e)
    static let accent2 = Color(hex: 0xf3d58f)
    static let accentInk = Color(hex: 0x1d1505)
    static let good = Color(hex: 0x63d097)
    static let bad = Color(hex: 0xf07a71)
    static let warn = Color(hex: 0xf0b45a)
    static let gold = LinearGradient(colors: [accent2, accent], startPoint: .top, endPoint: .bottom)
    static let domains: [String: Color] = [
        "Fury": Color(hex: 0xe5534b), "Calm": Color(hex: 0x4fb37a), "Mind": Color(hex: 0x4f8ee6),
        "Body": Color(hex: 0xeb8f3d), "Chaos": Color(hex: 0xa466d1), "Order": Color(hex: 0xdcc94e),
    ]
    /// Same palette and hash as the web's `personColor`, so a person has one color everywhere.
    static func person(_ id: String?) -> Color {
        guard let id else { return surface3 }
        var h: UInt32 = 0
        for ch in id.unicodeScalars { h = h &* 31 &+ ch.value }
        let hues: [Double] = [38, 200, 330, 150, 265, 15, 95]
        return Color(hsl: hues[Int(h % UInt32(hues.count))], 0.75, 0.66)
    }
}

extension Color {
    init(hex: UInt32) {
        self.init(red: Double(hex >> 16 & 0xff) / 255, green: Double(hex >> 8 & 0xff) / 255, blue: Double(hex & 0xff) / 255)
    }

    init(hsl h: Double, _ s: Double, _ l: Double) {
        let b = l + s * min(l, 1 - l)
        self.init(hue: h / 360, saturation: b == 0 ? 0 : 2 * (1 - l / b), brightness: b)
    }
}

/// The page backdrop: two soft glows (violet top right, gold top left) over the base color.
struct Backdrop: View {
    var body: some View {
        ZStack {
            Theme.bg
            RadialGradient(colors: [Color(red: 120 / 255, green: 110 / 255, blue: 1).opacity(0.12), .clear],
                           center: UnitPoint(x: 0.9, y: -0.05), startRadius: 0, endRadius: 520)
            RadialGradient(colors: [Theme.accent.opacity(0.09), .clear],
                           center: UnitPoint(x: -0.1, y: 0), startRadius: 0, endRadius: 420)
        }.ignoresSafeArea()
    }
}

extension View {
    /// The themed page: backdrop behind scroll/list content, dark bars.
    func page() -> some View {
        scrollContentBackground(.hidden)
            .background(Backdrop())
            .toolbarBackground(Theme.bg.opacity(0.72), for: .navigationBar)
    }

    /// A translucent rounded surface, like the web's `.panel`.
    func panel(radius: CGFloat = 20, padding: CGFloat = 16) -> some View {
        self.padding(padding)
            .background(LinearGradient(colors: [Color.white.opacity(0.045), Color.white.opacity(0.02)], startPoint: .top, endPoint: .bottom),
                        in: RoundedRectangle(cornerRadius: radius))
            .overlay(RoundedRectangle(cornerRadius: radius).strokeBorder(Theme.line))
    }

    func cardShadow() -> some View {
        shadow(color: .black.opacity(0.5), radius: 1, y: 1).shadow(color: .black.opacity(0.6), radius: 12, y: 8)
    }
}

enum ChipStyle { case plain, good, bad, gold, onArt }

struct Chip: View {
    let text: String
    var style: ChipStyle = .plain
    var dot: Color? = nil
    /// Overrides the text color, e.g. green "Legal" on an over-art chip.
    var color: Color? = nil

    var body: some View {
        HStack(spacing: 5) {
            if let dot { Circle().fill(dot).frame(width: 7, height: 7) }
            Text(text).lineLimit(1)
        }
        .font(.system(size: 11.5, weight: .semibold))
        .padding(.horizontal, 8).padding(.vertical, 4)
        .foregroundStyle(color ?? fg)
        .background(bg, in: Capsule())
        .overlay { if style == .onArt { Capsule().strokeBorder(Color.white.opacity(0.14)) } }
        .fixedSize()
    }

    private var fg: Color {
        switch style {
        case .plain: Theme.muted
        case .good: Theme.good
        case .bad: Theme.bad
        case .gold: Theme.accent
        case .onArt: .white
        }
    }

    private var bg: AnyShapeStyle {
        switch style {
        case .plain: AnyShapeStyle(Theme.surface2)
        case .good: AnyShapeStyle(Theme.good.opacity(0.12))
        case .bad: AnyShapeStyle(Theme.bad.opacity(0.12))
        case .gold: AnyShapeStyle(Theme.accent.opacity(0.13))
        case .onArt: AnyShapeStyle(.ultraThinMaterial.opacity(0.9))
        }
    }
}

struct OwnerChip: View {
    let id: String?
    let name: String?
    var body: some View { Chip(text: name ?? "Unassigned", dot: id == nil ? Theme.faint : Theme.person(id)) }
}

struct Avatar: View {
    let id: String?
    let name: String?
    var size: CGFloat = 32
    var body: some View {
        Text(String((name ?? "?").trimmingCharacters(in: .whitespaces).prefix(1)).uppercased())
            .font(.system(size: size * 0.4, weight: .bold))
            .foregroundStyle(id == nil ? Theme.muted : Color(hex: 0x0b0d14))
            .frame(width: size, height: size)
            .background(Theme.person(id), in: Circle())
    }
}

/// Gold gradient pill, the web's `button.primary`.
struct PrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.semibold))
            .padding(.horizontal, 16).padding(.vertical, 10)
            .foregroundStyle(Theme.accentInk)
            .background(Theme.gold, in: Capsule())
            .shadow(color: Theme.accent.opacity(0.28), radius: 9, y: 6)
            .opacity(configuration.isPressed ? 0.85 : 1)
    }
}

/// Translucent pill for secondary actions.
struct PillButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.medium))
            .padding(.horizontal, 14).padding(.vertical, 9)
            .foregroundStyle(Theme.text)
            .background(configuration.isPressed ? Theme.surface3 : Theme.surface2, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.line))
    }
}

/// Round icon button, e.g. the deck line's − / +.
struct IconButton: View {
    let systemName: String
    var label: String
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: systemName).font(.system(size: 12, weight: .bold))
                .frame(width: 28, height: 28)
                .background(.ultraThinMaterial, in: Circle())
                .overlay(Circle().strokeBorder(Theme.line))
        }
        .buttonStyle(.plain).foregroundStyle(Theme.text)
        .accessibilityLabel(label)
    }
}

/// A picker shown as a pill: the current choice and a chevron, opening a menu.
struct PillMenu: View {
    let label: String
    @Binding var selection: String
    let options: [(tag: String, title: String)]

    var body: some View {
        Menu {
            Picker(label, selection: $selection) {
                ForEach(options, id: \.tag) { Text($0.title).tag($0.tag) }
            }
        } label: {
            HStack(spacing: 6) {
                Text(options.first { $0.tag == selection }?.title ?? label).lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.muted)
            }
            .font(.subheadline.weight(.medium))
            .foregroundStyle(Theme.text)
            .padding(.horizontal, 13).padding(.vertical, 8)
            .background(Theme.surface2, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.line))
        }
        .accessibilityLabel(label)
    }
}

/// Pill text field with a leading magnifier, the web's `.search`.
struct SearchPill: View {
    let prompt: String
    @Binding var text: String
    var focus: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(Theme.faint)
            TextField(prompt, text: $text)
                .autocorrectionDisabled()
                .focused(focus)
                .submitLabel(.search)
                .onSubmit { focus.wrappedValue = false }
            if !text.isEmpty {
                Button { text = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.faint) }
                    .buttonStyle(.plain).accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(Theme.surface2, in: Capsule())
        .overlay(Capsule().strokeBorder(focus.wrappedValue ? Theme.accent.opacity(0.55) : Theme.line))
    }
}

/// The page title block: a big title and a muted line under it.
struct PageHead: View {
    let title: String
    let sub: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.system(size: 28, weight: .bold)).tracking(-0.6)
            Text(sub).font(.subheadline).foregroundStyle(Theme.muted)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Small uppercase section label, the web's `h3`.
struct SectionLabel: View {
    let text: String
    var count: Int? = nil
    var body: some View {
        HStack(spacing: 8) {
            Text(text.uppercased()).font(.system(size: 12, weight: .semibold)).tracking(1).foregroundStyle(Theme.muted)
            if let count { Chip(text: "\(count)") }
        }
    }
}

struct EmptyNote: View {
    let text: String
    var body: some View {
        Text(text).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
            .frame(maxWidth: .infinity).padding(.vertical, 44).padding(.horizontal, 16)
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.line2, style: StrokeStyle(lineWidth: 1, dash: [5, 4])))
    }
}

/// The Deckbound mark: a dark card behind a gold one with a star.
/// The website's `Logo` SVG (32×32 viewBox): a navy card behind a gold card with a four-point star.
struct LogoMark: View {
    var size: CGFloat = 28
    var body: some View {
        Canvas { ctx, sz in
            ctx.scaleBy(x: sz.width / 32, y: sz.height / 32)
            func rotated(_ deg: Double, _ cx: CGFloat, _ cy: CGFloat) -> CGAffineTransform {
                CGAffineTransform(translationX: cx, y: cy).rotated(by: deg * .pi / 180).translatedBy(x: -cx, y: -cy)
            }
            let navy = Path(roundedRect: CGRect(x: 4, y: 6, width: 16, height: 22), cornerRadius: 3).applying(rotated(-12, 12, 17))
            ctx.fill(navy, with: .color(Color(hex: 0x2a2e44)))
            let tilt = rotated(8, 19, 14)
            let gold = Path(roundedRect: CGRect(x: 11, y: 3, width: 16, height: 22), cornerRadius: 3).applying(tilt)
            ctx.fill(gold, with: .linearGradient(Gradient(colors: [Color(hex: 0xf6dc9b), Color(hex: 0xd9a441)]),
                                                 startPoint: CGPoint(x: 19, y: 3).applying(tilt), endPoint: CGPoint(x: 19, y: 25).applying(tilt)))
            var star = Path()
            let pts: [(CGFloat, CGFloat)] = [(19.6, 9.5), (20.9, 13.2), (24.6, 14.5), (20.9, 15.8), (19.6, 19.5), (18.3, 15.8), (14.6, 14.5), (18.3, 13.2)]
            star.addLines(pts.map { CGPoint(x: $0.0, y: $0.1) })
            star.closeSubpath()
            ctx.fill(star.applying(tilt), with: .color(Theme.accentInk))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// Placeholder card face for decks without a legend, the web's `.card-back`.
struct CardBack: View {
    var body: some View {
        GeometryReader { g in
            ZStack {
                LinearGradient(colors: [Color(hex: 0x23263a), Color(hex: 0x121521)], startPoint: .topLeading, endPoint: .bottomTrailing)
                RadialGradient(colors: [Theme.accent.opacity(0.22), .clear], center: UnitPoint(x: 0.5, y: 0.45), startRadius: 0, endRadius: g.size.width * 0.55)
                RoundedRectangle(cornerRadius: g.size.width * 0.04).strokeBorder(Theme.accent.opacity(0.18)).padding(7)
                LogoMark(size: g.size.width * 0.38).opacity(0.85)
            }
        }
        .aspectRatio(744 / 1039, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.accent.opacity(0.25)))
    }
}
