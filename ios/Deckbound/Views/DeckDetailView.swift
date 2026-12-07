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
    @State private var error: String?
    @State private var savedNotes = ""
    @State private var savedName = ""
    @State private var confirmDelete = false
    @State private var suggestions: Suggestions?

    @State private var pendingSaves = 0
    @State private var lastSave: Task<Void, Never>?
    @State private var saveSeq = 0
    private var saving: Bool { pendingSaves > 0 }

    var body: some View {
        Group {
            if let deck {
                ScrollView {
                    VStack(alignment: .leading, spacing: 26) {
                        hero(deck)
                        HStack(spacing: 8) {
                            Button { adding = true } label: { Label("Add cards", systemImage: "plus") }.buttonStyle(PrimaryButtonStyle())
                            Button { coaching = true } label: { Label("Deck coach", systemImage: "sparkles") }.buttonStyle(PillButtonStyle())
                        }
                        ForEach(Zone.allCases, id: \.self) { zone in zoneList(deck, zone) }
                        if let sg = suggestions { suggestionPanel(sg) }
                        VStack(alignment: .leading, spacing: 10) {
                            SectionLabel(text: "Notes")
                            TextField("Game plan, matchups, cards to try…", text: Binding(
                                get: { deck.notes }, set: { self.deck?.notes = $0 }), axis: .vertical)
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
                .toolbar { Button { adding = true } label: { Label("Add cards", systemImage: "plus") } }
                .sheet(isPresented: $adding) {
                    NavigationStack {
                        ScrollView { CardSearch { view = $0 }.padding() }
                            .scrollDismissesKeyboard(.interactively)
                            .page()
                            .navigationTitle("Add cards").navigationBarTitleDisplayMode(.inline)
                            .toolbar { Button("Done") { adding = false } }
                            .sheet(item: $view) { c in pickSheet(c) }
                    }
                }
                .sheet(item: adding ? .constant(nil) : $view) { c in pickSheet(c) }
                .sheet(isPresented: $coaching) { CoachView(deck: deck) }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity).background(Backdrop())
            }
        }
        .task { await load() }
        .onDisappear {
            Task {
                if let d = deck, d.notes != savedNotes || d.name != savedName { await save() }
                await household.refresh()
            }
        }
    }

    /// Name, owner, status and save state over the legend's blurred art; then the slots, numbers, curve and legality.
    private func hero(_ deck: Deck) -> some View {
        VStack(alignment: .leading, spacing: 18) {
            TextField("Deck name", text: Binding(get: { deck.name }, set: { if $0.count <= 80 { self.deck?.name = $0 } }))
                .font(.system(size: 26, weight: .bold))
                .submitLabel(.done)
                .onSubmit { Task { await save() } }
            HStack(spacing: 8) {
                PillMenu(label: "Owner", selection: Binding(
                    get: { deck.ownerId ?? "" },
                    set: { v in Task { self.deck?.ownerId = v.isEmpty ? nil : v; await save(takeCards: true) } }),
                         options: household.people.map { ($0.id, $0.displayName) } + [("", "Unassigned")])
                .disabled(saving)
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
                saveState
            }
            if let st = deck.status {
                Text(st == .built ? "Built: its sleeved cards are held for this deck." : "Idea: a list that holds no cards.")
                    .font(.caption).foregroundStyle(Theme.muted)
            }
            HStack(alignment: .top, spacing: 12) {
                slot("Legend", deck.legend) { self.deck?.legend = nil }
                slot("Champion", deck.champion) { self.deck?.champion = nil }
            }
            HStack(alignment: .top, spacing: 24) {
                kpi("\(mainCount(deck))", "Main deck")
                kpi("\(deck.missing)", "Missing", color: deck.missing > 0 ? Theme.bad : Theme.good)
                kpi(money(deck.value ?? deck.cards.reduce(0) { $0 + Double($1.qty) * ($1.card.price ?? 0) } + (deck.legend?.price ?? 0) + (deck.champion?.price ?? 0)), "Value")
            }
            EnergyCurve(counts: curve(deck))
            if deck.problems.isEmpty {
                Label("Deck is legal", systemImage: "checkmark.seal.fill").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.good)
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
                .font(.subheadline).foregroundStyle(Theme.bad)
                .confirmationDialog("Delete \(deck.name)? Cards sleeved in it go back to the binder.",
                                    isPresented: $confirmDelete, titleVisibility: .visible) {
                    Button("Delete", role: .destructive) { Task { await delete() } }
                }
        }
        .padding(18)
        .background {
            ZStack {
                LinearGradient(colors: [Color(hex: 0x191c2a), Color(hex: 0x11131d)], startPoint: .topLeading, endPoint: .bottomTrailing)
                if let l = deck.legend {
                    CardImage(card: l, fill: true).blur(radius: 40).saturation(1.5).opacity(0.38).scaleEffect(1.3)
                }
                LinearGradient(colors: [Theme.bg.opacity(0.2), Theme.bg.opacity(0.75)], startPoint: .leading, endPoint: .trailing)
            }
            .clipShape(RoundedRectangle(cornerRadius: 22))
        }
        .overlay(RoundedRectangle(cornerRadius: 22).strokeBorder(Theme.line))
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
        if !lines.isEmpty || zone == .main {
            VStack(alignment: .leading, spacing: 6) {
                SectionLabel(text: zone.title, count: n)
                if lines.isEmpty {
                    Text("Empty").font(.footnote).foregroundStyle(Theme.faint).padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.line, style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                }
                ForEach(lines, id: \.card.id) { l in
                    let short = l.have < need(deck, l.card.cleanName)
                    DeckLineRow(card: l.card, qty: l.qty, onView: { view = l.card }, chips: {
                        Chip(text: "own \(l.have)", style: short ? .bad : .good)
                        if l.sleeved > 0 { Chip(text: "in deck \(l.sleeved)") }
                        if short && l.reserved > 0 { Chip(text: "\(l.reserved) in other decks") }
                    }) {
                        IconButton(systemName: "minus", label: "Remove one \(l.card.name)") { Task { await bump(l.card, zone, -1) } }
                        IconButton(systemName: "plus", label: "Add one \(l.card.name)") { Task { await bump(l.card, zone, 1) } }
                        if zone == .main {
                            Button("side") { Task { await toSide(l.card) } }
                                .font(.caption).foregroundStyle(Color(hex: 0xc3c7d4)).buttonStyle(.plain)
                                .accessibilityLabel("Move one \(l.card.name) to the sideboard")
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
                IconButton(systemName: "plus", label: "Add \(p.card.name)") {
                    Task {
                        if p.card.type == "Legend" { deck?.legend = p.card; await save() } else { await bump(p.card, Zone.defaultFor(p.card), 1) }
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
                VStack(alignment: .leading, spacing: 12) {
                    CardImage(card: c).frame(maxHeight: 340).frame(maxWidth: .infinity)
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

    private func save(takeCards: Bool = false, status: DeckStatus? = nil) async {
        guard var d = deck else { return }
        if d.name.trimmingCharacters(in: .whitespaces).isEmpty { d.name = savedName; deck?.name = savedName }
        // Saves go out one at a time in the order they were made, so an older snapshot never lands after a newer one.
        let body = DeckIn(d, takeCards: takeCards, status: status)
        let previous = lastSave
        saveSeq += 1
        let seq = saveSeq
        let mine = Task { @MainActor in
            await previous?.value
            do {
                let saved: Deck = try await API.shared.put("decks/\(d.id)", body)
                // A newer save is queued with later local edits; only the last response replaces the deck.
                guard seq == saveSeq else { return }
                deck = saved
                savedNotes = saved.notes; savedName = saved.name; error = nil
            } catch { self.error = error.localizedDescription }
        }
        lastSave = mine
        pendingSaves += 1
        defer { pendingSaves -= 1 }
        await mine.value
        guard error == nil else { return }
        // An owner change also moves the deck's cards; the PUT returns the updated deck, the deck list changes too.
        if takeCards || status != nil { await household.refresh() }
        await loadSuggestions()
    }

    private func delete() async {
        guard let d = deck else { return }
        try? await API.shared.delete("decks/\(d.id)")
        await household.refresh()
        dismiss()
    }
}

struct CoachView: View {
    let deck: Deck
    @Environment(\.dismiss) private var dismiss
    @State private var turns: [Turn] = []
    @State private var text = ""
    @State private var busy = false
    @State private var error: String?
    private let starters = ["What are this deck's weaknesses?", "Suggest swaps from cards we own",
                            "How should I mulligan?", "Fill the deck to 40 with cards we own"]

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        if turns.isEmpty {
                            Text("Ask Claude about this list. It knows what you both own.").font(.subheadline).foregroundStyle(Theme.muted)
                            ForEach(starters, id: \.self) { s in
                                Button { Task { await ask(s) } } label: {
                                    Text(s).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 14).padding(.vertical, 11)
                                        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12))
                                        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.line))
                                }.buttonStyle(.plain)
                            }
                        }
                        ForEach(Array(turns.enumerated()), id: \.offset) { _, t in
                            Text((try? AttributedString(markdown: t.content,
                                                        options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(t.content))
                                .font(.subheadline)
                                .padding(.horizontal, 14).padding(.vertical, 11)
                                .foregroundStyle(t.role == "user" ? Theme.accentInk : Theme.text)
                                .background(t.role == "user" ? AnyShapeStyle(Theme.gold) : AnyShapeStyle(Theme.surface2),
                                            in: UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: t.role == "user" ? 16 : 5,
                                                                       bottomTrailingRadius: t.role == "user" ? 5 : 16, topTrailingRadius: 16))
                                .frame(maxWidth: 300, alignment: t.role == "user" ? .trailing : .leading)
                                .frame(maxWidth: .infinity, alignment: t.role == "user" ? .trailing : .leading)
                        }
                        if busy { ProgressView("Thinking…") }
                        ErrorText(error: error)
                        Color.clear.frame(height: 1).id("end")
                    }.padding()
                }
                .scrollDismissesKeyboard(.interactively)
                .page()
                .onChange(of: turns.count) { withAnimation { proxy.scrollTo("end") } }
            }
            .safeAreaInset(edge: .bottom) {
                HStack {
                    TextField("Ask about \(deck.name)", text: $text, axis: .vertical)
                        .padding(.horizontal, 16).padding(.vertical, 10)
                        .background(Theme.surface2, in: Capsule())
                        .overlay(Capsule().strokeBorder(Theme.line))
                    Button("Ask") { Task { await ask(text) } }.buttonStyle(PrimaryButtonStyle()).disabled(busy || text.isEmpty)
                }.padding().background(.ultraThinMaterial)
            }
            .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { dismissKeyboard() } } }
            .navigationTitle("Deck coach").navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
        }
    }

    private func ask(_ message: String) async {
        let m = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !m.isEmpty, !busy else { return }
        busy = true; error = nil; text = ""
        let history = turns
        turns.append(Turn(role: "user", content: m))
        do {
            let r: CoachOut = try await API.shared.post("decks/\(deck.id)/coach", CoachIn(message: m, history: Array(history.suffix(30))), timeout: 150)
            turns.append(Turn(role: "assistant", content: r.reply))
        } catch {
            self.error = error.localizedDescription
            turns = history
            text = m
        }
        busy = false
    }
}

struct EnergyCurve: View {
    let counts: [Int]
    var body: some View {
        let top = max(1, counts.max() ?? 1)
        VStack(alignment: .leading, spacing: 6) {
            SectionLabel(text: "Energy curve")
            HStack(alignment: .bottom, spacing: 6) {
                ForEach(counts.indices, id: \.self) { i in
                    VStack(spacing: 3) {
                        Text(counts[i] > 0 ? "\(counts[i])" : " ").font(.system(size: 11, weight: .semibold)).monospacedDigit()
                        UnevenRoundedRectangle(topLeadingRadius: 6, bottomLeadingRadius: 2, bottomTrailingRadius: 2, topTrailingRadius: 6)
                            .fill(counts[i] > 0
                                  ? AnyShapeStyle(LinearGradient(colors: [Theme.accent2, Theme.accent.opacity(0.55)], startPoint: .top, endPoint: .bottom))
                                  : AnyShapeStyle(Theme.surface3))
                            .frame(height: max(3, 64 * CGFloat(counts[i]) / CGFloat(top)))
                        Text(i == 7 ? "7+" : "\(i)").font(.system(size: 11)).foregroundStyle(Theme.muted)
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
        for (i, p) in rows(bounds.width, subviews).points.enumerated() {
            subviews[i].place(at: CGPoint(x: bounds.minX + p.x, y: bounds.minY + p.y), proposal: .unspecified)
        }
    }
    private func rows(_ width: CGFloat, _ subviews: Subviews) -> (size: CGSize, points: [CGPoint]) {
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0, maxX: CGFloat = 0
        var points: [CGPoint] = []
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0 && x + s.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            points.append(CGPoint(x: x, y: y))
            x += s.width + spacing; rowH = max(rowH, s.height); maxX = max(maxX, x - spacing)
        }
        return (CGSize(width: maxX, height: y + rowH), points)
    }
}

struct GoldIconLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 8) { configuration.icon.foregroundStyle(Theme.accent); configuration.title }
    }
}
