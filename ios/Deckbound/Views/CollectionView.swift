import SwiftUI

enum CollectionDensity: String, CaseIterable {
    case list, grid
    var title: String { self == .list ? "List" : "Grid" }
}

/// Groups physical stacks of the same printing + finish into a single Collection row/tile
/// so incrementing a full sleeved stack reflects cleanly on the tapped row rather than
/// spawning a separate Unassigned row.
struct CollectionEntry: Identifiable {
    let id: String
    let card: Card
    let finish: String
    let copies: [Copy]

    var qty: Int { copies.reduce(0) { $0 + $1.qty } }
    var primaryCopy: Copy { copies[0] }
    var primaryDeckName: String? { copies.compactMap(\.deckName).first }
}

struct CollectionView: View {
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @AppStorage("defaultGame") private var defaultGameRaw = CardGame.riftbound.rawValue
    @AppStorage("defaultCollectionView") private var defaultViewRaw = CollectionDensity.list.rawValue
    @AppStorage("showOtherOwners") private var showOtherOwners = true

    @State private var game = CardGame.riftbound
    @State private var density = CollectionDensity.list
    @State private var appliedDefaults = false
    @State private var owner = ""
    @State private var deck = ""
    @State private var colorFilter = ""
    @State private var finishFilter = ""
    @State private var search = ""
    @State private var sort = "catalog"
    @State private var copies: [Copy] = []
    @State private var summary: [Summary] = []
    @State private var open: CollectionEntry?
    @State private var scanning = false
    @State private var error: String?
    @State private var busyEntryIds: Set<String> = []
    @FocusState private var searching: Bool

    private var colorChoices: [String] {
        game == .riftbound ? Theme.riftboundDomains : Theme.magicColors
    }

    private var finishChoices: [(String, String)] {
        if game == .magic {
            return [("", "All finishes"), ("normal", "Normal"), ("foil", "Foil"), ("etched", "Etched")]
        }
        return [("", "All finishes"), ("normal", "Normal"), ("foil", "Foil")]
    }

    private var filteredCopies: [Copy] {
        copies.filter { copy in
            if state.isHousehold, !showOtherOwners, let meId = state.user?.userId ?? state.user?.id {
                if let copyOwner = copy.ownerId, copyOwner != meId { return false }
            }
            if !colorFilter.isEmpty {
                if !copy.card.domains.contains(where: { $0.caseInsensitiveCompare(colorFilter) == .orderedSame }) {
                    return false
                }
            }
            if !finishFilter.isEmpty {
                if copy.finish.caseInsensitiveCompare(finishFilter) != .orderedSame {
                    return false
                }
            }
            return true
        }
    }

    private var groupedEntries: [CollectionEntry] {
        var order: [String] = []
        var buckets: [String: [Copy]] = [:]
        for c in filteredCopies {
            let key = "\(c.card.id)|\(c.finish.lowercased())"
            if buckets[key] == nil { order.append(key) }
            buckets[key, default: []].append(c)
        }
        return order.compactMap { key in
            guard let group = buckets[key], let first = group.first else { return nil }
            return CollectionEntry(id: key, card: first.card, finish: first.finish, copies: group)
        }
    }

    private var uniquePrintingCount: Int {
        Set(filteredCopies.map(\.card.id)).count
    }

    private var hasActiveFilters: Bool {
        !owner.isEmpty || !deck.isEmpty || !colorFilter.isEmpty || !finishFilter.isEmpty || !search.isEmpty
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                UtilityHeader(
                    kicker: density == .list ? "LIST VIEW" : "GRID VIEW",
                    title: state.isHousehold ? "Collection" : "My collection"
                )

                // Search + Copper Scan button (Riftbound scanner only)
                HStack(spacing: 8) {
                    SearchPill(prompt: "Search collection", text: $search, focus: $searching)
                    if game == .riftbound {
                        Button {
                            searching = false
                            scanning = true
                        } label: {
                            DeckLabel(title: "Scan", icon: .scan, iconSize: 16, spacing: 5)
                                .frame(minHeight: 20)
                        }
                        .buttonStyle(PrimaryButtonStyle())
                        .accessibilityIdentifier("collection-scan-button")
                    }
                }

                // 4 compact filter dropdowns with custom filter glyph: Game / Color / Owner / Finish
                HStack(spacing: 6) {
                    DeckIcon.filter.image(size: 13)
                        .foregroundStyle(hasActiveFilters ? Theme.accent : Theme.muted)
                        .accessibilityHidden(true)
                    FilterMenu(
                        label: "Game",
                        selection: Binding(
                            get: { game.rawValue },
                            set: { raw in
                                if let next = CardGame(rawValue: raw), next != game {
                                    game = next
                                    deck = ""
                                    colorFilter = ""
                                    finishFilter = ""
                                }
                            }
                        ),
                        options: CardGame.allCases.map { ($0.rawValue, $0.title) }
                    )
                    .accessibilityIdentifier("collection-game-filter")

                    FilterMenu(
                        label: "Color",
                        selection: $colorFilter,
                        options: [("", game == .riftbound ? "All domains" : "All colors")] + colorChoices.map { ($0, $0) }
                    )
                    .accessibilityIdentifier("collection-color-filter")

                    if state.isHousehold && showOtherOwners {
                        FilterMenu(
                            label: "Owner",
                            selection: $owner,
                            options: [("", "Everyone")] + household.people.map { ($0.id, $0.displayName) } + [("none", "Unassigned")]
                        )
                        .accessibilityIdentifier("collection-owner-filter")
                    }

                    FilterMenu(
                        label: "Finish",
                        selection: $finishFilter,
                        options: finishChoices
                    )
                    .accessibilityIdentifier("collection-finish-filter")
                }

                // Secondary Location + Sort bar
                HStack(spacing: 6) {
                    FilterMenu(
                        label: "Location",
                        selection: $deck,
                        options: [("", "Everywhere"), ("binder", "Binder only")] + household.decks(for: game.rawValue).map { ($0.id, $0.name) }
                    )
                    .accessibilityIdentifier("collection-location-filter")

                    FilterMenu(
                        label: "Sort",
                        selection: $sort,
                        options: [("catalog", "Catalog order"), ("newest", "Newest added"), ("price_desc", "Price: high to low"), ("price_asc", "Price: low to high")]
                    )
                    .accessibilityIdentifier("collection-sort-filter")
                }

                // Compact household/personal summary strip
                if !summary.isEmpty {
                    compactSummaryStrip
                }

                // Result count (unique printings) + List/Grid toggle
                HStack(alignment: .center) {
                    Text("\(uniquePrintingCount) \(uniquePrintingCount == 1 ? "printing" : "printings")")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(Theme.muted)
                        .monospacedDigit()
                        .accessibilityIdentifier("collection-printings-count")
                    Spacer()
                    densityToggle
                }
                .padding(.top, 2)
                .padding(.bottom, 4)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.line).frame(height: 1)
                }

                ErrorText(error: error)

                if groupedEntries.isEmpty && error == nil {
                    EmptyNote(text: copies.isEmpty
                              ? "No cards here yet. Open Cards or tap Scan to add copies."
                              : "No matching printings.")
                } else if density == .list {
                    listContent
                } else {
                    gridContent
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
        }
        .scrollDismissesKeyboard(.interactively)
        .page()
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            if !appliedDefaults {
                appliedDefaults = true
                if let g = CardGame(rawValue: defaultGameRaw) { game = g }
                if let d = CollectionDensity(rawValue: defaultViewRaw) { density = d }
            }
        }
        .onChange(of: showOtherOwners) { _, show in
            if !show, !owner.isEmpty { owner = "" }
        }
        .task(id: "\(game)|\(owner)|\(deck)|\(search)|\(sort)|\(showOtherOwners)") { await load() }
        .refreshable { await household.refresh(); await load() }
        .sheet(item: $open, onDismiss: { Task { await load() } }) { entry in
            AddCardSheet(card: entry.card, managedCopies: entry.copies) {
                Task { await load() }
            }
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { searching = false }
            }
        }
        .fullScreenCover(isPresented: $scanning, onDismiss: { Task { await load() } }) { ScanView() }
    }

    private var densityToggle: some View {
        HStack(spacing: 2) {
            ForEach(CollectionDensity.allCases, id: \.self) { mode in
                Button {
                    density = mode
                } label: {
                    Text(mode.title)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(density == mode ? Color.white : Theme.muted)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(density == mode ? Theme.surface3 : Color.clear, in: RoundedRectangle(cornerRadius: 5))
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(density == mode ? .isSelected : [])
                .accessibilityIdentifier("collection-density-\(mode.rawValue)")
            }
        }
        .padding(2)
        .background(Theme.bgDark, in: RoundedRectangle(cornerRadius: 7))
        .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.line))
    }

    private var listContent: some View {
        LazyVStack(spacing: 0) {
            ForEach(groupedEntries) { entry in
                HStack(spacing: 10) {
                    Button {
                        searching = false
                        open = entry
                    } label: {
                        HStack(spacing: 10) {
                            CardImage(card: entry.card, cornerRadius: 3)
                                .frame(width: 34, height: 48)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(entry.card.name)
                                    .font(.system(size: 14, weight: .semibold))
                                    .foregroundStyle(Theme.text)
                                    .lineLimit(1)
                                Text(listSubtitle(entry))
                                    .font(.caption)
                                    .foregroundStyle(Theme.muted)
                                    .lineLimit(1)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("collection-list-row-\(entry.primaryCopy.id)")

                    let targetStack = entry.copies.first(where: { $0.deckId == nil }) ?? entry.primaryCopy
                    InlineStepper(
                        value: entry.qty,
                        minValue: 0,
                        maxValue: entry.qty + max(0, 99 - targetStack.qty),
                        disabled: busyEntryIds.contains(entry.id),
                        decrementLabel: "Remove one \(entry.card.name)",
                        incrementLabel: "Add one \(entry.card.name)"
                    ) { delta in
                        Task { await adjustEntry(entry, delta: delta) }
                    }
                }
                .padding(.vertical, 8)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.line).frame(height: 1)
                }
            }
        }
        .accessibilityIdentifier("collection-list")
    }

    /// 3 equal-width flexible columns filling the full horizontal width cleanly with tight uniform spacing.
    private var gridContent: some View {
        LazyVGrid(columns: collectionGridColumns, spacing: 12) {
            ForEach(groupedEntries) { entry in
                Button {
                    searching = false
                    open = entry
                } label: {
                    VStack(alignment: .leading, spacing: 5) {
                        CardImage(card: entry.card, cornerRadius: 5)
                            .frame(maxWidth: .infinity)
                            .overlay(alignment: .topTrailing) {
                                Text("\(entry.qty)×")
                                    .font(.system(size: 11, weight: .semibold))
                                    .monospacedDigit()
                                    .foregroundStyle(Color(hex: 0xfff7e4))
                                    .padding(.horizontal, 5)
                                    .padding(.vertical, 2)
                                    .background(Color(hex: 0x161916).opacity(0.92), in: RoundedRectangle(cornerRadius: 4))
                                    .padding(4)
                            }

                        VStack(alignment: .leading, spacing: 2) {
                            Text(entry.card.name)
                                .font(.system(size: 12.5, weight: .semibold))
                                .foregroundStyle(Theme.text)
                                .lineLimit(1)
                            Text(gridSubtitle(entry))
                                .font(.system(size: 11))
                                .foregroundStyle(Theme.muted)
                                .lineLimit(1)
                            if let deckName = entry.primaryDeckName {
                                Text(deckName)
                                    .font(.system(size: 10.5, weight: .medium))
                                    .foregroundStyle(Theme.kicker)
                                    .lineLimit(1)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("collection-grid-tile-\(entry.primaryCopy.id)")
            }
        }
        .accessibilityIdentifier("collection-grid")
    }

    private var compactSummaryStrip: some View {
        let meId = state.user?.userId ?? state.user?.id
        let visibleSummary: [Summary] = {
            if state.isHousehold && !showOtherOwners, let meId {
                return summary.filter { $0.ownerId == meId || $0.ownerId == nil }
            }
            return summary
        }()
        let total = visibleSummary.reduce((cards: 0, value: 0.0)) { ($0.cards + $1.cards, $0.value + $1.value) }
        return HStack(spacing: 12) {
            if !state.isHousehold || !showOtherOwners {
                if let meRow = visibleSummary.first(where: { $0.ownerId == meId }) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(meRow.ownerName)
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(Theme.muted)
                        Text("\(total.cards)")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(Theme.text)
                            .monospacedDigit()
                    }
                } else {
                    Text("\(total.cards) cards")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Theme.text)
                        .monospacedDigit()
                }
                Spacer()
                Text(money(total.value))
                    .font(.caption.weight(.bold))
                    .foregroundStyle(Theme.accent)
                    .monospacedDigit()
            } else {
                ForEach(visibleSummary.prefix(3)) { s in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(s.ownerName)
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(Theme.muted)
                            .lineLimit(1)
                        Text("\(s.cards)")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(Theme.text)
                            .monospacedDigit()
                    }
                }
                Spacer(minLength: 4)
                VStack(alignment: .trailing, spacing: 1) {
                    Text("Together")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(Theme.muted)
                    Text(money(total.value))
                        .font(.caption.weight(.bold))
                        .foregroundStyle(Theme.accent)
                        .monospacedDigit()
                }
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(Theme.bgDark.opacity(0.65), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("collection-summary-strip")
    }

    private func finishLabel(_ finish: String) -> String {
        finish.isEmpty ? "Normal" : finish.capitalized
    }

    private func ownerSummary(_ entry: CollectionEntry) -> String {
        let named = entry.copies.compactMap(\.ownerName)
        var unique: [String] = []
        for n in named where !unique.contains(n) { unique.append(n) }
        if unique.isEmpty { return "Unassigned" }
        return unique.joined(separator: ", ")
    }

    private func listSubtitle(_ entry: CollectionEntry) -> String {
        var parts: [String] = []
        if state.isHousehold {
            parts.append(ownerSummary(entry))
        }
        parts.append(finishLabel(entry.finish))
        let decks = entry.copies.compactMap(\.deckName)
        let binderQty = entry.copies.filter { $0.deckId == nil }.reduce(0) { $0 + $1.qty }
        if let firstDeck = decks.first {
            if binderQty > 0 {
                parts.append("\(firstDeck) (+\(binderQty) binder)")
            } else {
                parts.append(firstDeck)
            }
        }
        return parts.joined(separator: " · ")
    }

    private func gridSubtitle(_ entry: CollectionEntry) -> String {
        if state.isHousehold {
            return "\(ownerSummary(entry)) · \(finishLabel(entry.finish))"
        }
        return finishLabel(entry.finish)
    }

    private func adjustEntry(_ entry: CollectionEntry, delta: Int) async {
        guard !busyEntryIds.contains(entry.id) else { return }
        busyEntryIds.insert(entry.id)
        defer { busyEntryIds.remove(entry.id) }
        do {
            if delta > 0 {
                // Prefer incrementing an existing binder stack if one already exists in this group,
                // otherwise patch the primary stack in place.
                let target = entry.copies.first(where: { $0.deckId == nil }) ?? entry.primaryCopy
                let nextQty = min(99, target.qty + delta)
                guard nextQty > target.qty else { return }
                let _: Copy = try await API.shared.patch("copies/\(target.id)", ["qty": nextQty])
            } else if delta < 0 {
                // Prefer decrementing binder copies before disturbing sleeved deck copies.
                let target = entry.copies.first(where: { $0.deckId == nil }) ?? entry.primaryCopy
                try await API.shared.delete("copies/\(target.id)", query: ["qty": "\(-delta)"])
            }
            await load()
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func load() async {
        let selectedGame = game
        var q = ["q": search, "game": selectedGame.rawValue, "sort": sort]
        if state.isHousehold, showOtherOwners, !owner.isEmpty { q["owner_id"] = owner }
        if deck == "binder" { q["unassigned"] = "true" } else if !deck.isEmpty { q["deck_id"] = deck }
        do {
            let results: [Copy] = try await API.shared.get("copies", query: q)
            let totals: [Summary] = try await API.shared.get("collection/summary", query: ["game": selectedGame.rawValue])
            guard selectedGame == game else { return }
            copies = results
            summary = totals
            error = nil
        } catch is CancellationError {
        } catch {
            guard selectedGame == game else { return }
            self.error = error.localizedDescription
        }
    }
}
