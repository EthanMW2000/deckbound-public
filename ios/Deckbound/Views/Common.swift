import SwiftUI

struct DomainDots: View {
    let domains: [String]
    var body: some View {
        HStack(spacing: 3) {
            ForEach(domains.filter { $0 != "Colorless" }, id: \.self) { d in
                Circle().fill(Theme.domains[d] ?? Theme.muted).frame(width: 9, height: 9)
                    .overlay(Circle().strokeBorder(Color.black.opacity(0.35), lineWidth: 1.5))
            }
        }
    }
}

/// Downloads card art with a memory cache. A load that fails (List rows often cancel theirs while scrolling) is retried,
/// and runs again whenever the view reappears, so art never sticks on the placeholder the way `AsyncImage` can.
final class CardImageLoader: @unchecked Sendable {
    static let shared = CardImageLoader()
    private let cache: NSCache<NSURL, UIImage> = {
        let c = NSCache<NSURL, UIImage>()
        c.countLimit = 300
        return c
    }()

    func cached(_ url: URL) -> UIImage? { cache.object(forKey: url as NSURL) }

    func load(_ url: URL) async -> UIImage? {
        if let hit = cached(url) { return hit }
        for attempt in 0..<3 {
            if attempt > 0 { try? await Task.sleep(for: .seconds(attempt)) }
            guard !Task.isCancelled else { return nil }
            if let (data, response) = try? await URLSession.shared.data(from: url),
               (response as? HTTPURLResponse)?.statusCode == 200,
               let image = UIImage(data: data) {
                cache.setObject(image, forKey: url as NSURL)
                return image
            }
        }
        return nil
    }
}

struct CardImage: View {
    let card: Card
    /// Fill the frame (cropping) instead of fitting, for art strips.
    var fill = false
    @State private var loaded: UIImage?

    var body: some View {
        Group {
            if let image = loaded ?? card.imageURL.flatMap(CardImageLoader.shared.cached) {
                Image(uiImage: image).resizable().aspectRatio(contentMode: fill ? .fill : .fit)
            } else {
                RoundedRectangle(cornerRadius: 8)
                    .fill(LinearGradient(colors: [Color(hex: 0x1c2030), Color(hex: 0x11141e)], startPoint: .topLeading, endPoint: .bottomTrailing))
                    .aspectRatio(card.orientation == "landscape" ? 1039 / 744 : 744 / 1039, contentMode: .fit)
                    .overlay(Text(card.name).font(.caption).foregroundStyle(Theme.muted).padding(6).multilineTextAlignment(.center))
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: fill ? 0 : 8))
        .task(id: card.imageURL) {
            loaded = nil
            guard let url = card.imageURL else { return }
            loaded = await CardImageLoader.shared.load(url)
        }
    }
}

/// A card shown art first: the image with corner chips, then its name and a short muted line.
struct CardTile<Sub: View>: View {
    let card: Card
    var corner: [(text: String, style: ChipStyle)] = []
    var title: String? = nil
    @ViewBuilder var sub: Sub

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            CardImage(card: card)
                .cardShadow()
                .overlay(alignment: .topTrailing) {
                    HStack(spacing: 4) { ForEach(corner, id: \.text) { Chip(text: $0.text, style: $0.style == .gold ? .gold : .onArt) } }
                        .padding(7)
                }
            VStack(alignment: .leading, spacing: 4) {
                Text(title ?? card.name).font(.system(size: 14, weight: .semibold)).lineLimit(1)
                HStack(spacing: 6) { sub }.font(.system(size: 12.5)).foregroundStyle(Theme.muted).lineLimit(1)
            }.padding(.horizontal, 2)
        }
        .contentShape(Rectangle())
    }
}

struct CardFacts: View {
    let card: Card
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(card.name).font(.title3.bold())
            HStack(alignment: .firstTextBaseline) {
                DomainDots(domains: card.domains)
                Text(([card.type, card.supertype ?? "", card.rarity]
                      + [card.energy.map { "\($0) energy" }, card.might.map { "\($0) might" }].compactMap { $0 })
                    .filter { !$0.isEmpty }.joined(separator: " · "))
            }.font(.subheadline).foregroundStyle(Theme.muted)
            CardText(text: card.readableText)
            Text("\(card.setName) #\(card.num.map(String.init) ?? "?") · \(money(card.price))"
                 + (card.priceFoil.map { " (foil \(money($0)))" } ?? ""))
                .font(.footnote).foregroundStyle(Theme.muted)
        }
    }
}

/// The guide's keyword glossary, fetched once and shared by every card's text.
@MainActor @Observable final class Keywords {
    static let shared = Keywords()
    private(set) var meanings: [String: String] = [:]
    private var loading = false

    func load() async {
        guard meanings.isEmpty, !loading else { return }
        loading = true
        defer { loading = false }
        if let g: Guide = try? await API.shared.get("guide") { meanings = g.keywords }
    }
}

/// Card text where each known [Keyword] or [Keyword 2] is a link that shows its meaning.
struct CardText: View {
    let text: String
    @State private var shown: (name: String, meaning: String)?

    var body: some View {
        Text(attributed)
            .tint(Theme.accent2)
            .environment(\.openURL, OpenURLAction { url in
                guard url.scheme == "deckbound-kw", let name = url.host(percentEncoded: false),
                      let meaning = Keywords.shared.meanings[name] else { return .discarded }
                shown = (name, meaning)
                return .handled
            })
            .alert(shown?.name ?? "", isPresented: Binding(get: { shown != nil }, set: { if !$0 { shown = nil } })) {
                Button("OK") { shown = nil }
            } message: { Text(shown?.meaning ?? "") }
            .task { await Keywords.shared.load() }
    }

    private var attributed: AttributedString {
        let meanings = Keywords.shared.meanings
        var out = AttributedString()
        var rest = text[...]
        while let m = rest.firstMatch(of: /\[([A-Z][\w-]*(?: [A-Z][\w-]*)*)(?: \d+)?\]/) {
            out += AttributedString(String(rest[..<m.range.lowerBound]))
            var piece = AttributedString(String(m.output.0))
            let name = String(m.output.1)
            if meanings[name] != nil, let url = URL(string: "deckbound-kw://\(name.addingPercentEncoding(withAllowedCharacters: .urlHostAllowed) ?? name)") {
                piece.link = url
                piece.underlineStyle = .single
            }
            out += piece
            rest = rest[m.range.upperBound...]
        }
        out += AttributedString(String(rest))
        return out
    }
}

let gridColumns = [GridItem(.adaptive(minimum: 150), spacing: 12, alignment: .top)]

struct ErrorText: View {
    let error: String?
    var body: some View {
        if let error { Text(error).foregroundStyle(Theme.bad).font(.footnote) }
    }
}

/// Hides the keyboard whichever field has it, e.g. from a keyboard toolbar "Done" for multi-line fields.
@MainActor func dismissKeyboard() {
    UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
}
