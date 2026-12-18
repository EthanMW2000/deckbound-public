import SwiftUI

let cardTypes = ["Unit", "Spell", "Gear", "Legend", "Rune", "Battlefield"]
let cardDomains = Theme.riftboundDomains

/// Catalog search shared by the Cards tab and the deck editor's "Add cards".
struct CardSearch: View {
    /// Bump to reload the current results (e.g. after adding copies, so owned counts update).
    var refresh = 0
    var game = CardGame.riftbound
    /// When false (inside the deck builder's "Add cards" sheet), hides collection +/- controls so
    /// tapping + adds to the deck instead of mutating the user's collection.
    var allowCollectionAdjust = true
    var onQuickAdd: ((Card) -> Void)? = nil
    var onPick: (Card) -> Void
    @State private var search = ""
    @State private var type = ""
    @State private var domain = ""
    @State private var ownedOnly = false
    @State private var cards: [Card] = []
    @State private var more = false
    @State private var loadedKey = ""
    /// Optimistic owned counts for cards with +/- requests in flight, keyed by card id.
    @State private var ownedOverride: [String: Int] = [:]
    @State private var pendingAdjust: [String: Int] = [:]
    @State private var adjustError: String?
    @FocusState private var searching: Bool

    private var domainChoices: [String] {
        game == .riftbound ? Theme.riftboundDomains : Theme.magicColors
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            SearchPill(prompt: "Search name, text or tag", text: $search, focus: $searching)
            HStack(spacing: 6) {
                if game == .riftbound {
                    FilterMenu(label: "Type", selection: $type, options: [("", "All types")] + cardTypes.map { ($0, $0) })
                }
                FilterMenu(
                    label: game == .riftbound ? "Domain" : "Color",
                    selection: $domain,
                    options: [("", game == .riftbound ? "All domains" : "All colors")] + domainChoices.map { ($0, $0) }
                )
                Toggle(isOn: $ownedOnly) {
                    DeckLabel(title: "Owned", icon: .owned, iconSize: 13, spacing: 4)
                }
                .toggleStyle(.button)
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold))
                .padding(.horizontal, 10)
                .frame(minHeight: 32)
                .foregroundStyle(ownedOnly ? Theme.accentInk : Theme.text)
                .background(ownedOnly ? Theme.accent : Theme.surface2, in: RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(ownedOnly ? Theme.accentBorder : Theme.line2))
            }
            ErrorText(error: adjustError)
            LazyVGrid(columns: collectionGridColumns, spacing: 12) {
                ForEach(cards) { c in
                    let owned = ownedOverride[c.id] ?? c.owned
                    Button {
                        searching = false
                        onPick(c)
                    } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            CardImage(card: c, cornerRadius: 5)
                                .frame(maxWidth: .infinity)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(c.name)
                                    .font(.system(size: 12.5, weight: .semibold))
                                    .foregroundStyle(Theme.text)
                                    .lineLimit(1)
                                HStack(spacing: 4) {
                                    DomainDots(domains: c.domains)
                                    Text(game == .magic ? c.printingLabel : c.type)
                                        .font(.system(size: 10.5))
                                        .foregroundStyle(Theme.muted)
                                        .lineLimit(1)
                                    Spacer(minLength: 0)
                                    if let price = c.price {
                                        Text(money(price))
                                            .font(.system(size: 10.5))
                                            .foregroundStyle(Theme.muted)
                                            .monospacedDigit()
                                    }
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("card-tile-\(c.id)")
                    // Kept outside the tile's Button so taps on +/- never open the card, and VoiceOver
                    // reaches them as separate buttons. The clear frame matches the card art's shape.
                    .overlay(alignment: .top) {
                        Color.clear
                            .aspectRatio(c.orientation == "landscape" ? 1039.0 / 744.0 : 744.0 / 1039.0, contentMode: .fit)
                            .frame(maxWidth: .infinity)
                            .allowsHitTesting(false)
                            .overlay(alignment: .bottom) {
                                if allowCollectionAdjust {
                                    QuickAdjust(card: c, owned: owned) { adjust(c, by: $0) }
                                        .padding(5)
                                } else {
                                    HStack(spacing: 4) {
                                        if owned > 0 {
                                            Text("own \(owned)")
                                                .font(.system(size: 10.5, weight: .bold).monospacedDigit())
                                                .foregroundStyle(Theme.text)
                                                .padding(.horizontal, 6)
                                                .padding(.vertical, 3)
                                                .background(Theme.bgDark.opacity(0.85), in: Capsule())
                                                .overlay(Capsule().strokeBorder(Theme.line2))
                                        }
                                        Spacer(minLength: 0)
                                        if let onQuickAdd {
                                            Button {
                                                searching = false
                                                onQuickAdd(c)
                                            } label: {
                                                Image(systemName: "plus")
                                                    .font(.system(size: 12, weight: .bold))
                                                    .foregroundStyle(Theme.accentInk)
                                                    .frame(width: 28, height: 28)
                                                    .background(Theme.copper, in: Circle())
                                                    .shadow(color: .black.opacity(0.45), radius: 3, y: 1)
                                            }
                                            .buttonStyle(.plain)
                                            .accessibilityLabel("Add \(c.name) to deck")
                                        }
                                    }
                                    .padding(5)
                                }
                            }
                    }
                }
            }
            .padding(.top, 4)
            if more {
                Button("Show more") { Task { await load(offset: cards.count) } }
                    .buttonStyle(PillButtonStyle())
                    .frame(maxWidth: .infinity)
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
            var q = ["q": search, "type": type, "domain": domain, "game": game.rawValue, "limit": "\(n)", "offset": "\(all.count)"]
            if ownedOnly { q["owned"] = "true" }
            guard let r: [Card] = try? await API.shared.get("cards", query: q.filter { !$0.value.isEmpty }) else { return }
            all += r
            if r.count < n { full = false; break }
        }
        cards = all
        more = full
        dropSettledOverrides()
    }

    private func load(offset: Int) async {
        var q = ["q": search, "type": type, "domain": domain, "game": game.rawValue, "limit": "60", "offset": "\(offset)"]
        if ownedOnly { q["owned"] = "true" }
        guard let r: [Card] = try? await API.shared.get("cards", query: q.filter { !$0.value.isEmpty }) else { return }
        cards = offset == 0 ? r : cards + r
        more = r.count == 60
        dropSettledOverrides()
    }

    private func dropSettledOverrides() {
        ownedOverride = ownedOverride.filter { pendingAdjust[$0.key] != nil }
    }

    /// Updates the count immediately, then reconciles with the server's total once no taps are in flight.
    private func adjust(_ card: Card, by delta: Int) {
        let next = (ownedOverride[card.id] ?? card.owned) + delta
        guard next >= 0 else { return }
        ownedOverride[card.id] = next
        pendingAdjust[card.id, default: 0] += 1
        adjustError = nil
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        Task {
            var updated: Card?
            do {
                updated = try await API.shared.post("cards/\(card.id)/adjust", ["delta": delta])
            } catch {
                ownedOverride[card.id] = (ownedOverride[card.id] ?? card.owned) - delta
                if !(error is CancellationError) {
                    adjustError = error.localizedDescription
                    UINotificationFeedbackGenerator().notificationOccurred(.error)
                }
            }
            let pending = (pendingAdjust[card.id] ?? 1) - 1
            pendingAdjust[card.id] = pending > 0 ? pending : nil
            guard pending <= 0 else { return }
            if let updated, let i = cards.firstIndex(where: { $0.id == updated.id }) {
                cards[i] = updated
                ownedOverride[card.id] = nil
            } else if let updated {
                ownedOverride[card.id] = updated.owned
            }
        }
    }
}

/// One-tap collection controls on a catalog tile: a lone + until you own the card, then [− n +].
private struct QuickAdjust: View {
    let card: Card
    let owned: Int
    let onAdjust: (Int) -> Void

    var body: some View {
        HStack(spacing: 0) {
            if owned > 0 {
                step(.remove, delta: -1, label: "Remove one \(card.name)", id: "card-remove-\(card.id)")
                Text("\(owned)")
                    .font(.system(size: 13, weight: .bold))
                    .monospacedDigit()
                    .foregroundStyle(Theme.accent)
                    .frame(minWidth: 16)
                    .contentTransition(.numericText(value: Double(owned)))
                    .accessibilityLabel("\(owned) owned")
                    .accessibilityIdentifier("card-owned-\(card.id)")
            }
            step(.add, delta: 1, label: "Add one \(card.name)", id: "card-add-\(card.id)")
        }
        .background(Color(hex: 0x161916).opacity(0.92), in: Capsule())
        .overlay(Capsule().strokeBorder(owned > 0 ? Theme.accentBorder.opacity(0.7) : Theme.line2))
        .shadow(color: .black.opacity(0.35), radius: 4, y: 2)
        // Pinned trailing so + stays under the finger as − and the count appear to its left.
        .frame(maxWidth: .infinity, alignment: .trailing)
        .animation(.snappy(duration: 0.2), value: owned)
    }

    private func step(_ icon: DeckIcon, delta: Int, label: String, id: String) -> some View {
        Button { onAdjust(delta) } label: {
            icon.image(size: 13)
                .frame(width: 34, height: 32)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Color(hex: 0xefdac8))
        .accessibilityLabel(label)
        .accessibilityIdentifier(id)
    }
}

struct CardsView: View {
    @AppStorage("defaultGame") private var defaultGameRaw = CardGame.riftbound.rawValue
    @State private var game = CardGame.riftbound
    @State private var appliedDefault = false
    @State private var open: Card?
    @State private var refresh = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                UtilityHeader(
                    kicker: "CATALOG · \(game.title.uppercased())",
                    title: "Cards",
                    subtitle: "Every \(game.title) printing. Tap a card to inspect it, or use + and − to update your collection."
                )
                GamePicker(game: $game)
                CardSearch(refresh: refresh, game: game) { open = $0 }.id(game)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
        }
        .scrollDismissesKeyboard(.interactively)
        .page()
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            if !appliedDefault {
                appliedDefault = true
                if let g = CardGame(rawValue: defaultGameRaw) { game = g }
            }
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                NavigationLink { GuideView() } label: {
                    DeckLabel(title: "Guide", icon: .riftbound, iconSize: 15, spacing: 4)
                        .font(.subheadline.weight(.medium))
                }
            }
        }
        .sheet(item: $open, onDismiss: { refresh += 1 }) { AddCardSheet(card: $0) }
    }
}

/// Spare binder copies other people on the server have, so a trade can replace a purchase. Hidden when nobody has one.
struct FriendsHaveSection: View {
    let card: Card
    @State private var have: [FriendHave] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if !have.isEmpty {
                SectionLabel(text: "Friends with spares").padding(.top, 4)
                ForEach(have, id: \.name) { f in
                    HStack {
                        Text(f.name).font(.subheadline).foregroundStyle(Theme.text)
                        Spacer()
                        Text("\(f.qty) spare").font(.subheadline).foregroundStyle(Theme.muted).monospacedDigit()
                    }
                    .padding(.vertical, 8)
                    .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                    .accessibilityElement(children: .combine)
                }
            }
        }
        .task(id: card.id) {
            have = []
            have = (try? await API.shared.get("cards/\(card.id)/friends")) ?? []
        }
    }
}

/// Card Detail screen matching `ios-utility.png`: colored card-art glow, domain/color tags,
/// inline qty stepper + copper Add copies CTA, all Printings (selectable with Current badge),
/// Owners breakdown, and (when opened from Collection) Move / Notes / Remove actions.
struct AddCardSheet: View {
    let card: Card
    /// Non-empty when opened from Collection so Move / Notes / Remove actions remain directly accessible.
    var managedCopies: [Copy] = []
    var onMutate: (() -> Void)? = nil

    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @Environment(\.dismiss) private var dismiss

    @State private var activeCard: Card
    @State private var printings: [Card] = []
    @State private var qty = 1
    @State private var deck = ""
    @State private var finish = "normal"
    @State private var added: String?
    @State private var owned = 0
    @State private var ownerCopies: [Copy] = []
    @State private var error: String?

    // Copy management state (when opened from Collection)
    @State private var liveManagedCopies: [Copy]
    @State private var selectedCopyId = ""
    @State private var moveDeck = ""
    @State private var moveQty = 1
    @State private var copyNotes = ""
    @State private var manageError: String?

    init(card: Card, managedCopies: [Copy] = [], onMutate: (() -> Void)? = nil) {
        self.card = card
        self.managedCopies = managedCopies
        self.onMutate = onMutate
        _activeCard = State(initialValue: card)
        _finish = State(initialValue: managedCopies.first?.finish ?? card.finishes.first ?? "normal")
        _owned = State(initialValue: card.owned)
        _liveManagedCopies = State(initialValue: managedCopies)
        _selectedCopyId = State(initialValue: managedCopies.first?.id ?? "")
        _moveDeck = State(initialValue: managedCopies.first?.deckId ?? "")
        _copyNotes = State(initialValue: managedCopies.first?.notes ?? "")
    }

    private var activeCopy: Copy? {
        liveManagedCopies.first { $0.id == selectedCopyId } ?? liveManagedCopies.first
    }

    private var isFromCollection: Bool { !managedCopies.isEmpty }

    private var displayedPrintings: [Card] {
        if printings.isEmpty { return [activeCard] }
        return printings
    }

    private var kickerText: String {
        var parts = ["\(activeCard.setName.uppercased()) #\(activeCard.collectorNumber)"]
        if activeCard.variant != "normal" && !activeCard.variant.isEmpty {
            parts.append(activeCard.variant.uppercased())
        }
        return parts.joined(separator: " · ")
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    UtilityHeader(kicker: kickerText, title: activeCard.name)

                    // Colored card-art glow (exclusive to Card detail)
                    CardArtGlowStage(card: activeCard)

                    // Domain / color tags + card type
                    HStack(alignment: .center, spacing: 6) {
                        let activeDomains = activeCard.domains.filter { $0 != "Colorless" }
                        if !activeDomains.isEmpty {
                            FlowLayout(spacing: 6) {
                                ForEach(activeDomains, id: \.self) { DomainTag(name: $0) }
                            }
                        }
                        Spacer(minLength: 4)
                        Text(([activeCard.supertype, activeCard.type].compactMap { $0 }.filter { !$0.isEmpty }).joined(separator: " "))
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Theme.muted)
                    }

                    // Inline quantity stepper + Copper Add copies CTA
                    HStack(spacing: 8) {
                        InlineStepper(
                            value: qty,
                            minValue: 1,
                            maxValue: 99,
                            decrementLabel: "Decrease copies to add",
                            incrementLabel: "Increase copies to add"
                        ) { delta in
                            qty = max(1, min(99, qty + delta))
                        }

                        Button { Task { await add() } } label: {
                            DeckLabel(title: "Add copies", icon: .add, iconSize: 15, spacing: 6)
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(PrimaryButtonStyle())
                        .accessibilityIdentifier("add-copies-button")
                    }

                    if let added {
                        Text(added)
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Theme.kicker)
                    }
                    ErrorText(error: error)

                    // Finish & Deck options for adding new copies
                    VStack(spacing: 0) {
                        if activeCard.finishes.count > 1 {
                            HStack {
                                Text("Finish").font(.subheadline).foregroundStyle(Theme.muted)
                                Spacer()
                                Menu {
                                    Picker("Finish", selection: $finish) {
                                        ForEach(activeCard.finishes, id: \.self) { Text($0.capitalized).tag($0) }
                                    }
                                } label: {
                                    HStack(spacing: 4) {
                                        Text(finish.capitalized).foregroundStyle(Theme.text)
                                        Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
                                    }
                                    .font(.subheadline.weight(.medium))
                                }
                                .accessibilityIdentifier("add-finish-picker")
                            }
                            .padding(.vertical, 10)
                            .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                        } else if let onlyFinish = activeCard.finishes.first {
                            HStack {
                                Text("Finish").font(.subheadline).foregroundStyle(Theme.muted)
                                Spacer()
                                Text(onlyFinish.capitalized).font(.subheadline).foregroundStyle(Theme.text)
                            }
                            .padding(.vertical, 10)
                            .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                        }

                        HStack {
                            Text("Deck").font(.subheadline).foregroundStyle(Theme.muted)
                            Spacer()
                            Menu {
                                Picker("Deck", selection: $deck) {
                                    Text("Binder (no deck)").tag("")
                                    ForEach(household.decks(for: activeCard.game).filter { $0.status == .built && $0.ownerId != nil }) {
                                        Text($0.name).tag($0.id)
                                    }
                                }
                            } label: {
                                HStack(spacing: 4) {
                                    Text(deck.isEmpty
                                         ? "Binder (no deck)"
                                         : (household.decks(for: activeCard.game).first { $0.id == deck }?.name ?? "Deck"))
                                        .foregroundStyle(Theme.text)
                                    Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
                                }
                                .font(.subheadline.weight(.medium))
                            }
                        }
                        .padding(.vertical, 10)
                        .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                    }

                    // Move / Notes / Remove controls when opened from Collection
                    if let copy = activeCopy, activeCard.id == card.id {
                        collectionManageSection(copy)
                    }

                    // Printings section (all printings of this card; active printing marked Current)
                    VStack(alignment: .leading, spacing: 4) {
                        SectionLabel(text: "Printings", count: displayedPrintings.count > 1 ? displayedPrintings.count : nil)
                            .padding(.top, 4)
                        ForEach(displayedPrintings) { printing in
                            let isCurrent = printing.id == activeCard.id
                            let rowFinish = isCurrent ? finish : (printing.finishes.first ?? "normal")
                            Button {
                                guard !isCurrent else { return }
                                selectPrinting(printing)
                            } label: {
                                HStack(spacing: 8) {
                                    Text("\(printing.setName) #\(printing.collectorNumber)")
                                        .font(.subheadline.weight(isCurrent ? .semibold : .regular))
                                        .foregroundStyle(Theme.text)
                                        .lineLimit(1)
                                    if isCurrent {
                                        Text("Current")
                                            .font(.system(size: 10, weight: .semibold))
                                            .foregroundStyle(Theme.accent)
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(Theme.accent.opacity(0.14), in: RoundedRectangle(cornerRadius: 4))
                                            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.accent.opacity(0.35)))
                                    }
                                    Spacer(minLength: 4)
                                    Text("\(rowFinish.capitalized) · \(money(printing.price(for: rowFinish)))")
                                        .font(.subheadline)
                                        .foregroundStyle(Theme.muted)
                                        .monospacedDigit()
                                }
                                .padding(.vertical, 8)
                                .contentShape(Rectangle())
                                .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                            }
                            .buttonStyle(.plain)
                            .accessibilityIdentifier("printing-row-\(printing.id)")
                        }
                    }

                    // Owners section
                    VStack(alignment: .leading, spacing: 4) {
                        SectionLabel(text: "Owners")
                            .padding(.top, 4)
                        if state.isHousehold && !household.people.isEmpty {
                            ForEach(household.people) { person in
                                let personCopies = ownerCopies.filter { $0.ownerId == person.id }
                                let count = personCopies.reduce(0) { $0 + $1.qty }
                                let finishes = Set(personCopies.map { $0.finish.capitalized }).sorted().joined(separator: ", ")
                                HStack {
                                    Text(finishes.isEmpty ? person.displayName : "\(person.displayName) · \(finishes)")
                                        .font(.subheadline)
                                        .foregroundStyle(Theme.text)
                                    Spacer()
                                    Text("\(count) owned")
                                        .font(.subheadline)
                                        .foregroundStyle(Theme.muted)
                                        .monospacedDigit()
                                }
                                .padding(.vertical, 8)
                                .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                            }
                            let unassignedCopies = ownerCopies.filter { $0.ownerId == nil }
                            if !unassignedCopies.isEmpty {
                                let count = unassignedCopies.reduce(0) { $0 + $1.qty }
                                let finishes = Set(unassignedCopies.map { $0.finish.capitalized }).sorted().joined(separator: ", ")
                                HStack {
                                    Text(finishes.isEmpty ? "Binder (unassigned)" : "Binder · \(finishes)")
                                        .font(.subheadline)
                                        .foregroundStyle(Theme.text)
                                    Spacer()
                                    Text("\(count) owned")
                                        .font(.subheadline)
                                        .foregroundStyle(Theme.muted)
                                        .monospacedDigit()
                                }
                                .padding(.vertical, 8)
                                .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                            }
                        } else {
                            HStack {
                                Text("In the collection")
                                    .font(.subheadline)
                                    .foregroundStyle(Theme.text)
                                Spacer()
                                Text("\(owned) owned")
                                    .font(.subheadline)
                                    .foregroundStyle(Theme.muted)
                                    .monospacedDigit()
                            }
                            .padding(.vertical, 8)
                            .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                        }
                    }

                    FriendsHaveSection(card: activeCard)

                    // Card text & details
                    if !activeCard.readableText.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            SectionLabel(text: "Card text")
                                .padding(.top, 4)
                            CardText(text: activeCard.readableText)
                                .font(.subheadline)
                                .foregroundStyle(Theme.text)
                        }
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
            }
            .page()
            .navigationTitle("")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(isFromCollection ? "Close" : "Done") { dismiss() }
                }
            }
            .task { await loadPrintings() }
            .task(id: activeCard.id) { await loadOwnerCopies() }
        }
    }

    @ViewBuilder
    private func collectionManageSection(_ copy: Copy) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "Move & manage")
                .padding(.top, 4)

            if liveManagedCopies.count > 1 {
                HStack {
                    Text("Stack").font(.subheadline).foregroundStyle(Theme.muted)
                    Spacer()
                    Menu {
                        ForEach(liveManagedCopies) { stack in
                            Button("\(stack.deckName ?? "Binder") · \(stack.qty)×") {
                                selectedCopyId = stack.id
                                moveDeck = stack.deckId ?? ""
                                moveQty = 1
                                copyNotes = stack.notes
                            }
                        }
                    } label: {
                        HStack(spacing: 4) {
                            Text("\(copy.deckName ?? "Binder") · \(copy.qty)×").foregroundStyle(Theme.text)
                            Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
                        }
                        .font(.subheadline.weight(.medium))
                    }
                }
            }

            HStack(spacing: 6) {
                Text("\(copy.qty)×").font(.subheadline.weight(.semibold)).monospacedDigit()
                if state.isHousehold {
                    Text(copy.ownerName ?? "Unassigned").font(.subheadline).foregroundStyle(Theme.muted)
                }
                Text(copy.deckName.map { "in \($0)" } ?? "in the binder")
                    .font(.subheadline)
                    .foregroundStyle(Theme.kicker)
            }

            HStack {
                Text("Location").font(.subheadline).foregroundStyle(Theme.muted)
                Spacer()
                Menu {
                    Picker("Move to", selection: $moveDeck) {
                        Text("Binder (unassigned)").tag("")
                        ForEach(household.decks(for: copy.card.game).filter { $0.status == .built && $0.ownerId != nil }) {
                            Text($0.name).tag($0.id)
                        }
                    }
                } label: {
                    HStack(spacing: 4) {
                        Text(moveDeck.isEmpty
                             ? "Binder (unassigned)"
                             : (household.decks(for: copy.card.game).first { $0.id == moveDeck }?.name ?? "Deck"))
                            .foregroundStyle(Theme.text)
                        Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
                    }
                    .font(.subheadline.weight(.medium))
                }
                .accessibilityIdentifier("move-deck-picker")
            }

            if copy.qty > 1 {
                HStack {
                    Text("How many").font(.subheadline).foregroundStyle(Theme.muted)
                    Spacer()
                    InlineStepper(value: moveQty, minValue: 1, maxValue: copy.qty) { delta in
                        moveQty = max(1, min(copy.qty, moveQty + delta))
                    }
                }
            }

            Button("Move") { Task { await move(copy) } }
                .buttonStyle(PillButtonStyle())
                .frame(maxWidth: .infinity)

            HStack(spacing: 8) {
                TextField("Condition, foil, binder page…", text: $copyNotes)
                    .font(.subheadline)
                    .padding(.horizontal, 10)
                    .frame(minHeight: 36)
                    .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 7))
                    .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.inputBorder))
                Button("Save notes") { Task { await saveNotes(copy) } }
                    .buttonStyle(PillButtonStyle())
            }

            ErrorText(error: manageError)

            HStack(spacing: 8) {
                Button("Remove 1 from collection", role: .destructive) { Task { await remove(copy, qty: 1) } }
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.bad)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .background(Theme.bad.opacity(0.1), in: RoundedRectangle(cornerRadius: 7))
                    .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.bad.opacity(0.3)))
                if copy.qty > 1 {
                    Button("Remove all \(copy.qty)", role: .destructive) { Task { await remove(copy, qty: nil) } }
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Theme.bad)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(Theme.bad.opacity(0.1), in: RoundedRectangle(cornerRadius: 7))
                        .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.bad.opacity(0.3)))
                }
            }
        }
        .panel(radius: 10, padding: 12)
    }

    private func selectPrinting(_ printing: Card) {
        activeCard = printing
        owned = printing.owned
        if !printing.finishes.contains(finish) {
            finish = printing.finishes.first ?? "normal"
        }
        added = nil
        error = nil
    }

    private func loadPrintings() async {
        guard let results: [Card] = try? await API.shared.get(
            "cards",
            query: ["q": card.cleanName, "game": card.game, "limit": "60"]
        ) else { return }
        let matched = results.filter { $0.cleanName.caseInsensitiveCompare(card.cleanName) == .orderedSame }
        var seen = Set<String>()
        var combined: [Card] = []
        for item in [card] + matched where seen.insert(item.id).inserted {
            combined.append(item)
        }
        combined.sort { a, b in
            if a.setName != b.setName { return a.setName < b.setName }
            if let na = a.num, let nb = b.num, na != nb { return na < nb }
            return a.collectorNumber.localizedStandardCompare(b.collectorNumber) == .orderedAscending
        }
        printings = combined
    }

    private func loadOwnerCopies() async {
        guard let copies: [Copy] = try? await API.shared.get("copies", query: ["q": activeCard.cleanName, "game": activeCard.game]) else { return }
        ownerCopies = copies.filter { $0.card.id == activeCard.id }
        owned = ownerCopies.reduce(0) { $0 + $1.qty }
        if activeCard.id == card.id, !managedCopies.isEmpty {
            let allowedIds = Set(managedCopies.map(\.id))
            let refreshed = ownerCopies.filter { allowedIds.contains($0.id) }
            if !refreshed.isEmpty {
                liveManagedCopies = refreshed
            }
        }
    }

    private func add() async {
        do {
            let _: Copy = try await API.shared.post("copies", CopyIn(cardId: activeCard.id, finish: finish,
                                                                    deckId: deck.isEmpty ? nil : deck, qty: qty))
            owned += qty
            added = "Added \(qty) \(qty == 1 ? "copy" : "copies") to the collection."
            onMutate?()
            await loadOwnerCopies()
        } catch { self.error = error.localizedDescription }
    }

    private func move(_ copy: Copy) async {
        do {
            let _: Copy = try await API.shared.post(
                "copies/\(copy.id)/move",
                MoveIn(qty: moveQty, deckId: moveDeck.isEmpty ? nil : moveDeck, toBinder: moveDeck.isEmpty)
            )
            onMutate?()
            dismiss()
        } catch { manageError = error.localizedDescription }
    }

    private func saveNotes(_ copy: Copy) async {
        do {
            let _: Copy = try await API.shared.patch("copies/\(copy.id)", ["notes": copyNotes])
            onMutate?()
            dismiss()
        } catch { manageError = error.localizedDescription }
    }

    private func remove(_ copy: Copy, qty: Int?) async {
        do {
            try await API.shared.delete("copies/\(copy.id)", query: qty.map { ["qty": "\($0)"] } ?? [:])
            onMutate?()
            dismiss()
        } catch { manageError = error.localizedDescription }
    }
}

struct GamePicker: View {
    @Binding var game: CardGame

    var body: some View {
        HStack(spacing: 6) {
            ForEach(CardGame.allCases) { g in
                Button {
                    game = g
                } label: {
                    DeckLabel(title: g.title, icon: g == .riftbound ? .riftbound : .magic, iconSize: 14, spacing: 5)
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                        .foregroundStyle(game == g ? Theme.accentInk : Theme.muted)
                        .background(game == g ? Theme.accent : Theme.surface2, in: RoundedRectangle(cornerRadius: 7))
                        .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(game == g ? Theme.accentBorder : Theme.line))
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(game == g ? .isSelected : [])
            }
        }
    }
}
