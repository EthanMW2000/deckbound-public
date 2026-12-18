import SwiftUI

/// Utility-first Phone felt palette, Georgia serif display titles, copper primary actions, and WUBRG/Riftbound domain hues.
enum Theme {
    // Phone felt surfaces
    static let bg = Color(hex: 0x1b201d)
    static let bgDark = Color(hex: 0x151916)
    static let barBg = Color(hex: 0x1c211e)
    static let surface = Color(hex: 0x252b25).opacity(0.65)
    static let surface2 = Color(hex: 0x252b25)
    static let surface3 = Color(hex: 0xabb5a3).opacity(0.18)
    static let buttonSurface = Color(hex: 0xbfc9a7).opacity(0.08)
    static let buttonBorder = Color(hex: 0x8c9271).opacity(0.38)
    static let inputBorder = Color(hex: 0x849482).opacity(0.38)
    static let line = Color(hex: 0xa9b5a5).opacity(0.18)
    static let line2 = Color(hex: 0xb3bbaa).opacity(0.28)

    // Ink
    static let text = Color(hex: 0xeee8dc)
    static let muted = Color(hex: 0xc1bdb0)
    static let faint = Color(hex: 0x85867b)
    static let kicker = Color(hex: 0xdcbaa3)

    // Copper primary & foil
    static let accent = Color(hex: 0xefb18b)
    static let accent2 = Color(hex: 0xf6c09b)
    static let accentDeep = Color(hex: 0xb9714a)
    static let accentBorder = Color(hex: 0xf9cba7)
    static let accentInk = Color(hex: 0x221810)
    static let copper = LinearGradient(colors: [accent2, accentDeep], startPoint: .top, endPoint: .bottom)
    static let gold = copper

    // Semantic
    static let good = Color(hex: 0x4fb37a)
    static let bad = Color(hex: 0xe5534b)
    static let warn = Color(hex: 0xffc5a0)
    static let missingBg = Color(hex: 0xbc8862).opacity(0.12)
    static let missingBorder = Color(hex: 0xdfaa86)
    static let missingText = Color(hex: 0xf0cfb5)
    static let curveBar = Color(hex: 0x83a69b)

    // All 6 Riftbound domains + all 5 Magic WUBRG colors
    static let riftboundDomains = ["Fury", "Calm", "Mind", "Body", "Chaos", "Order"]
    static let magicColors = ["White", "Blue", "Black", "Red", "Green"]
    static let allDomainNames = riftboundDomains + magicColors

    static let domains: [String: Color] = [
        // Riftbound
        "Fury": Color(hex: 0xe5534b),
        "Calm": Color(hex: 0x4fb37a),
        "Mind": Color(hex: 0x4f8ee6),
        "Body": Color(hex: 0xeb8f3d),
        "Chaos": Color(hex: 0xa466d1),
        "Order": Color(hex: 0xdcc94e),
        // Magic WUBRG (Black uses muted violet-gray dot for legibility on dark surfaces)
        "White": Color(hex: 0xf6e9c3),
        "Blue": Color(hex: 0x61a8d4),
        "Black": Color(hex: 0xa698ad),
        "Red": Color(hex: 0xe77965),
        "Green": Color(hex: 0x6fab7e),
    ]

    static let domainHex: [String: UInt32] = [
        "Fury": 0xe5534b, "Calm": 0x4fb37a, "Mind": 0x4f8ee6,
        "Body": 0xeb8f3d, "Chaos": 0xa466d1, "Order": 0xdcc94e,
        "White": 0xf6e9c3, "Blue": 0x61a8d4, "Black": 0xa698ad,
        "Red": 0xe77965, "Green": 0x6fab7e,
    ]

    /// Primary glow color for Card Detail's colored card-art halo.
    static func glowColor(for domains: [String]) -> Color {
        let active = domains.filter { $0 != "Colorless" }
        if active.count >= 2,
           let h1 = domainHex[active[0]], let h2 = domainHex[active[1]] {
            return Color.mix(hex: h1, with: h2, weight: 0.5)
        }
        if let first = active.first, let c = self.domains[first] {
            return c
        }
        return Color(hex: 0x61b8a4)
    }

    static func serif(_ size: CGFloat, relativeTo style: Font.TextStyle = .title) -> Font {
        .custom("Georgia", size: size, relativeTo: style)
    }

    static func kickerFont(_ size: CGFloat = 10) -> Font {
        .system(size: size, weight: .semibold, design: .monospaced)
    }

    /// Same palette and hash as the web's `personColor`, so a person has one color everywhere.
    static func person(_ id: String?) -> Color {
        guard let id else { return surface3 }
        var h: UInt32 = 0
        for ch in id.unicodeScalars { h = h &* 31 &+ ch.value }
        let hues: [Double] = [38, 200, 330, 150, 265, 15, 95]
        return Color(hsl: hues[Int(h % UInt32(hues.count))], 0.68, 0.64)
    }
}

extension Color {
    init(hex: UInt32) {
        self.init(
            red: Double(hex >> 16 & 0xff) / 255,
            green: Double(hex >> 8 & 0xff) / 255,
            blue: Double(hex & 0xff) / 255
        )
    }

    static func mix(hex a: UInt32, with b: UInt32, weight: Double) -> Color {
        let r1 = Double(a >> 16 & 0xff) / 255, g1 = Double(a >> 8 & 0xff) / 255, b1 = Double(a & 0xff) / 255
        let r2 = Double(b >> 16 & 0xff) / 255, g2 = Double(b >> 8 & 0xff) / 255, b2 = Double(b & 0xff) / 255
        let w = max(0, min(1, weight))
        return Color(red: r1 * w + r2 * (1 - w), green: g1 * w + g2 * (1 - w), blue: b1 * w + b2 * (1 - w))
    }

    init(hsl h: Double, _ s: Double, _ l: Double) {
        let b = l + s * min(l, 1 - l)
        self.init(hue: h / 360, saturation: b == 0 ? 0 : 2 * (1 - l / b), brightness: b)
    }
}

/// Fine near-black Phone felt backdrop with a quiet diagonal cross-hatch weave.
struct Backdrop: View {
    var body: some View {
        ZStack {
            Theme.bg
            Canvas { ctx, size in
                let step: CGFloat = 6
                let maxDim = size.width + size.height
                var darkLines = Path()
                var lightLines = Path()
                var d: CGFloat = -size.height
                while d < maxDim {
                    darkLines.move(to: CGPoint(x: d, y: 0))
                    darkLines.addLine(to: CGPoint(x: d + size.height, y: size.height))
                    lightLines.move(to: CGPoint(x: d + size.height, y: 0))
                    lightLines.addLine(to: CGPoint(x: d, y: size.height))
                    d += step
                }
                ctx.stroke(darkLines, with: .color(Color(hex: 0x020705).opacity(0.07)), lineWidth: 0.75)
                ctx.stroke(lightLines, with: .color(Color(hex: 0xa9aba4).opacity(0.015)), lineWidth: 0.75)
            }
            .allowsHitTesting(false)
        }
        .ignoresSafeArea()
    }
}

private struct CustomBackButtonModifier: ViewModifier {
    @Environment(\.dismiss) private var dismiss

    func body(content: Content) -> some View {
        content
            .navigationBarBackButtonHidden(true)
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button { dismiss() } label: {
                        DeckIcon.back.image(size: 18)
                            .foregroundStyle(Theme.text)
                    }
                    .accessibilityLabel("Back")
                    .accessibilityIdentifier("custom-back-button")
                }
            }
    }
}

extension View {
    /// Replaces the stock iOS back chevron with the custom hand-drawn `DeckIcon.back` glyph.
    func customBackButton() -> some View {
        modifier(CustomBackButtonModifier())
    }
    /// The themed page: Phone felt backdrop behind scroll/list content, dark felt bars.
    func page() -> some View {
        scrollContentBackground(.hidden)
            .background(Backdrop())
            .toolbarBackground(Theme.barBg.opacity(0.94), for: .navigationBar)
    }

    /// Subtle dark felt surface card.
    func panel(radius: CGFloat = 12, padding: CGFloat = 14) -> some View {
        self.padding(padding)
            .background(Theme.bgDark.opacity(0.65), in: RoundedRectangle(cornerRadius: radius))
            .overlay(RoundedRectangle(cornerRadius: radius).strokeBorder(Theme.line))
    }

    func cardShadow() -> some View {
        shadow(color: .black.opacity(0.45), radius: 2, y: 1)
            .shadow(color: .black.opacity(0.5), radius: 8, y: 4)
    }
}

/// Top utility header: copper LogoMark + uppercase monospace kicker + Georgia serif display title.
struct UtilityHeader: View {
    let kicker: String
    let title: String
    var subtitle: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                LogoMark(size: 24)
                Text(kicker.uppercased())
                    .font(Theme.kickerFont(10))
                    .tracking(0.8)
                    .foregroundStyle(Theme.kicker)
                    .lineLimit(1)
            }
            Text(title)
                .font(Theme.serif(30, relativeTo: .largeTitle))
                .foregroundStyle(Theme.text)
                .lineLimit(2)
            if let subtitle, !subtitle.isEmpty {
                Text(subtitle)
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.bottom, 10)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.line).frame(height: 1)
        }
    }
}

/// Domain or Magic color tag with visible label and colored dot (`11-components.png`).
struct DomainTag: View {
    let name: String
    var compact = false

    private var hex: UInt32 { Theme.domainHex[name] ?? 0x85867b }

    var body: some View {
        HStack(spacing: 5) {
            Circle()
                .fill(Color(hex: hex))
                .frame(width: compact ? 5.5 : 6.5, height: compact ? 5.5 : 6.5)
            Text(name)
                .lineLimit(1)
        }
        .font(.system(size: compact ? 10.5 : 11.5, weight: .semibold))
        .padding(.horizontal, compact ? 6 : 8)
        .padding(.vertical, compact ? 3 : 4)
        .foregroundStyle(Color.mix(hex: hex, with: 0xfff7ed, weight: 0.43))
        .background(Color.mix(hex: hex, with: 0x201b19, weight: 0.18), in: RoundedRectangle(cornerRadius: 5))
        .fixedSize(horizontal: true, vertical: true)
    }
}

/// Inline rectangular `- qty +` stepper (`11-components.png` & `ios-utility.png`).
struct InlineStepper: View {
    let value: Int
    var minValue: Int = 0
    var maxValue: Int = 99
    var disabled: Bool = false
    var decrementLabel: String = "Decrease"
    var incrementLabel: String = "Increase"
    let onChange: (Int) -> Void

    var body: some View {
        HStack(spacing: 0) {
            Button {
                onChange(-1)
            } label: {
                DeckIcon.remove.image(size: 13)
                    .frame(width: 30, height: 32)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .foregroundStyle(value <= minValue || disabled ? Theme.faint : Color(hex: 0xefdac8))
            .disabled(value <= minValue || disabled)
            .accessibilityLabel(decrementLabel)

            Text("\(value)")
                .font(.system(size: 13, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(Theme.text)
                .frame(minWidth: 22)

            Button {
                onChange(1)
            } label: {
                DeckIcon.add.image(size: 13)
                    .frame(width: 30, height: 32)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .foregroundStyle(value >= maxValue || disabled ? Theme.faint : Color(hex: 0xefdac8))
            .disabled(value >= maxValue || disabled)
            .accessibilityLabel(incrementLabel)
        }
        .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 6))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.line2))
    }
}

/// Compact rectangular filter dropdown matching `ios-utility.png` & `11-components.png`.
struct FilterMenu: View {
    let label: String
    @Binding var selection: String
    let options: [(tag: String, title: String)]
    var activeTagEmpty = true

    private var isFiltered: Bool { activeTagEmpty && !selection.isEmpty }
    private var currentTitle: String {
        if selection.isEmpty { return label }
        return options.first { $0.tag == selection }?.title ?? label
    }

    var body: some View {
        Menu {
            Picker(label, selection: $selection) {
                ForEach(options, id: \.tag) { Text($0.title).tag($0.tag) }
            }
        } label: {
            HStack(spacing: 3) {
                Text(currentTitle)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
                Spacer(minLength: 0)
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(isFiltered ? Theme.accent : Theme.muted)
            }
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(Theme.text)
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, minHeight: 32)
            .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(isFiltered ? Theme.accent : Theme.line2))
        }
        .accessibilityLabel(label)
    }
}

enum ChipStyle { case plain, good, bad, gold, onArt }

struct Chip: View {
    let text: String
    var style: ChipStyle = .plain
    var dot: Color? = nil
    var color: Color? = nil
    var truncates = false

    var body: some View {
        HStack(spacing: 5) {
            if let dot { Circle().fill(dot).frame(width: 6, height: 6) }
            Text(text).lineLimit(1)
        }
        .font(.system(size: 11, weight: .semibold))
        .padding(.horizontal, 7).padding(.vertical, 3.5)
        .foregroundStyle(color ?? fg)
        .background(bg, in: RoundedRectangle(cornerRadius: 5))
        .overlay { if style == .onArt { RoundedRectangle(cornerRadius: 5).strokeBorder(Color.white.opacity(0.14)) } }
        .fixedSize(horizontal: !truncates, vertical: true)
    }

    private var fg: Color {
        switch style {
        case .plain: Theme.muted
        case .good: Theme.good
        case .bad: Theme.bad
        case .gold: Theme.accent
        case .onArt: Color(hex: 0xfff7e4)
        }
    }

    private var bg: AnyShapeStyle {
        switch style {
        case .plain: AnyShapeStyle(Theme.surface2)
        case .good: AnyShapeStyle(Theme.good.opacity(0.16))
        case .bad: AnyShapeStyle(Theme.bad.opacity(0.16))
        case .gold: AnyShapeStyle(Theme.accent.opacity(0.16))
        case .onArt: AnyShapeStyle(Color(hex: 0x161916).opacity(0.92))
        }
    }
}

struct OwnerChip: View {
    let id: String?
    let name: String?
    var truncates = false
    var body: some View { Chip(text: name ?? "Unassigned", dot: id == nil ? Theme.faint : Theme.person(id), truncates: truncates) }
}

struct Avatar: View {
    let id: String?
    let name: String?
    var size: CGFloat = 32
    var body: some View {
        Text(String((name ?? "?").trimmingCharacters(in: .whitespaces).prefix(1)).uppercased())
            .font(.system(size: size * 0.4, weight: .bold))
            .foregroundStyle(id == nil ? Theme.muted : Theme.accentInk)
            .frame(width: size, height: size)
            .background(Theme.person(id), in: Circle())
    }
}

/// Copper primary button matching `ios-utility.png`.
struct PrimaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.bold))
            .padding(.horizontal, 14).padding(.vertical, 10)
            .foregroundStyle(Theme.accentInk)
            .background(Theme.accent, in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.accentBorder.opacity(0.85)))
            .opacity(!isEnabled ? 0.45 : configuration.isPressed ? 0.82 : 1)
    }
}

/// Secondary rectangular felt button matching `ios-utility.png`.
struct PillButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.semibold))
            .padding(.horizontal, 13).padding(.vertical, 9)
            .foregroundStyle(Theme.text)
            .background(configuration.isPressed ? Theme.surface3 : Theme.buttonSurface, in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.buttonBorder))
            .opacity(isEnabled ? 1 : 0.45)
    }
}

/// Compact square icon button, e.g. deck line − / +.
struct IconButton: View {
    var deckIcon: DeckIcon? = nil
    var systemName: String? = nil
    var label: String
    let action: () -> Void

    init(icon: DeckIcon, label: String, action: @escaping () -> Void) {
        self.deckIcon = icon
        self.label = label
        self.action = action
    }

    init(systemName: String, label: String, action: @escaping () -> Void) {
        self.systemName = systemName
        self.label = label
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            Group {
                if let deckIcon {
                    deckIcon.image(size: 13)
                } else if let systemName {
                    Image(systemName: systemName).font(.system(size: 12, weight: .bold))
                }
            }
            .frame(width: 28, height: 28)
            .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.line2))
        }
        .buttonStyle(.plain)
        .foregroundStyle(Color(hex: 0xefdac8))
        .accessibilityLabel(label)
    }
}

/// A picker shown as a rounded felt dropdown.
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
            .padding(.horizontal, 12).padding(.vertical, 8)
            .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 7))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(selection.isEmpty ? Theme.line2 : Theme.accent))
        }
        .accessibilityLabel(label)
    }
}

/// Utility dark search field matching `ios-utility.png`.
struct SearchPill: View {
    let prompt: String
    @Binding var text: String
    var focus: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 8) {
            TextField(prompt, text: $text)
                .font(.subheadline)
                .autocorrectionDisabled()
                .focused(focus)
                .submitLabel(.search)
                .onSubmit { focus.wrappedValue = false }
            if !text.isEmpty {
                Button { text = "" } label: {
                    DeckIcon.remove.image(size: 14).foregroundStyle(Theme.muted)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 12)
        .frame(minHeight: 40)
        .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(focus.wrappedValue ? Theme.accent : Theme.inputBorder))
    }
}

/// Page title block (serif display title + muted line).
struct PageHead: View {
    let title: String
    let sub: String
    var kicker: String? = nil

    var body: some View {
        if let kicker {
            UtilityHeader(kicker: kicker, title: title, subtitle: sub)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(Theme.serif(30, relativeTo: .largeTitle)).foregroundStyle(Theme.text)
                if !sub.isEmpty {
                    Text(sub).font(.subheadline).foregroundStyle(Theme.muted)
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Section header with optional right-aligned annotation or count.
struct SectionLabel: View {
    let text: String
    var count: Int? = nil
    var trailing: String? = nil

    var body: some View {
        HStack(spacing: 8) {
            Text(text)
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Color(hex: 0xf3e7d7))
            if let count { Chip(text: "\(count)") }
            Spacer(minLength: 0)
            if let trailing {
                Text(trailing)
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
            }
        }
    }
}

struct EmptyNote: View {
    let text: String
    var body: some View {
        Text(text).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
            .frame(maxWidth: .infinity).padding(.vertical, 36).padding(.horizontal, 16)
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.line2, style: StrokeStyle(lineWidth: 1, dash: [5, 4])))
    }
}

/// The existing Deckbound card-stack logo restyled in copper foil (`16-logos.png`).
/// Same offsets, corners, and 4-point star cutout; only the finish changes to copper foil.
struct LogoMark: View {
    var size: CGFloat = 28
    var body: some View {
        Canvas { ctx, sz in
            ctx.scaleBy(x: sz.width / 32, y: sz.height / 32)
            func rotated(_ deg: Double, _ cx: CGFloat, _ cy: CGFloat) -> CGAffineTransform {
                CGAffineTransform(translationX: cx, y: cy).rotated(by: deg * .pi / 180).translatedBy(x: -cx, y: -cy)
            }
            let back = Path(roundedRect: CGRect(x: 4, y: 6, width: 16, height: 22), cornerRadius: 3).applying(rotated(-12, 12, 17))
            ctx.fill(back, with: .color(Color(hex: 0x77554b)))
            let tilt = rotated(8, 19, 14)
            let front = Path(roundedRect: CGRect(x: 11, y: 3, width: 16, height: 22), cornerRadius: 3).applying(tilt)
            ctx.fill(front, with: .linearGradient(Gradient(colors: [Color(hex: 0xf6c09b), Color(hex: 0xb9714a)]),
                                                  startPoint: CGPoint(x: 19, y: 3).applying(tilt),
                                                  endPoint: CGPoint(x: 19, y: 25).applying(tilt)))
            var star = Path()
            let pts: [(CGFloat, CGFloat)] = [
                (19.6, 9.5), (20.9, 13.2), (24.6, 14.5), (20.9, 15.8),
                (19.6, 19.5), (18.3, 15.8), (14.6, 14.5), (18.3, 13.2)
            ]
            star.addLines(pts.map { CGPoint(x: $0.0, y: $0.1) })
            star.closeSubpath()
            ctx.fill(star.applying(tilt), with: .color(Color(hex: 0x1d1505)))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// Placeholder card face for decks without a legend, styled in Phone felt + copper foil.
struct CardBack: View {
    var body: some View {
        GeometryReader { g in
            ZStack {
                LinearGradient(colors: [Color(hex: 0x2e221d), Color(hex: 0x171412)], startPoint: .topLeading, endPoint: .bottomTrailing)
                RadialGradient(colors: [Theme.accent.opacity(0.22), .clear], center: UnitPoint(x: 0.5, y: 0.45), startRadius: 0, endRadius: g.size.width * 0.55)
                RoundedRectangle(cornerRadius: g.size.width * 0.04).strokeBorder(Theme.accent.opacity(0.22)).padding(7)
                LogoMark(size: g.size.width * 0.38).opacity(0.9)
            }
        }
        .aspectRatio(744 / 1039, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.accent.opacity(0.28)))
    }
}
