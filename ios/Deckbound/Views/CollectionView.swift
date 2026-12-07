import SwiftUI

struct CollectionView: View {
    @Environment(Household.self) private var household
    @State private var copies: [Copy] = []
    @State private var summary: [Summary] = []
    @State private var owner = ""
    @State private var deck = ""
    @State private var search = ""
    @State private var open: Copy?
    @State private var scanning = false
    @State private var error: String?

    @FocusState private var searching: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                PageHead(title: "Collection", sub: "Everything in the binder and in decks, for both of you.")
                if !summary.isEmpty { summaryCard }
                VStack(alignment: .leading, spacing: 10) {
                    SearchPill(prompt: "Search the collection", text: $search, focus: $searching)
                    HStack(spacing: 8) {
                        PillMenu(label: "Owner", selection: $owner,
                                 options: [("", "Everyone")] + household.people.map { ($0.id, $0.displayName) } + [("none", "Unassigned")])
                        PillMenu(label: "Location", selection: $deck,
                                 options: [("", "Anywhere"), ("binder", "Binder only")] + household.decks.map { ($0.id, $0.name) })
                        Spacer(minLength: 0)
                        Text("\(copies.reduce(0) { $0 + $1.qty }) cards").font(.subheadline).foregroundStyle(Theme.muted).monospacedDigit()
                    }
                }
                ErrorText(error: error)
                if copies.isEmpty { EmptyNote(text: "No cards here yet. Add some from the Cards tab, or scan them.") }
                LazyVGrid(columns: gridColumns, spacing: 20) {
                    ForEach(copies) { c in
                        CardTile(card: c.card, corner: c.qty > 1 ? [("×\(c.qty)", .onArt)] : []) {
                            DomainDots(domains: c.card.domains)
                            OwnerChip(id: c.ownerId, name: c.ownerName)
                            if let d = c.deckName { Chip(text: d) }
                        }
                        .onTapGesture { searching = false; open = c }
                    }
                }
            }.padding()
        }
        .scrollDismissesKeyboard(.interactively)
        .page()
        .navigationTitle("").navigationBarTitleDisplayMode(.inline)
        .task(id: "\(owner)|\(deck)|\(search)") { await load() }
        .refreshable { await household.refresh(); await load() }
        .sheet(item: $open) { c in MoveSheet(copy: c) { Task { await load() } } }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { scanning = true } label: { Label("Scan", systemImage: "camera.viewfinder") }
            }
            ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { searching = false } }
        }
        .fullScreenCover(isPresented: $scanning, onDismiss: { Task { await load() } }) { ScanView() }
    }

    private var summaryCard: some View {
        let total = summary.reduce((cards: 0, value: 0.0)) { ($0.cards + $1.cards, $0.value + $1.value) }
        return VStack(spacing: 0) {
            ForEach(Array(summary.enumerated()), id: \.element.id) { i, s in
                if i > 0 { Divider().overlay(Theme.line2).padding(.horizontal, 18) }
                HStack(spacing: 14) {
                    Avatar(id: s.ownerId, name: s.ownerName, size: 42)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(s.ownerName).font(.footnote.weight(.medium)).foregroundStyle(Theme.muted)
                        (Text("\(s.cards) ").font(.title2.bold()) + Text("cards").font(.subheadline).foregroundStyle(Theme.muted)).monospacedDigit()
                        Text("\(s.unique) different · \(money(s.value))").font(.caption).foregroundStyle(Theme.muted)
                    }
                    Spacer()
                }.padding(.horizontal, 18).padding(.vertical, 12)
            }
            if summary.count > 1 {
                Divider().overlay(Theme.line2).padding(.horizontal, 18)
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text("Together").font(.footnote.weight(.medium)).foregroundStyle(Theme.muted)
                        Text(money(total.value)).font(.title2.bold()).foregroundStyle(Theme.accent2).monospacedDigit()
                        Text("\(total.cards) cards").font(.caption).foregroundStyle(Theme.muted)
                    }
                    Spacer()
                }.padding(.horizontal, 18).padding(.vertical, 12)
            }
        }
        .background(LinearGradient(colors: [Theme.accent.opacity(0.09), Color(red: 120 / 255, green: 110 / 255, blue: 1).opacity(0.07), Color.white.opacity(0.02)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing), in: RoundedRectangle(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(Theme.line))
    }

    private func load() async {
        var q = ["q": search]
        if !owner.isEmpty { q["owner_id"] = owner }
        if deck == "binder" { q["unassigned"] = "true" } else if !deck.isEmpty { q["deck_id"] = deck }
        do {
            copies = try await API.shared.get("copies", query: q)
            summary = try await API.shared.get("collection/summary")
            error = nil
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }
}

struct MoveSheet: View {
    let copy: Copy
    let onDone: () -> Void
    @Environment(Household.self) private var household
    @Environment(\.dismiss) private var dismiss
    @State private var qty = 1
    @State private var owner = ""
    @State private var deck = ""
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack(alignment: .top) {
                        CardImage(card: copy.card).frame(width: 110)
                        CardFacts(card: copy.card)
                    }
                    HStack(spacing: 6) {
                        Text("\(copy.qty)×").bold().monospacedDigit()
                        OwnerChip(id: copy.ownerId, name: copy.ownerName)
                        Chip(text: copy.deckName.map { "in \($0)" } ?? "in the binder")
                        if copy.finish != "normal" { Chip(text: copy.finish, style: .gold) }
                    }
                }
                Section("Move") {
                    Stepper("\(qty) of \(copy.qty)", value: $qty, in: 1...max(1, copy.qty))
                    Picker("Owner", selection: $owner) {
                        ForEach(household.people) { Text($0.displayName).tag($0.id) }
                        Text("Unassigned").tag("")
                    }
                    Picker("Deck", selection: $deck) {
                        Text("Binder (no deck)").tag("")
                        ForEach(household.decks) { Text($0.name).tag($0.id) }
                    }
                    Button("Move") { Task { await move() } }.buttonStyle(PrimaryButtonStyle())
                }
                Section {
                    Button("Remove \(qty) from collection", role: .destructive) { Task { await remove() } }
                }
                ErrorText(error: error)
            }
            .page()
            .navigationTitle(copy.card.name).navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
            .onAppear { owner = copy.ownerId ?? ""; deck = copy.deckId ?? "" }
        }
    }

    private func move() async {
        do {
            let _: Copy = try await API.shared.post("copies/\(copy.id)/move",
                                                    MoveIn(qty: qty, ownerId: owner.isEmpty ? nil : owner, deckId: deck.isEmpty ? nil : deck,
                                                           toBinder: deck.isEmpty, unowned: owner.isEmpty))
            onDone(); dismiss()
        } catch { self.error = error.localizedDescription }
    }

    private func remove() async {
        do {
            try await API.shared.delete("copies/\(copy.id)", query: ["qty": "\(qty)"])
            onDone(); dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
