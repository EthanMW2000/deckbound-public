import SwiftUI

struct DecksView: View {
    @Environment(Household.self) private var household
    @State private var newName = ""
    @State private var error: String?
    @State private var creating = false
    @State private var autobuilding = false
    @State private var built: String?
    @FocusState private var naming: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                PageHead(title: "Decks", sub: "\(household.decks.count) \(household.decks.count == 1 ? "deck" : "decks") built from the shared collection.")
                HStack(spacing: 8) {
                    TextField("New deck name", text: $newName)
                        .focused($naming).submitLabel(.done).onSubmit { Task { await create() } }
                        .padding(.horizontal, 14).padding(.vertical, 10)
                        .background(Theme.surface2, in: Capsule())
                        .overlay(Capsule().strokeBorder(naming ? Theme.accent.opacity(0.55) : Theme.line))
                    Button { Task { await create() } } label: { Label("Create", systemImage: "plus") }
                        .buttonStyle(PrimaryButtonStyle())
                        .disabled(creating || newName.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Button { autobuilding = true } label: { Label("Build for me", systemImage: "sparkles") }.buttonStyle(PillButtonStyle())
                ErrorText(error: error)
                if household.decks.isEmpty { EmptyNote(text: "No decks yet. Name one above to start building.") }
                LazyVGrid(columns: gridColumns, spacing: 18) {
                    ForEach(household.decks) { d in
                        NavigationLink(value: d.id) { DeckTile(deck: d) }.buttonStyle(.plain)
                    }
                }
            }.padding()
        }
        .scrollDismissesKeyboard(.interactively)
        .page()
        .navigationTitle("").navigationBarTitleDisplayMode(.inline)
        .navigationDestination(for: String.self) { DeckDetailView(deckId: $0) }
        .navigationDestination(item: $built) { DeckDetailView(deckId: $0) }
        .sheet(isPresented: $autobuilding) {
            BuildForMe { id in
                autobuilding = false
                Task { await household.refresh() }
                built = id
            }
        }
        .refreshable { await household.refresh() }
        .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { naming = false } } }
    }

    private func create() async {
        let name = newName.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty, !creating else { return }
        creating = true
        defer { creating = false }
        do {
            let _: Deck = try await API.shared.post("decks", NewDeck(name: name))
            newName = ""; naming = false; error = nil
            await household.refresh()
        } catch { self.error = error.localizedDescription }
    }
}

/// Pick a Legend and a play style; the server fills a 40-card Idea deck from usable copies first.
struct BuildForMe: View {
    let onBuilt: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var legends: [Card] = []
    @State private var legend = ""
    @State private var style = AutoStyle.balanced
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("Fills a 40-card Idea deck from cards you have, then the best cards you'd need. Cards in your built decks stay put.")
                        .font(.subheadline).foregroundStyle(Theme.muted)
                    VStack(alignment: .leading, spacing: 8) {
                        SectionLabel(text: "Legend")
                        HStack(spacing: 12) {
                            if let c = legends.first(where: { $0.id == legend }) { CardImage(card: c).frame(width: 72) }
                            Menu {
                                let owned = legends.filter { $0.owned > 0 }
                                if !owned.isEmpty {
                                    Section("You own") { ForEach(owned) { c in Button(c.cleanName) { legend = c.id } } }
                                }
                                Section("All Legends") { ForEach(legends.filter { $0.owned == 0 }) { c in Button(c.cleanName) { legend = c.id } } }
                            } label: {
                                HStack(spacing: 6) {
                                    Text(legends.first { $0.id == legend }?.cleanName ?? "Loading…").lineLimit(1)
                                    Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
                                }
                                .font(.subheadline.weight(.medium)).foregroundStyle(Theme.text)
                                .padding(.horizontal, 13).padding(.vertical, 8)
                                .background(Theme.surface2, in: Capsule()).overlay(Capsule().strokeBorder(Theme.line))
                            }
                            .disabled(legends.isEmpty)
                        }
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        SectionLabel(text: "Play style")
                        LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)], spacing: 8) {
                            ForEach(AutoStyle.allCases) { s in
                                Button { style = s } label: {
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(s.label).font(.subheadline.weight(.semibold))
                                        Text(s.hint).font(.caption).foregroundStyle(Theme.muted)
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading).padding(12)
                                    .background(style == s ? Theme.accent.opacity(0.14) : Theme.surface, in: RoundedRectangle(cornerRadius: 12))
                                    .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(style == s ? Theme.accent.opacity(0.6) : Theme.line))
                                }
                                .buttonStyle(.plain)
                                .accessibilityAddTraits(style == s ? .isSelected : [])
                            }
                        }
                    }
                    ErrorText(error: error)
                    Button { Task { await build() } } label: {
                        Label(busy ? "Building…" : "Build deck", systemImage: "sparkles").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(legend.isEmpty || busy)
                }.padding()
            }
            .page()
            .navigationTitle("Build for me").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(busy) } }
            .interactiveDismissDisabled(busy)
            .task { await loadLegends() }
        }
    }

    private func loadLegends() async {
        do {
            var cs: [Card] = []
            while true {
                let page: [Card] = try await API.shared.get("cards", query: ["type": "Legend", "limit": "200", "offset": "\(cs.count)"])
                cs += page
                if page.count < 200 { break }
            }
            var byName: [String: Card] = [:]
            for c in cs where byName[c.cleanName].map({ c.owned > $0.owned }) ?? true { byName[c.cleanName] = c }
            legends = byName.values.sorted { ($0.owned > 0) != ($1.owned > 0) ? $0.owned > 0 : $0.cleanName < $1.cleanName }
            if legend.isEmpty { legend = legends.first?.id ?? "" }
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func build() async {
        busy = true
        error = nil
        do {
            let d: Deck = try await API.shared.post("decks/autobuild", AutoBuildIn(legendId: legend, style: style), timeout: 60)
            onBuilt(d.id)
        } catch {
            self.error = error.localizedDescription
            busy = false
        }
    }
}

/// Legend art (or a card back) with a dark fade, status chips on top and the name over the art.
struct DeckTile: View {
    let deck: DeckSummary
    var body: some View {
        ZStack(alignment: .bottomLeading) {
            Group { if let l = deck.legend { CardImage(card: l) } else { CardBack() } }
            LinearGradient(stops: [.init(color: .clear, location: 0.45), .init(color: Color(hex: 0x06070c).opacity(0.55), location: 0.68),
                                   .init(color: Color(hex: 0x06070c).opacity(0.95), location: 1)], startPoint: .top, endPoint: .bottom)
                .clipShape(RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 3) {
                Text(deck.name).font(.system(size: 16, weight: .bold)).foregroundStyle(.white).lineLimit(2)
                    .shadow(color: .black.opacity(0.6), radius: 6, y: 1)
                Text("\(deck.ownerName ?? "Unassigned") · \(deck.count) cards" + (deck.missing > 0 ? " · missing \(deck.missing)" : ""))
                    .font(.system(size: 12)).foregroundStyle(Color(hex: 0xc3c7d4)).lineLimit(2)
            }.padding(11)
        }
        .overlay(alignment: .topLeading) {
            HStack(spacing: 4) {
                if deck.status == .idea { Chip(text: "Idea", style: .onArt) }
                Chip(text: deck.legal ? "Legal" : "Not legal yet", style: .onArt, color: deck.legal ? Theme.good : Theme.bad)
            }.padding(7)
        }
        .cardShadow()
    }
}
