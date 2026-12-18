import SwiftUI

/// How to play: basics, domains with example art, deck rules and a searchable keyword glossary.
struct GuideView: View {
    @State private var guide: Guide?
    @State private var error: String?
    @State private var q = ""
    @State private var open: Card?
    @FocusState private var searching: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                UtilityHeader(kicker: "RULES & KEYWORDS", title: "How to play", subtitle: "Riftbound in a few minutes.")
                ErrorText(error: error)
                if let g = guide { content(g) } else if error == nil { ProgressView().frame(maxWidth: .infinity) }
            }.padding()
        }
        .scrollDismissesKeyboard(.interactively)
        .page()
        .navigationTitle("Guide").navigationBarTitleDisplayMode(.inline)
        .customBackButton()
        .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { searching = false } } }
        .task { await load() }
        .sheet(item: $open) { c in
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        CardImage(card: c).frame(maxHeight: 360).frame(maxWidth: .infinity)
                        CardFacts(card: c)
                    }.padding()
                }
                .page()
                .toolbar { Button("Close") { open = nil } }
            }
        }
    }

    @ViewBuilder private func content(_ g: Guide) -> some View {
        if let url = URL(string: g.rulesUrl) {
            Link(destination: url) { Label("Official rules have every detail", systemImage: "arrow.up.right.square") }
                .font(.subheadline).foregroundStyle(Theme.accent)
        }
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "The basics")
            ForEach(g.basics, id: \.self) { point($0) }
        }
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "Domains and play styles")
            Text("Your Legend picks two. This is the general flavor; cards vary.").font(.caption).foregroundStyle(Theme.muted)
            ForEach(g.domains, id: \.name) { d in
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 8) {
                        Circle().fill(Theme.domains[d.name] ?? Theme.muted).frame(width: 10, height: 10)
                        Text(d.name).font(.headline)
                    }
                    Text(d.style).font(.subheadline).foregroundStyle(Theme.muted)
                    if !d.examples.isEmpty {
                        HStack(spacing: 8) {
                            ForEach(d.examples, id: \.id) { c in
                                CardImage(card: c).frame(maxWidth: 70).onTapGesture { open = c }
                                    .accessibilityLabel(c.name).accessibilityAddTraits(.isButton)
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .panel()
                .overlay(alignment: .leading) {
                    UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: 16)
                        .fill(Theme.domains[d.name] ?? Theme.muted).frame(width: 3)
                }
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "Building a deck")
            ForEach(Self.rules(g.deckRules), id: \.self) { point($0) }
            Text("Not sure where to start? On Decks, tap Build for me, pick a Legend and a style, and tune the result with Suggestions and the coach.")
                .font(.footnote).foregroundStyle(Theme.muted)
        }
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "Keywords")
            Text("Tap a [Keyword] in any card's text to see this too.").font(.caption).foregroundStyle(Theme.muted)
            SearchPill(prompt: "Search keywords", text: $q, focus: $searching)
            let kws = g.keywords.sorted { $0.key < $1.key }
                .filter { q.isEmpty || "\($0.key) \($0.value)".localizedCaseInsensitiveContains(q) }
            if kws.isEmpty { Text("No keyword matches.").font(.footnote).foregroundStyle(Theme.muted) }
            ForEach(kws, id: \.key) { k, v in
                VStack(alignment: .leading, spacing: 3) {
                    Text(k).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.accent2)
                    Text(v).font(.subheadline).foregroundStyle(Theme.text.opacity(0.85))
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .panel(radius: 12, padding: 12)
            }
        }
    }

    /// "Setup: draw 4…" shows its lead-in in bold.
    private func point(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Circle().fill(Theme.accent).frame(width: 5, height: 5)
            if let m = text.wholeMatch(of: /([^:.]{2,24}):\s(.*)/.dotMatchesNewlines()) {
                (Text("\(String(m.output.1)): ").bold() + Text(String(m.output.2))).font(.subheadline)
            } else {
                Text(text).font(.subheadline)
            }
        }
    }

    /// Deck rules arrive as one sentence; show each comma-separated rule (outside parentheses) on its own line.
    static func rules(_ rules: [String]) -> [String] {
        rules.flatMap { r -> [String] in
            var parts: [String] = [], cur = "", depth = 0
            let chars = Array(r)
            for (i, ch) in chars.enumerated() {
                if ch == "(" { depth += 1 } else if ch == ")" { depth = max(0, depth - 1) }
                if ch == ",", depth == 0, i + 1 < chars.count, chars[i + 1] == " " {
                    parts.append(cur); cur = ""
                } else { cur.append(ch) }
            }
            parts.append(cur)
            return parts.map { $0.trimmingCharacters(in: .whitespaces) }
                .map { $0.hasSuffix(".") ? String($0.dropLast()) : $0 }
                .filter { !$0.isEmpty }
        }
    }

    private func load() async {
        do { guide = try await API.shared.get("guide"); error = nil }
        catch is CancellationError {}
        catch { self.error = error.localizedDescription }
    }
}
