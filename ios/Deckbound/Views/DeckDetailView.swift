import SwiftUI

struct DeckDetailView: View {
    let deckId: String
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @Environment(\.dismiss) private var dismiss
    @State private var deck: Deck?
    @State private var view: Card?
    @State private var adding = false
    @State private var coaching = false
    @State private var coachSession = CoachSession()
    @State private var error: String?
    @State private var savedNotes = ""
    @State private var savedName = ""
    @State private var confirmDelete = false
    @State private var deleteError: String?
    @State private var deleting = false
    @State private var suggestions: Suggestions?

    @State private var pendingSaves = 0
    @State private var lastSave: Task<Void, Never>?
    @State private var saveSeq = 0
    private var saving: Bool { pendingSaves > 0 }
    private var canUseCoach: Bool { state.user?.canUseCoach == true }

    var body: some View {
        Group {
            if let deck {
                ScrollView {
                    VStack(alignment: .leading, spacing: 26) {
                        hero(deck)
                        HStack(spacing: 8) {
                            Button { adding = true } label: { DeckLabel(title: "Add cards", icon: .add, iconSize: 15, spacing: 6) }.buttonStyle(PrimaryButtonStyle())
                            if canUseCoach {
                                Button { coaching = true } label: { DeckLabel(title: "Deck coach", icon: .coach, iconSize: 15, spacing: 6) }.buttonStyle(PillButtonStyle())
                                    .disabled(saving)
                            }
                        }
                        ForEach(Zone.allCases, id: \.self) { zone in zoneList(deck, zone) }
                        if let sg = suggestions { suggestionPanel(sg) }
                        VStack(alignment: .leading, spacing: 10) {
                            SectionLabel(text: "Notes")
                            TextField("Game plan, matchups, cards to try…", text: Binding(
                                get: { deck.notes }, set: { if $0.unicodeScalars.count <= 4000 { self.deck?.notes = $0 } }), axis: .vertical)
                                .lineLimit(4...)
                                .onSubmit { Task { await save() } }
                                .panel(radius: 14, padding: 12)
                        }
                        ErrorText(error: error)
                    }.padding()
                }
                .scrollDismissesKeyboard(.interactively)
                .page()
                .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { dismissKeyboard() } } }
                .navigationTitle(deck.name).navigationBarTitleDisplayMode(.inline)
                .customBackButton()
                .toolbar { ToolbarItem(placement: .primaryAction) { Button { adding = true } label: { DeckLabel(title: "Add cards", icon: .add, iconSize: 15, spacing: 4) } } }
                .sheet(isPresented: $adding) {
                    NavigationStack {
                        ScrollView {
                            CardSearch(
                                game: CardGame(rawValue: deck.game) ?? .riftbound,
                                allowCollectionAdjust: false,
                                onQuickAdd: { c in
                                    Task {
                                        if c.type == "Legend" {
                                            self.deck?.legend = c
                                            await save()
                                        } else {
                                            await bump(c, Zone.defaultFor(c), 1)
                                        }
                                    }
                                },
                                onPick: { view = $0 }
                            ).padding()
                        }
                            .scrollDismissesKeyboard(.interactively)
                            .page()
                            .navigationTitle("Add cards").navigationBarTitleDisplayMode(.inline)
                            .toolbar { Button("Done") { adding = false } }
                            .sheet(item: $view) { c in pickSheet(c) }
                    }
                }
                .sheet(item: adding ? .constant(nil) : $view) { c in pickSheet(c) }
                .sheet(isPresented: $coaching) {
                    if canUseCoach {
                        CoachView(deck: deck, session: coachSession) { applied in
                            let draftName = self.deck?.name
                            let draftNotes = self.deck?.notes
                            self.deck = applied
                            if let draftName, draftName != savedName { self.deck?.name = draftName }
                            if let draftNotes, draftNotes != savedNotes { self.deck?.notes = draftNotes }
                            savedName = applied.name
                            savedNotes = applied.notes
                            Task { await loadSuggestions(); await household.refresh() }
                        }
                    }
                }
                .alert("Couldn’t delete deck", isPresented: Binding(get: { deleteError != nil }, set: { if !$0 { deleteError = nil } })) {
                    Button("OK", role: .cancel) {}
                } message: {
                    Text(deleteError ?? "")
                }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity).background(Backdrop())
            }
        }
        .task { await load() }
        .onDisappear {
            Task {
                guard household.isCurrent else { return }
                if let d = deck, d.notes != savedNotes || d.name != savedName { await save() }
                await household.refresh()
            }
        }
    }

    /// Utility-first deck summary: kicker + serif title, 3-col zone counts, sage-teal cost curve,
    /// missing-copies callout, owner/status pickers, Legend/Champion slots, and legality.
    private func hero(_ deck: Deck) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    LogoMark(size: 22)
                    Text("DECK · \(deck.game.uppercased())")
                        .font(Theme.kickerFont(10))
                        .tracking(0.8)
                        .foregroundStyle(Theme.kicker)
                    Spacer()
                    saveState
                }
                TextField("Deck name", text: Binding(get: { deck.name }, set: { if $0.count <= 80 { self.deck?.name = $0 } }))
                    .font(Theme.serif(28, relativeTo: .largeTitle))
                    .foregroundStyle(Theme.text)
                    .submitLabel(.done)
                    .onSubmit { Task { await save() } }
            }
            .padding(.bottom, 8)
            .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }

            // 3-column zone counts (Main / Runes / Battlefields)
            HStack(alignment: .top, spacing: 12) {
                zoneStat(
                    value: deck.game == CardGame.riftbound.rawValue ? "\(mainCount(deck)) / 40" : "\(mainCount(deck))",
                    label: "Main",
                    icon: .main
                )
                zoneStat(
                    value: deck.game == CardGame.riftbound.rawValue ? "\(zoneCount(deck, .rune)) / 12" : "\(zoneCount(deck, .side))",
                    label: deck.game == CardGame.riftbound.rawValue ? "Runes" : "Sideboard",
                    icon: .runes
                )
                zoneStat(
                    value: deck.game == CardGame.riftbound.rawValue ? "\(zoneCount(deck, .battlefield))" : money(deckValue(deck)),
                    label: deck.game == CardGame.riftbound.rawValue ? "Battlefields" : "Value",
                    icon: .battlefields
                )
            }
            .padding(.bottom, 10)
            .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }

            EnergyCurve(counts: curve(deck))

            // Missing copies callout (announced in text, not color alone)
            if deck.missing > 0 {
                let shortCards = shortCardCount(deck)
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(deck.missing) \(deck.missing == 1 ? "copy" : "copies") missing")
                        .font(.subheadline.weight(.bold))
                        .foregroundStyle(Theme.missingText)
                    Text("\(shortCards) \(shortCards == 1 ? "card" : "cards") short in \(state.isHousehold ? "the household" : "your collection")")
                        .font(.caption)
                        .foregroundStyle(Theme.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 12)
                .padding(.vertical, 9)
                .background(Theme.missingBg)
                .overlay(alignment: .leading) {
                    Rectangle().fill(Theme.missingBorder).frame(width: 3)
                }
            }

            HStack(spacing: 8) {
                if state.isHousehold {
                    PillMenu(label: "Owner", selection: Binding(
                        get: { deck.ownerId ?? "" },
                        set: { v in Task { self.deck?.ownerId = v.isEmpty ? nil : v; await save(ownerChanged: true) } }),
                             options: household.people.map { ($0.id, $0.displayName) } + [("", "Shared")])
                    .disabled(saving)
                    .accessibilityIdentifier("deck-owner-picker")
                }
                if deck.status != nil {
                    PillMenu(label: "Deck status", selection: Binding(
                        get: { (deck.status ?? .built).rawValue },
                        set: { v in Task {
                            guard let st = DeckStatus(rawValue: v), st != self.deck?.status else { return }
                            self.deck?.status = st
                            await save(status: st)
                        } }),
                             options: DeckStatus.allCases.map { ($0.rawValue, $0.title) })
                    .disabled(saving)
                }
                Spacer(minLength: 0)
                Text(money(deckValue(deck)))
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.muted)
                    .monospacedDigit()
            }
            if let st = deck.status {
                VStack(alignment: .leading, spacing: 6) {
                    if st == .built, let verified = deck.collectionVerified {
                        Chip(text: verified ? "Collection verified" : "Not verified", style: verified ? .good : .bad)
                    }
                    Text(st == .built ? "Owned: limited to available collection copies; its sleeved cards are held." : "Theory: any catalog card, on the honor system; nothing is held.")
                        .font(.caption).foregroundStyle(Theme.muted)
                }
            }
            ErrorText(error: error)
            if deck.game == CardGame.riftbound.rawValue {
                HStack(alignment: .top, spacing: 12) {
                    slot("Legend", deck.legend) { self.deck?.legend = nil }
                    slot("Champion", deck.champion) { self.deck?.champion = nil }
                }
            }
            if deck.problems.isEmpty {
                DeckLabel(title: "Deck is legal", icon: .owned, iconSize: 15, spacing: 6)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.good)
            } else {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(deck.problems, id: \.self) { p in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Circle().fill(Theme.bad).frame(width: 6, height: 6)
                            Text(p.message).font(.footnote).foregroundStyle(Color(hex: 0xf5b5af))
                        }
                    }
                }
            }
            Button("Delete deck", role: .destructive) { confirmDelete = true }
                .disabled(deleting)
                .font(.subheadline).foregroundStyle(Theme.bad)
                .confirmationDialog("Delete \(deck.name)? Cards sleeved in it go back to the binder.",
                                    isPresented: $confirmDelete, titleVisibility: .visible) {
                    Button("Delete", role: .destructive) { Task { await delete() } }
                }
        }
        .panel(radius: 12, padding: 14)
    }

    private func zoneStat(value: String, label: String, icon: DeckIcon) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(value)
                .font(.system(size: 16, weight: .bold))
                .foregroundStyle(Theme.text)
                .monospacedDigit()
            HStack(spacing: 4) {
                icon.image(size: 12).foregroundStyle(Theme.kicker)
                Text(label)
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func zoneCount(_ d: Deck, _ zone: Zone) -> Int {
        d.cards.filter { $0.zone == zone }.reduce(0) { $0 + $1.qty }
    }

    private func shortCardCount(_ d: Deck) -> Int {
        var names = Set(d.cards.filter { $0.have < need(d, $0.card.cleanName) }.map { $0.card.cleanName })
        if let legend = d.legend, legend.owned < 1 {
            names.insert(legend.cleanName)
        }
        if let champion = d.champion, champion.owned < need(d, champion.cleanName) {
            names.insert(champion.cleanName)
        }
        return max(names.count, d.missing > 0 ? 1 : 0)
    }

    private func deckValue(_ d: Deck) -> Double {
        d.value ?? d.cards.reduce(0) { $0 + Double($1.qty) * ($1.card.price ?? 0) } + (d.legend?.price ?? 0) + (d.champion?.price ?? 0)
    }

    private var saveState: some View {
        HStack(spacing: 6) {
            Circle().fill(error != nil ? Theme.bad : saving ? Theme.warn : Theme.good).frame(width: 7, height: 7)
            Text(error != nil ? "Not saved" : saving ? "Saving…" : "Saved")
        }.font(.footnote).foregroundStyle(error != nil ? Theme.bad : Theme.muted)
    }

    private func kpi(_ v: String, _ k: String, color: Color = Theme.text) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(v).font(.system(size: 22, weight: .bold)).monospacedDigit().foregroundStyle(color)
            Text(k).font(.caption).foregroundStyle(Theme.muted)
        }
    }

    private func mainCount(_ d: Deck) -> Int {
        d.cards.filter { $0.zone == .main }.reduce(0) { $0 + $1.qty } + (d.champion != nil ? 1 : 0)
    }

    /// Copies of a card (by name, any printing) the deck needs, counting the Legend and Champion slots.
    private func need(_ d: Deck, _ name: String) -> Int {
        d.cards.filter { $0.card.cleanName == name }.reduce(0) { $0 + $1.qty }
            + [d.legend, d.champion].filter { $0?.cleanName == name }.count
    }

    @ViewBuilder private func zoneList(_ deck: Deck, _ zone: Zone) -> some View {
        let lines = deck.cards.filter { $0.zone == zone }
        let n = lines.reduce(0) { $0 + $1.qty } + (zone == .main && deck.champion != nil ? 1 : 0)
        if !lines.isEmpty || zone == .main || zone == .side {
            VStack(alignment: .leading, spacing: 6) {
                SectionLabel(text: zone.title, count: n, trailing: "Owned / needed")
                if lines.isEmpty {
                    Text("Empty").font(.footnote).foregroundStyle(Theme.faint).padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line, style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                }
                ForEach(lines, id: \.card.id) { l in
                    let needed = need(deck, l.card.cleanName)
                    let short = l.have < needed
                    DeckLineRow(card: l.card, qty: l.qty, onView: { view = l.card }, chips: {
                        Text("\(l.have) / \(needed)")
                            .font(.caption.weight(short ? .bold : .medium))
                            .monospacedDigit()
                            .foregroundStyle(short ? Theme.warn : Theme.muted)
                        if l.sleeved > 0 { Chip(text: "in deck \(l.sleeved)") }
                        if short && l.reserved > 0 { Chip(text: "\(l.reserved) in other decks") }
                        if short, let f = l.friends.first {
                            Chip(text: "\(f.name) has \(f.qty)" + (l.friends.count > 1 ? " +\(l.friends.count - 1)" : ""), style: .good)
                        }
                    }) {
                        IconButton(icon: .remove, label: "Remove one \(l.card.name)") { Task { await bump(l.card, zone, -1) } }
                        IconButton(icon: .add, label: "Add one \(l.card.name)") { Task { await bump(l.card, zone, 1) } }
                        if zone == .main {
                            Button("side") { Task { await toSide(l.card) } }
                                .font(.caption).foregroundStyle(Theme.muted).buttonStyle(.plain)
                                .accessibilityLabel("Move one \(l.card.name) to the sideboard")
                        } else if zone == .side {
                            Button("main") { Task { await toMain(l.card) } }
                                .font(.caption).foregroundStyle(Theme.accent).buttonStyle(.plain)
                                .accessibilityLabel("Move one \(l.card.name) to the main deck")
                        }
                    }
                }
            }
        }
    }

    private func slot(_ title: String, _ card: Card?, clear: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title.uppercased()).font(.system(size: 11, weight: .semibold)).tracking(1).foregroundStyle(Theme.muted)
                Spacer()
                if card != nil {
                    Button("Clear") { Task { clear(); await save() } }.font(.caption).foregroundStyle(Theme.muted).buttonStyle(.plain)
                }
            }
            if let card {
                CardImage(card: card).cardShadow().onTapGesture { view = card }
            } else {
                RoundedRectangle(cornerRadius: 8).fill(Color.black.opacity(0.18))
                    .aspectRatio(744 / 1039, contentMode: .fit)
                    .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line2, style: StrokeStyle(lineWidth: 1.5, dash: [5, 4])))
                    .overlay(Text(title == "Legend" ? "Add cards, then pick a Legend." : "Add cards, then pick a champion unit.")
                        .font(.caption).foregroundStyle(Theme.muted).multilineTextAlignment(.center).padding(10))
            }
        }.frame(maxWidth: 160)
    }

    private func suggestionPanel(_ sg: Suggestions) -> some View {
        let picks = sg.picks.filter { $0.score > 0 }
        let st = sg.stats
        return VStack(alignment: .leading, spacing: 12) {
            Label("Suggestions", systemImage: "lightbulb").font(.headline).labelStyle(GoldIconLabel())
            FlowChips(items: st.types.sorted { $0.key < $1.key }.map { ("\($0.value) \($0.key)", ChipStyle.plain) }
                      + (st.avgEnergy.map { [(String(format: "%.1f avg energy", $0), ChipStyle.gold)] } ?? [])
                      + [("\(st.interaction) interaction", .plain), ("\(st.draw) draw", .plain), ("\(st.fast) Action/Reaction", .plain)])
            ForEach(st.warnings, id: \.self) { w in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Circle().fill(Theme.warn).frame(width: 6, height: 6)
                    Text(w).font(.footnote).foregroundStyle(Color(hex: 0xf3d2a0))
                }
            }
            SectionLabel(text: "From your collection")
            if picks.isEmpty { Text("Nothing you own links to this deck yet.").font(.footnote).foregroundStyle(Theme.muted) }
            ForEach(picks.prefix(8), id: \.card.id) { pickRow($0) }
            if !sg.staples.isEmpty {
                SectionLabel(text: "Tournament staples you don't run · \(sg.tournamentDecks ?? 0) decks")
                ForEach(sg.staples.prefix(8), id: \.card.id) { pickRow($0) }
            }
        }.panel()
    }

    private func pickRow(_ p: Pick) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            DeckLineRow(card: p.card, qty: nil, onView: { view = p.card }, chips: {
                Chip(text: p.have > 0 ? "own \(p.have)" : "to buy", style: p.have > 0 ? .good : .bad)
                if p.inDeck > 0 { Chip(text: "\(p.inDeck) in deck") }
            }) {
                if p.canAdd ?? true {
                    IconButton(icon: .add, label: "Add \(p.card.name)") {
                        Task {
                            if p.card.type == "Legend" { deck?.legend = p.card; await save() } else { await bump(p.card, Zone.defaultFor(p.card), 1) }
                        }
                    }
                }
            }
            if !p.reasons.isEmpty {
                Text(p.reasons.joined(separator: " · ")).font(.caption).foregroundStyle(Theme.muted).padding(.horizontal, 10)
            }
        }
    }

    private func pickSheet(_ c: Card) -> some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    UtilityHeader(kicker: "\(c.setName.uppercased()) #\(c.collectorNumber)", title: c.name)
                    CardArtGlowStage(card: c)
                    CardFacts(card: c)
                    if let d = deck {
                        let lines = d.cards.filter { $0.card.cleanName == c.cleanName }
                        if let first = lines.first {
                            HStack(spacing: 6) {
                                ForEach(Zone.allCases, id: \.self) { z in
                                    let n = lines.filter { $0.zone == z }.reduce(0) { $0 + $1.qty }
                                    if n > 0 { Chip(text: "\(n) in \(z.title.lowercased())") }
                                }
                                Chip(text: "own \(first.have)", style: first.have < need(d, c.cleanName) ? .bad : .good)
                                if first.sleeved > 0 { Chip(text: "\(first.sleeved) sleeved") }
                            }
                        }
                    }
                    FriendsHaveSection(card: c)
                    if c.type == "Legend" {
                        Button("Make Legend") { Task { deck?.legend = c; await save(); view = nil } }.buttonStyle(PrimaryButtonStyle())
                    } else {
                        Button { Task { await bump(c, Zone.defaultFor(c), 1); view = nil } } label: {
                            Label("Add to \(Zone.defaultFor(c).title.lowercased())", systemImage: "plus")
                        }.buttonStyle(PrimaryButtonStyle())
                        if Zone.defaultFor(c) == .main {
                            Button("Add to sideboard") { Task { await bump(c, .side, 1); view = nil } }.buttonStyle(PillButtonStyle())
                        }
                        if c.isChampionUnit {
                            Button("Make champion") { Task { deck?.champion = c; await save(); view = nil } }.buttonStyle(PillButtonStyle())
                        }
                    }
                }.padding()
            }
            .page()
            .toolbar { Button("Close") { view = nil } }
        }
    }

    private func load() async {
        do { deck = try await API.shared.get("decks/\(deckId)"); savedNotes = deck?.notes ?? ""; savedName = deck?.name ?? "" } catch { self.error = error.localizedDescription }
        await loadSuggestions()
    }

    private func loadSuggestions() async {
        suggestions = try? await API.shared.get("decks/\(deckId)/suggestions")
    }

    private func curve(_ d: Deck) -> [Int] {
        var c = Array(repeating: 0, count: 8)
        for l in d.cards where l.zone == .main { c[min(7, l.card.energy ?? 0)] += l.qty }
        if let ch = d.champion { c[min(7, ch.energy ?? 0)] += 1 }
        return c
    }

    private func toSide(_ card: Card) async {
        guard var d = deck, let i = d.cards.firstIndex(where: { $0.card.id == card.id && $0.zone == .main }) else { return }
        d.cards[i].qty -= 1
        if d.cards[i].qty <= 0 { d.cards.remove(at: i) }
        if let j = d.cards.firstIndex(where: { $0.card.id == card.id && $0.zone == .side }) { d.cards[j].qty += 1 }
        else { d.cards.append(DeckLine(card: card, zone: .side, qty: 1, have: card.owned, sleeved: 0)) }
        deck = d
        await save()
    }

    private func toMain(_ card: Card) async {
        guard var d = deck, let i = d.cards.firstIndex(where: { $0.card.id == card.id && $0.zone == .side }) else { return }
        d.cards[i].qty -= 1
        if d.cards[i].qty <= 0 { d.cards.remove(at: i) }
        if let j = d.cards.firstIndex(where: { $0.card.id == card.id && $0.zone == .main }) { d.cards[j].qty += 1 }
        else { d.cards.append(DeckLine(card: card, zone: .main, qty: 1, have: card.owned, sleeved: 0)) }
        deck = d
        await save()
    }

    private func bump(_ card: Card, _ zone: Zone, _ delta: Int) async {
        guard var d = deck else { return }
        if let i = d.cards.firstIndex(where: { $0.card.id == card.id && $0.zone == zone }) {
            d.cards[i].qty += delta
            if d.cards[i].qty <= 0 { d.cards.remove(at: i) }
        } else if delta > 0 {
            d.cards.append(DeckLine(card: card, zone: zone, qty: delta, have: card.owned, sleeved: 0))
        }
        deck = d
        await save()
    }

    private func save(ownerChanged: Bool = false, status: DeckStatus? = nil) async {
        guard var d = deck else { return }
        if d.name.trimmingCharacters(in: .whitespaces).isEmpty { d.name = savedName; deck?.name = savedName }
        // Saves go out one at a time in the order they were made, so an older snapshot never lands after a newer one.
        let body = DeckIn(d, status: status)
        let previous = lastSave
        saveSeq += 1
        let seq = saveSeq
        let mine = Task { @MainActor in
            await previous?.value
            guard household.isCurrent else { return }
            do {
                let saved: Deck = try await API.shared.put("decks/\(d.id)", body)
                // A newer save is queued with later local edits; only the last response replaces the deck.
                guard seq == saveSeq else { return }
                deck = saved
                savedNotes = saved.notes; savedName = saved.name; error = nil
            } catch {
                self.error = error.localizedDescription
                guard seq == saveSeq, let fresh: Deck = try? await API.shared.get("decks/\(d.id)") else { return }
                let draftName = deck?.name ?? fresh.name
                let draftNotes = deck?.notes ?? fresh.notes
                deck = fresh
                deck?.name = draftName
                deck?.notes = draftNotes
                savedNotes = fresh.notes; savedName = fresh.name
            }
        }
        lastSave = mine
        pendingSaves += 1
        defer { pendingSaves -= 1 }
        await mine.value
        guard household.isCurrent, error == nil else { return }
        // An owner change also moves the deck's cards; the PUT returns the updated deck, the deck list changes too.
        if ownerChanged || status != nil { await household.refresh() }
        await loadSuggestions()
    }

    private func delete() async {
        guard let d = deck, household.isCurrent, !deleting else { return }
        deleting = true
        defer { deleting = false }
        do {
            try await API.shared.delete("decks/\(d.id)")
            await household.refresh()
            if household.isCurrent { dismiss() }
        } catch is CancellationError {
        } catch {
            deleteError = error.localizedDescription
        }
    }
}

@MainActor @Observable
final class CoachSession {
    struct Proposal {
        let revision: String
        let changes: [CoachChange]
        var applied = false
        var error: String?
    }

    var turns: [Turn] = []
    var proposals: [Int: Proposal] = [:]
    var draft = ""
    var busy = false
    var applying = false
    var error: String?

    func reset() {
        guard !busy, !applying else { return }
        turns = []
        proposals = [:]
        draft = ""
        error = nil
    }

    func ask(deckId: String, message: String) async {
        let m = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !m.isEmpty, !busy, !applying else { return }
        busy = true
        error = nil
        draft = ""
        let history = turns
        turns.append(Turn(role: "user", content: m))
        do {
            let r: CoachOut = try await API.shared.post("decks/\(deckId)/coach", CoachIn(message: m, history: Array(history.suffix(30))), timeout: 150)
            if let revision = r.revision, let changes = r.changes, !changes.isEmpty {
                proposals[turns.count] = Proposal(revision: revision, changes: changes)
            }
            turns.append(Turn(role: "assistant", content: r.reply))
        } catch {
            self.error = error.localizedDescription
            turns = history
            draft = m
        }
        busy = false
    }

    func apply(deckId: String, turn: Int, onApplied: (Deck) -> Void) async {
        guard !busy, !applying, var proposal = proposals[turn], !proposal.applied else { return }
        applying = true
        defer { applying = false }
        proposal.error = nil
        proposals[turn] = proposal
        do {
            let result: CoachApplyOut = try await API.shared.post("decks/\(deckId)/coach/apply", CoachApplyIn(
                revision: proposal.revision, changes: proposal.changes))
            onApplied(result.deck)
            proposal.applied = true
        } catch {
            proposal.error = error.localizedDescription
        }
        proposals[turn] = proposal
    }
}

struct CoachView: View {
    let deck: Deck
    @Bindable var session: CoachSession
    let onApplied: (Deck) -> Void
    @Environment(\.dismiss) private var dismiss
    private let starters = ["What are this deck's weaknesses?", "Suggest swaps from cards we own",
                            "How should I mulligan?", "Fill the deck to 40 with cards we own"]
    private var canSend: Bool {
        !session.busy && !session.applying && !session.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        if session.turns.isEmpty {
                            Text("Ask Claude about this list and the cards in your workspace. Review suggested changes before applying them.")
                                .font(.subheadline).foregroundStyle(Theme.muted)
                            ForEach(starters, id: \.self) { s in
                                Button { Task { await session.ask(deckId: deck.id, message: s) } } label: {
                                    Text(s).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 14).padding(.vertical, 11)
                                        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12))
                                        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.line))
                                }.buttonStyle(.plain)
                            }
                        }
                        ForEach(Array(session.turns.enumerated()), id: \.offset) { i, t in
                            VStack(alignment: .leading, spacing: 10) {
                                if t.role == "user" { Text(t.content) }
                                else { CoachMarkdown(text: t.content) }
                                if let proposal = session.proposals[i] { proposalPanel(proposal, turn: i) }
                            }
                                .font(.subheadline)
                                .padding(.horizontal, 14).padding(.vertical, 11)
                                .foregroundStyle(t.role == "user" ? Theme.accentInk : Theme.text)
                                .background(t.role == "user" ? AnyShapeStyle(Theme.gold) : AnyShapeStyle(Theme.surface2),
                                            in: UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: t.role == "user" ? 16 : 5,
                                                                       bottomTrailingRadius: t.role == "user" ? 5 : 16, topTrailingRadius: 16))
                                .frame(maxWidth: 300, alignment: t.role == "user" ? .trailing : .leading)
                                .frame(maxWidth: .infinity, alignment: t.role == "user" ? .trailing : .leading)
                        }
                        if session.busy { ProgressView("Thinking…") }
                        ErrorText(error: session.error)
                        Color.clear.frame(height: 1).id("end")
                    }.padding()
                }
                .scrollDismissesKeyboard(.interactively)
                .page()
                .onAppear {
                    if !session.turns.isEmpty { proxy.scrollTo("end") }
                }
                .onChange(of: session.turns.count) { withAnimation { proxy.scrollTo("end") } }
            }
            .safeAreaInset(edge: .bottom) {
                HStack(alignment: .bottom, spacing: 6) {
                    TextField("Message", text: $session.draft, axis: .vertical)
                        .lineLimit(1...5)
                        .font(.body)
                        .padding(.leading, 14)
                        .padding(.trailing, 4)
                        .padding(.vertical, 9)
                    Button { Task { await session.ask(deckId: deck.id, message: session.draft) } } label: {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(canSend ? Theme.accentInk : Theme.faint)
                            .frame(width: 30, height: 30)
                            .background(canSend ? AnyShapeStyle(Theme.gold) : AnyShapeStyle(Theme.surface3), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .disabled(!canSend)
                    .accessibilityLabel("Send")
                    .padding(.trailing, 5)
                    .padding(.bottom, 5)
                }
                .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Theme.line2))
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(Theme.bg.opacity(0.96))
                .overlay(alignment: .top) { Rectangle().fill(Theme.line).frame(height: 1) }
            }
            .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { dismissKeyboard() } } }
            .navigationTitle("Deck coach").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if !session.turns.isEmpty {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("New chat") { session.reset() }.disabled(session.busy || session.applying)
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }.disabled(session.applying)
                }
            }
        }
        .interactiveDismissDisabled(session.applying)
    }

    private func proposalPanel(_ proposal: CoachSession.Proposal, turn: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Divider()
            Text("Proposed deck changes").font(.headline)
            ForEach(proposal.changes.indices, id: \.self) { index in
                let change = proposal.changes[index]
                VStack(alignment: .leading, spacing: 4) {
                    if let remove = change.remove { changeRow(remove, adding: false) }
                    if let add = change.add { changeRow(add, adding: true) }
                }
            }
            if proposal.applied {
                Chip(text: "Applied", style: .good)
            } else {
                Button(proposal.changes.count == 1 ? "Apply" : "Apply all") {
                    Task { await session.apply(deckId: deck.id, turn: turn, onApplied: onApplied) }
                }.buttonStyle(PrimaryButtonStyle())
            }
            ErrorText(error: proposal.error)
        }
        .disabled(session.busy || session.applying)
    }

    private func changeRow(_ line: CoachChange.Line, adding: Bool) -> some View {
        Text("\(adding ? "+" : "−")\(line.qty) × \(line.name) · \(line.zone.title)")
            .foregroundStyle(adding ? Theme.good : Theme.bad)
    }
}

private struct CoachMarkdown: View {
    private struct Block {
        let intent: PresentationIntent?
        var content = AttributedString()

        var kind: PresentationIntent.Kind? { intent?.components.first?.kind }
        var listPrefix: String? {
            guard let components = intent?.components else { return nil }
            for (index, component) in components.enumerated() {
                if case .listItem(let ordinal) = component.kind {
                    if case .orderedList? = components.dropFirst(index + 1).first?.kind { return "\(ordinal)." }
                    return "•"
                }
            }
            return nil
        }
    }

    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                switch block.kind {
                case .header(let level):
                    Text(block.content).font(level <= 2 ? .headline : .subheadline.bold())
                case .codeBlock:
                    Text(block.content).font(.system(.footnote, design: .monospaced))
                case .thematicBreak:
                    Divider()
                default:
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if let prefix = block.listPrefix { Text(prefix).accessibilityHidden(true) }
                        Text(block.content)
                    }
                }
            }
        }
    }

    private var blocks: [Block] {
        let parsed = (try? AttributedString(markdown: text)) ?? AttributedString(text)
        var result: [Block] = []
        for run in parsed.runs where run.imageURL == nil {
            let intent = run.presentationIntent
            var content = AttributedString(parsed[run.range])
            if let link = run.link, !["http", "https"].contains(link.scheme?.lowercased() ?? "") {
                content.link = nil
            }
            if let last = result.indices.last, result[last].intent == intent {
                result[last].content += content
            } else {
                result.append(Block(intent: intent, content: content))
            }
        }
        return result
    }
}

struct EnergyCurve: View {
    let counts: [Int]
    var body: some View {
        let top = max(1, counts.max() ?? 1)
        VStack(alignment: .leading, spacing: 6) {
            SectionLabel(text: "Cost curve")
            HStack(alignment: .bottom, spacing: 6) {
                ForEach(counts.indices, id: \.self) { i in
                    VStack(spacing: 4) {
                        Text(counts[i] > 0 ? "\(counts[i])" : " ")
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(Theme.muted)
                            .monospacedDigit()
                        UnevenRoundedRectangle(topLeadingRadius: 3, bottomLeadingRadius: 0, bottomTrailingRadius: 0, topTrailingRadius: 3)
                            .fill(counts[i] > 0 ? Theme.curveBar : Theme.surface3)
                            .frame(height: max(3, 64 * CGFloat(counts[i]) / CGFloat(top)))
                        Text(i == counts.count - 1 ? "\(i)+" : "\(i)")
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.muted)
                    }.frame(maxWidth: .infinity)
                }
            }
        }
    }
}

/// A deck or suggestion line: a faded art strip on the right, count, energy gem, name with its chips below, then the controls.
struct DeckLineRow<Chips: View, Trailing: View>: View {
    let card: Card
    let qty: Int?
    let onView: () -> Void
    @ViewBuilder var chips: Chips
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(spacing: 8) {
            if let qty { (Text("\(qty)").fontWeight(.heavy) + Text("×").foregroundStyle(Theme.faint)).monospacedDigit().frame(minWidth: 26, alignment: .trailing) }
            Text(card.energy.map(String.init) ?? "")
                .font(.system(size: 12, weight: .heavy))
                .foregroundStyle(Color(hex: 0x241a05))
                .frame(width: 24, height: 24)
                .background(card.energy == nil
                            ? AnyShapeStyle(Theme.surface3)
                            : AnyShapeStyle(RadialGradient(colors: [Color(hex: 0xfff6dc), Color(hex: 0xe2c98a), Color(hex: 0xb8924a)],
                                                           center: UnitPoint(x: 0.35, y: 0.3), startRadius: 0, endRadius: 16)), in: Circle())
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    DomainDots(domains: card.domains)
                    Text(card.name).font(.system(size: 14, weight: .semibold)).lineLimit(1).shadow(color: .black.opacity(0.9), radius: 4)
                }
                FlowLayout(spacing: 4) { chips }
            }
            .layoutPriority(1)
            .contentShape(Rectangle())
            .onTapGesture(perform: onView)
            Spacer(minLength: 0)
            trailing
        }
        .padding(.leading, 10).padding(.trailing, 8).padding(.vertical, 6)
        .frame(minHeight: 46)
        .background(alignment: .trailing) {
            GeometryReader { g in
                CardImage(card: card, fill: true)
                    .frame(width: g.size.width * 0.78, height: g.size.height * 2.2, alignment: .top)
                    .offset(y: -g.size.height * 0.35)
                    .frame(width: g.size.width * 0.78, height: g.size.height).clipped()
                    .mask(LinearGradient(colors: [.clear, .black], startPoint: .leading, endPoint: UnitPoint(x: 0.7, y: 0.5)))
                    .opacity(0.42)
                    .frame(maxWidth: .infinity, alignment: .trailing)
            }
        }
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 11))
        .clipShape(RoundedRectangle(cornerRadius: 11))
        .overlay(RoundedRectangle(cornerRadius: 11).strokeBorder(Theme.line))
    }
}

/// Chips that wrap onto as many rows as they need.
struct FlowChips: View {
    let items: [(String, ChipStyle)]
    var body: some View {
        FlowLayout(spacing: 6) { ForEach(items, id: \.0) { Chip(text: $0.0, style: $0.1) } }
    }
}

struct FlowLayout: Layout {
    var spacing: CGFloat = 6
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        rows(proposal.width ?? .infinity, subviews).size
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (i, item) in rows(bounds.width, subviews).items.enumerated() {
            subviews[i].place(at: CGPoint(x: bounds.minX + item.point.x, y: bounds.minY + item.point.y), proposal: item.proposal)
        }
    }
    private func rows(_ width: CGFloat, _ subviews: Subviews) -> (size: CGSize, items: [(point: CGPoint, proposal: ProposedViewSize)]) {
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0, maxX: CGFloat = 0
        var items: [(CGPoint, ProposedViewSize)] = []
        for v in subviews {
            let ideal = v.sizeThatFits(.unspecified)
            let proposal = ideal.width > width ? ProposedViewSize(width: width, height: nil) : .unspecified
            let s = ideal.width > width ? v.sizeThatFits(proposal) : ideal
            if x > 0 && x + s.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            items.append((CGPoint(x: x, y: y), proposal))
            x += s.width + spacing; rowH = max(rowH, s.height); maxX = max(maxX, x - spacing)
        }
        return (CGSize(width: maxX, height: y + rowH), items)
    }
}

struct GoldIconLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 8) { configuration.icon.foregroundStyle(Theme.accent); configuration.title }
    }
}
