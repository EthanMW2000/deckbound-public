import SwiftUI

let cardTypes = ["Unit", "Spell", "Gear", "Legend", "Rune", "Battlefield"]
let cardDomains = ["Fury", "Calm", "Mind", "Body", "Chaos", "Order"]

/// Catalog search shared by the Cards tab and the deck editor's "Add cards".
struct CardSearch: View {
    /// Bump to reload the current results (e.g. after adding copies, so owned counts update).
    var refresh = 0
    var onPick: (Card) -> Void
    @State private var search = ""
    @State private var type = ""
    @State private var domain = ""
    @State private var ownedOnly = false
    @State private var cards: [Card] = []
    @State private var more = false
    @State private var loadedKey = ""
    @FocusState private var searching: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            SearchPill(prompt: "Search name, text or tag", text: $search, focus: $searching)
            HStack(spacing: 8) {
                PillMenu(label: "Type", selection: $type, options: [("", "All types")] + cardTypes.map { ($0, $0) })
                PillMenu(label: "Domain", selection: $domain, options: [("", "All domains")] + cardDomains.map { ($0, $0) })
                Spacer(minLength: 0)
                Toggle("Owned", isOn: $ownedOnly).toggleStyle(.button).buttonStyle(.plain)
                    .font(.subheadline.weight(.medium))
                    .padding(.horizontal, 13).padding(.vertical, 8)
                    .foregroundStyle(ownedOnly ? Theme.accentInk : Theme.text)
                    .background(ownedOnly ? AnyShapeStyle(Theme.gold) : AnyShapeStyle(Theme.surface2), in: Capsule())
                    .overlay(Capsule().strokeBorder(Theme.line))
            }
            LazyVGrid(columns: gridColumns, spacing: 20) {
                ForEach(cards) { c in
                    CardTile(card: c, corner: c.owned > 0 ? [("own \(c.owned)", .gold)] : []) {
                        DomainDots(domains: c.domains)
                        Text(c.type)
                        Spacer(minLength: 0)
                        Text(money(c.price)).foregroundStyle(Theme.text).monospacedDigit()
                    }
                    .onTapGesture { searching = false; onPick(c) }
                }
            }
            .padding(.top, 6)
            if more {
                Button("Show more") { Task { await load(offset: cards.count) } }.buttonStyle(PillButtonStyle()).frame(maxWidth: .infinity)
            }
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { searching = false } }
        }
        .task(id: "\(search)|\(type)|\(domain)|\(ownedOnly)|\(refresh)") {
            let key = "\(search)|\(type)|\(domain)|\(ownedOnly)"
            if key == loadedKey { await reload(); return }
            try? await Task.sleep(for: .milliseconds(250))
            await load(offset: 0)
            loadedKey = key
        }
    }

    /// Re-fetch every page already shown, keeping the scroll position's results.
    private func reload() async {
        let shown = max(cards.count, 60)
        var all: [Card] = []
        var full = true
        while all.count < shown {
            let n = min(200, shown - all.count)
            var q = ["q": search, "type": type, "domain": domain, "limit": "\(n)", "offset": "\(all.count)"]
            if ownedOnly { q["owned"] = "true" }
            guard let r: [Card] = try? await API.shared.get("cards", query: q.filter { !$0.value.isEmpty }) else { return }
            all += r
            if r.count < n { full = false; break }
        }
        cards = all
        more = full
    }

    private func load(offset: Int) async {
        var q = ["q": search, "type": type, "domain": domain, "limit": "60", "offset": "\(offset)"]
        if ownedOnly { q["owned"] = "true" }
        guard let r: [Card] = try? await API.shared.get("cards", query: q.filter { !$0.value.isEmpty }) else { return }
        cards = offset == 0 ? r : cards + r
        more = r.count == 60
    }
}

struct CardsView: View {
    @State private var open: Card?
    @State private var refresh = 0
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                PageHead(title: "All cards", sub: "Every Riftbound printing. Tap a card to add it to the collection.")
                CardSearch(refresh: refresh) { open = $0 }
            }.padding()
        }
            .scrollDismissesKeyboard(.interactively)
            .page()
            .navigationTitle("").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    NavigationLink { GuideView() } label: { Label("How to play", systemImage: "book") }
                }
            }
            .sheet(item: $open, onDismiss: { refresh += 1 }) { AddCardSheet(card: $0) }
    }
}

struct AddCardSheet: View {
    let card: Card
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @Environment(\.dismiss) private var dismiss
    @State private var qty = 1
    @State private var owner = ""
    @State private var deck = ""
    @State private var finish = "normal"
    @State private var added: String?
    @State private var owned = 0
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    CardImage(card: card).frame(maxHeight: 260).frame(maxWidth: .infinity)
                    CardFacts(card: card)
                    HStack { Text("In the collection").foregroundStyle(Theme.muted); Text("\(owned)").bold().monospacedDigit() }
                }
                Section("Add") {
                    Stepper("\(qty)", value: $qty, in: 1...99)
                    Picker("Owner", selection: $owner) {
                        ForEach(household.people) { Text($0.displayName).tag($0.id) }
                        Text("Unassigned").tag("")
                    }
                    if card.finishes.count > 1 {
                        Picker("Finish", selection: $finish) { ForEach(card.finishes, id: \.self) { Text($0).tag($0) } }
                    }
                    Picker("Deck", selection: $deck) {
                        Text("Binder (no deck)").tag("")
                        ForEach(household.decks) { Text($0.name).tag($0.id) }
                    }
                    Button { Task { await add() } } label: { Label("Add to collection", systemImage: "plus") }
                        .buttonStyle(PrimaryButtonStyle())
                    if let added { Text(added).foregroundStyle(Theme.good) }
                }
                ErrorText(error: error)
            }
            .page()
            .navigationTitle(card.name).navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
            .onAppear { owned = card.owned; owner = state.user?.userId ?? ""; finish = card.finishes.first ?? "normal" }
        }
    }

    private func add() async {
        do {
            let _: Copy = try await API.shared.post("copies", CopyIn(cardId: card.id, finish: finish, ownerId: owner.isEmpty ? nil : owner,
                                                                    deckId: deck.isEmpty ? nil : deck, qty: qty,
                                                                    unassigned: owner.isEmpty))
            owned += qty
            added = owner.isEmpty ? "Added \(qty), unassigned." : "Added \(qty) for \(household.name(owner))."
        } catch { self.error = error.localizedDescription }
    }
}
