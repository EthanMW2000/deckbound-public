import SwiftUI

struct DecksView: View {
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @State private var newName = ""
    @State private var error: String?
    @State private var creating = false
    @State private var autobuilding = false
    @State private var built: String?
    @FocusState private var naming: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                UtilityHeader(
                    kicker: "DECKS",
                    title: state.isHousehold ? "Decks" : "My decks",
                    subtitle: "\(household.decks.count) \(household.decks.count == 1 ? "deck" : "decks") in \(state.isHousehold ? "the shared workspace" : "your workspace")."
                )
                HStack(spacing: 8) {
                    TextField("New deck name", text: $newName)
                        .font(.subheadline)
                        .focused($naming).submitLabel(.done).onSubmit { Task { await create() } }
                        .padding(.horizontal, 12)
                        .frame(minHeight: 40)
                        .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 8))
                        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(naming ? Theme.accent : Theme.inputBorder))
                    Button { Task { await create() } } label: {
                        DeckLabel(title: "Create", icon: .add, iconSize: 15, spacing: 5)
                    }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(creating || newName.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Button { autobuilding = true } label: {
                    DeckLabel(title: "Build for me", icon: .coach, iconSize: 15, spacing: 6)
                }
                .buttonStyle(PillButtonStyle())
                ErrorText(error: error)
                if household.decks.isEmpty { EmptyNote(text: "No decks yet. Name one above to start building.") }
                LazyVGrid(columns: gridColumns, spacing: 14) {
                    ForEach(household.decks) { d in
                        NavigationLink(value: d.id) { DeckTile(deck: d) }.buttonStyle(.plain)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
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

/// Pick a Legend and a play style; the server fills a 40-card Theory deck from usable copies first.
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
                VStack(alignment: .leading, spacing: 18) {
                    Text("Fills a 40-card Theory deck from cards you have, then the best cards you'd need. Cards sleeved in Owned decks stay put.")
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
                                .padding(.horizontal, 12).padding(.vertical, 8)
                                .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 7))
                                .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.line2))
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
                                        Text(s.label).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.text)
                                        Text(s.hint).font(.caption).foregroundStyle(Theme.muted)
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading).padding(12)
                                    .background(style == s ? Theme.accent.opacity(0.14) : Theme.bgDark.opacity(0.65), in: RoundedRectangle(cornerRadius: 10))
                                    .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(style == s ? Theme.accent : Theme.line))
                                }
                                .buttonStyle(.plain)
                                .accessibilityAddTraits(style == s ? .isSelected : [])
                            }
                        }
                    }
                    ErrorText(error: error)
                    Button { Task { await build() } } label: {
                        DeckLabel(title: busy ? "Building…" : "Build deck", icon: .decks, iconSize: 15, spacing: 6)
                            .frame(maxWidth: .infinity)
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

/// Legend art (or copper card back) with dark scrim, status chips on top, and serif deck title over the art.
struct DeckTile: View {
    @Environment(AppState.self) private var state
    let deck: DeckSummary
    var body: some View {
        ZStack(alignment: .bottomLeading) {
            Group { if let l = deck.legend { CardImage(card: l, cornerRadius: 8) } else { CardBack() } }
            LinearGradient(
                stops: [
                    .init(color: .clear, location: 0.42),
                    .init(color: Color(hex: 0x151916).opacity(0.68), location: 0.68),
                    .init(color: Color(hex: 0x151916).opacity(0.96), location: 1)
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .clipShape(RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 3) {
                Text(deck.name)
                    .font(Theme.serif(17, relativeTo: .headline))
                    .foregroundStyle(Theme.text)
                    .lineLimit(2)
                    .shadow(color: .black.opacity(0.6), radius: 4, y: 1)
                Text((state.isHousehold ? "\(deck.ownerName ?? "Unassigned") · " : "") + "\(deck.count) cards" + (deck.missing > 0 ? " · missing \(deck.missing)" : ""))
                    .font(.system(size: 11.5))
                    .foregroundStyle(Theme.muted)
                    .lineLimit(2)
            }.padding(10)
        }
        .overlay(alignment: .topLeading) {
            HStack(spacing: 4) {
                if deck.status == .idea {
                    Chip(text: "Theory", style: .onArt)
                } else if deck.status == .built, let verified = deck.collectionVerified {
                    Chip(text: verified ? "Verified" : "Unverified", style: .onArt, color: verified ? Theme.good : Theme.bad)
                }
                if let legal = deck.legal {
                    Chip(text: legal ? "Legal" : "Not legal yet", style: .onArt, color: legal ? Theme.good : Theme.bad)
                }
            }.padding(6)
        }
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line))
        .cardShadow()
    }
}
