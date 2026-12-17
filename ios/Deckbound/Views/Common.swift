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

/// Downloads card art with an in-memory cache, persistent disk URLCache, and in-flight deduplication.
/// A load that fails (List rows often cancel theirs while scrolling) is retried, and runs again whenever
/// the view reappears, so art never sticks on the placeholder the way `AsyncImage` can.
final class CardImageLoader: @unchecked Sendable {
    static let shared = CardImageLoader()
    private let cache: NSCache<NSURL, UIImage> = {
        let c = NSCache<NSURL, UIImage>()
        c.countLimit = 300
        c.totalCostLimit = 80 * 1024 * 1024
        return c
    }()
    private let session: URLSession = {
        let config = URLSessionConfiguration.default
        let dir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("DeckboundCardImages", isDirectory: true)
        config.urlCache = URLCache(memoryCapacity: 50 * 1024 * 1024, diskCapacity: 250 * 1024 * 1024, directory: dir)
        config.requestCachePolicy = .returnCacheDataElseLoad
        config.httpMaximumConnectionsPerHost = 8
        config.timeoutIntervalForRequest = 20
        return URLSession(configuration: config)
    }()
    private let lock = NSLock()
    private var inFlight: [URL: Task<UIImage?, Never>] = [:]

    func cached(_ url: URL) -> UIImage? { cache.object(forKey: url as NSURL) }

    func load(_ url: URL) async -> UIImage? {
        if let hit = cached(url) { return hit }
        let task = taskFor(url)
        return await task.value
    }

    private func taskFor(_ url: URL) -> Task<UIImage?, Never> {
        lock.lock()
        defer { lock.unlock() }
        if let existing = inFlight[url] { return existing }
        let task = Task<UIImage?, Never> { [weak self] in
            guard let self else { return nil }
            defer { self.removeInFlight(url) }
            return await self.fetch(url)
        }
        inFlight[url] = task
        return task
    }

    private func removeInFlight(_ url: URL) {
        lock.lock()
        inFlight[url] = nil
        lock.unlock()
    }

    private func fetch(_ url: URL) async -> UIImage? {
        for attempt in 0..<3 {
            if attempt > 0 { try? await Task.sleep(for: .seconds(attempt)) }
            if let (data, response) = try? await session.data(from: url),
               (response as? HTTPURLResponse)?.statusCode == 200,
               let image = UIImage(data: data) {
                let cost = Int(image.size.width * image.scale * image.size.height * image.scale * 4)
                cache.setObject(image, forKey: url as NSURL, cost: cost)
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
    var cornerRadius: CGFloat = 6
    @State private var loaded: UIImage?

    var body: some View {
        Group {
            if let image = loaded ?? card.imageURL.flatMap(CardImageLoader.shared.cached) {
                Image(uiImage: image).resizable().aspectRatio(contentMode: fill ? .fill : .fit)
            } else {
                RoundedRectangle(cornerRadius: cornerRadius)
                    .fill(LinearGradient(colors: [Color(hex: 0x252b25), Color(hex: 0x151916)], startPoint: .topLeading, endPoint: .bottomTrailing))
                    .aspectRatio(card.orientation == "landscape" ? 1039 / 744 : 744 / 1039, contentMode: .fit)
                    .overlay(
                        Text(card.name)
                            .font(.caption2.weight(.medium))
                            .foregroundStyle(Theme.muted)
                            .padding(6)
                            .multilineTextAlignment(.center)
                    )
                    .overlay(RoundedRectangle(cornerRadius: cornerRadius).strokeBorder(Theme.line))
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: fill ? 0 : cornerRadius))
        .task(id: card.imageURL) {
            guard let url = card.imageURL else {
                loaded = nil
                return
            }
            if let hit = CardImageLoader.shared.cached(url) {
                loaded = hit
                return
            }
            loaded = nil
            loaded = await CardImageLoader.shared.load(url)
        }
    }
}

/// Colored card-art glow stage used exclusively on Card detail (`ios-utility.png`).
struct CardArtGlowStage: View {
    let card: Card
    var maxWidth: CGFloat = 210

    private var glow: Color { Theme.glowColor(for: card.domains) }

    var body: some View {
        ZStack {
            RadialGradient(
                colors: [glow.opacity(0.38), glow.opacity(0.12), .clear],
                center: .center,
                startRadius: 12,
                endRadius: maxWidth * 0.92
            )
            CardImage(card: card, cornerRadius: 8)
                .frame(maxWidth: maxWidth)
                .shadow(color: glow.opacity(0.36), radius: 22, y: 0)
                .shadow(color: .black.opacity(0.65), radius: 8, y: 4)
                .padding(.vertical, 16)
        }
        .frame(maxWidth: .infinity)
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
                sub.font(.system(size: 12.5)).foregroundStyle(Theme.muted).lineLimit(1)
            }.padding(.horizontal, 2)
        }
        .contentShape(Rectangle())
    }
}

struct CardFacts: View {
    let card: Card
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 6) {
                let activeDomains = card.domains.filter { $0 != "Colorless" }
                if !activeDomains.isEmpty {
                    FlowLayout(spacing: 6) {
                        ForEach(activeDomains, id: \.self) { DomainTag(name: $0) }
                    }
                }
                Spacer(minLength: 4)
                Text(([card.supertype, card.type].compactMap { $0 }.filter { !$0.isEmpty }).joined(separator: " "))
                    .font(.caption.weight(.medium))
                    .foregroundStyle(Theme.muted)
            }
            let stats = ([card.rarity] + [card.energy.map { "\($0) energy" }, card.might.map { "\($0) might" }].compactMap { $0 })
                .filter { !$0.isEmpty }
            if !stats.isEmpty {
                Text(stats.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
            }
            if !card.readableText.isEmpty {
                CardText(text: card.readableText)
                    .font(.subheadline)
                    .foregroundStyle(Theme.text)
            }
            Text("\(card.setName) #\(card.collectorNumber) · \(money(card.price))"
                 + (card.priceFoil.map { " · foil \(money($0))" } ?? "")
                 + (card.priceEtched.map { " · etched \(money($0))" } ?? ""))
                .font(.footnote)
                .foregroundStyle(Theme.muted)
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

/// Equal-width 3-column flexible grid filling the full horizontal width with tight uniform spacing.
let collectionGridColumns = [
    GridItem(.flexible(), spacing: 8, alignment: .top),
    GridItem(.flexible(), spacing: 8, alignment: .top),
    GridItem(.flexible(), spacing: 8, alignment: .top),
]

let gridColumns = [
    GridItem(.flexible(), spacing: 12, alignment: .top),
    GridItem(.flexible(), spacing: 12, alignment: .top),
]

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

private final class KeyboardDismissTapRecognizer: UITapGestureRecognizer, UIGestureRecognizerDelegate {
    private var isKeyboardVisible = false
    private var showObserver: NSObjectProtocol?
    private var hideObserver: NSObjectProtocol?

    init() {
        super.init(target: nil, action: nil)
        addTarget(self, action: #selector(handleTap))
        cancelsTouchesInView = false
        delegate = self

        let center = NotificationCenter.default
        showObserver = center.addObserver(
            forName: UIResponder.keyboardWillShowNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.isKeyboardVisible = true }
        }
        hideObserver = center.addObserver(
            forName: UIResponder.keyboardDidHideNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.isKeyboardVisible = false }
        }
    }

    deinit {
        if let showObserver { NotificationCenter.default.removeObserver(showObserver) }
        if let hideObserver { NotificationCenter.default.removeObserver(hideObserver) }
    }

    private weak var touchStartFirstResponder: UIView?

    @objc private func handleTap() {
        guard isKeyboardVisible else { return }
        let initialResponder = touchStartFirstResponder
        touchStartFirstResponder = nil
        DispatchQueue.main.async { [weak self, weak initialResponder] in
            guard let self, self.isKeyboardVisible else { return }
            let currentResponder = self.view.flatMap(Self.findFirstResponder(in:))
            if let currentResponder, currentResponder !== initialResponder {
                return
            }
            dismissKeyboard()
        }
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        guard isKeyboardVisible, touch.window === self.view else { return false }
        var view = touch.view
        while let current = view {
            if current is UITextField || current is UITextView || current is UISearchBar || current is UIControl {
                return false
            }
            if (current is UICollectionViewCell || current is UITableViewCell), Self.containsTextInput(in: current) {
                return false
            }
            let className = NSStringFromClass(type(of: current))
            if className.contains("EditMenu") || className.contains("CalloutBar") || className.contains("ContextMenu") {
                return false
            }
            view = current.superview
        }
        touchStartFirstResponder = self.view.flatMap(Self.findFirstResponder(in:))
        return true
    }

    private static func containsTextInput(in view: UIView) -> Bool {
        if view is UITextField || view is UITextView || view is UISearchBar {
            return true
        }
        return view.subviews.contains { containsTextInput(in: $0) }
    }

    private static func findFirstResponder(in view: UIView) -> UIView? {
        if view.isFirstResponder { return view }
        for subview in view.subviews {
            if let responder = findFirstResponder(in: subview) {
                return responder
            }
        }
        return nil
    }

    func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
    ) -> Bool {
        true
    }
}

private final class KeyboardDismissInstallerView: UIView {
    override func didMoveToWindow() {
        super.didMoveToWindow()
        guard let window else { return }
        let alreadyInstalled = window.gestureRecognizers?.contains { $0 is KeyboardDismissTapRecognizer } ?? false
        if !alreadyInstalled {
            window.addGestureRecognizer(KeyboardDismissTapRecognizer())
        }
    }
}

private struct KeyboardDismissWindowInstaller: UIViewRepresentable {
    func makeUIView(context: Context) -> KeyboardDismissInstallerView {
        let view = KeyboardDismissInstallerView()
        view.isUserInteractionEnabled = false
        view.backgroundColor = .clear
        return view
    }

    func updateUIView(_ uiView: KeyboardDismissInstallerView, context: Context) {}
}

extension View {
    func dismissKeyboardOnInteract() -> some View {
        self
            .scrollDismissesKeyboard(.interactively)
            .background(KeyboardDismissWindowInstaller())
    }
}
