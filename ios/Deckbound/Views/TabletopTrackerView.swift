import SwiftUI
import UIKit

enum TrackerPreset: String, CaseIterable, Identifiable {
    case riftbound
    case commander
    case magic60

    var id: String { rawValue }

    var title: String {
        switch self {
        case .riftbound: "Riftbound"
        case .commander: "Commander"
        case .magic60: "Magic 60"
        }
    }

    var game: String {
        self == .riftbound ? CardGame.riftbound.rawValue : CardGame.magic.rawValue
    }

    var format: String {
        switch self {
        case .riftbound: "standard"
        case .commander: "commander"
        case .magic60: "constructed"
        }
    }

    var startingScore: Int {
        switch self {
        case .riftbound: 0
        case .commander: 40
        case .magic60: 20
        }
    }

    var defaultTarget: Int {
        switch self {
        case .riftbound: 8
        case .commander: 40
        case .magic60: 20
        }
    }

    var secondaryLabel: String {
        switch self {
        case .riftbound: "XP"
        case .commander: "CMD"
        case .magic60: "PSN"
        }
    }

    var higherWins: Bool { true }
}

private func formatClock(_ seconds: Int) -> String {
    let clamped = max(0, seconds)
    let hours = clamped / 3600
    let mins = (clamped % 3600) / 60
    let secs = clamped % 60
    if hours > 0 {
        return String(format: "%d:%02d:%02d", hours, mins, secs)
    }
    return String(format: "%02d:%02d", mins, secs)
}

private func shortMatchDate(_ iso: String) -> String {
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let date = f.date(from: iso) ?? ISO8601DateFormatter().date(from: iso)
    guard let date else { return String(iso.prefix(10)) }
    let out = DateFormatter()
    out.dateStyle = .medium
    out.timeStyle = .short
    return out.string(from: date)
}

/// Portrait hub in the Tracker tab: configure seats/legends, launch the full-screen landscape
/// tabletop counter, and browse saved match history from Deckbound's backend.
struct TrackerHubView: View {
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household

    @State private var preset: TrackerPreset = .riftbound
    @State private var playerCount: Int = 4
    @State private var targetScore: Int = 8
    @State private var seats: [MatchPlayer] = []
    @State private var editingSeat: Int? = nil
    @State private var showSession = false

    @State private var legends: [Card] = []
    @State private var matches: [TabletopMatch] = []
    @State private var loadingMatches = false
    @State private var historyFilter: String = "all"
    @State private var errorMessage: String? = nil

    private var activeSeats: [MatchPlayer] {
        Array(seats.prefix(playerCount))
    }

    private var filteredMatches: [TabletopMatch] {
        historyFilter == "all" ? matches : matches.filter { $0.game == historyFilter }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                UtilityHeader(
                    kicker: "Tabletop Companion",
                    title: "Tracker",
                    subtitle: "Landscape 2–4 player counter with legend art, toss, timer & match log"
                )

                setupCard
                seatsCard
                launchButton
                historySection
            }
            .padding(.horizontal, 16)
            .padding(.top, 12)
            .padding(.bottom, 32)
        }
        .page()
        .navigationBarTitleDisplayMode(.inline)
        .task {
            seedSeatsIfNeeded()
            async let l: () = loadLegends()
            async let m: () = loadMatches()
            _ = await (l, m)
        }
        .onChange(of: household.people) { _, _ in
            seedSeatsIfNeeded()
        }
        .onChange(of: preset) { _, next in
            targetScore = next.defaultTarget
            resetScoresToPreset(next)
        }
        .sheet(item: Binding(
            get: { editingSeat.map(SeatSelection.init) },
            set: { editingSeat = $0?.seat }
        )) { sel in
            if seats.indices.contains(sel.seat) {
                SeatConfigSheet(
                    seat: $seats[sel.seat],
                    preset: preset,
                    people: household.people,
                    decks: household.decks(for: preset.game),
                    legends: legends
                )
            }
        }
        .fullScreenCover(isPresented: $showSession) {
            TabletopSessionView(
                preset: $preset,
                playerCount: $playerCount,
                targetScore: $targetScore,
                seats: $seats,
                people: household.people,
                decks: household.decks(for: preset.game),
                legends: legends,
                onSavedMatch: { saved in
                    matches.insert(saved, at: 0)
                }
            )
        }
    }

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("SESSION SETUP")
                .font(Theme.kickerFont(10))
                .tracking(0.8)
                .foregroundStyle(Theme.kicker)

            HStack(spacing: 8) {
                ForEach(TrackerPreset.allCases) { item in
                    Button {
                        preset = item
                    } label: {
                        Text(item.title)
                            .font(.subheadline.weight(.semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 9)
                            .background(
                                preset == item ? Theme.accent.opacity(0.22) : Theme.buttonSurface,
                                in: RoundedRectangle(cornerRadius: 9)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 9)
                                    .strokeBorder(preset == item ? Theme.accent : Theme.line)
                            )
                            .foregroundStyle(preset == item ? Theme.accent2 : Theme.text)
                    }
                    .buttonStyle(.plain)
                }
            }

            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("PLAYERS")
                        .font(Theme.kickerFont(10))
                        .foregroundStyle(Theme.muted)
                    HStack(spacing: 6) {
                        ForEach([2, 3, 4], id: \.self) { count in
                            Button {
                                playerCount = count
                                ensureSeatCount(count)
                            } label: {
                                Text("\(count)P")
                                    .font(.subheadline.weight(.semibold))
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 7)
                                    .background(
                                        playerCount == count ? Theme.accent.opacity(0.22) : Theme.buttonSurface,
                                        in: RoundedRectangle(cornerRadius: 8)
                                    )
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 8)
                                            .strokeBorder(playerCount == count ? Theme.accent : Theme.line)
                                    )
                                    .foregroundStyle(playerCount == count ? Theme.accent2 : Theme.text)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                VStack(alignment: .leading, spacing: 6) {
                    Text(preset == .riftbound ? "WIN POINTS" : "START LIFE")
                        .font(Theme.kickerFont(10))
                        .foregroundStyle(Theme.muted)
                    HStack(spacing: 8) {
                        Button {
                            targetScore = max(1, targetScore - 1)
                            if preset != .riftbound { resetScoresToPreset(preset, overrideStart: targetScore) }
                        } label: {
                            Image(systemName: "minus")
                                .font(.caption.weight(.bold))
                                .frame(width: 30, height: 32)
                                .background(Theme.buttonSurface, in: RoundedRectangle(cornerRadius: 8))
                                .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line))
                        }
                        .buttonStyle(.plain)

                        Text("\(targetScore)")
                            .font(.headline.monospacedDigit())
                            .frame(minWidth: 28)

                        Button {
                            targetScore = min(100, targetScore + 1)
                            if preset != .riftbound { resetScoresToPreset(preset, overrideStart: targetScore) }
                        } label: {
                            Image(systemName: "plus")
                                .font(.caption.weight(.bold))
                                .frame(width: 30, height: 32)
                                .background(Theme.buttonSurface, in: RoundedRectangle(cornerRadius: 8))
                                .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.line))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .panel()
    }

    private var seatsCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("SEATS & LEGENDS")
                    .font(Theme.kickerFont(10))
                    .tracking(0.8)
                    .foregroundStyle(Theme.kicker)
                Spacer()
                Text("Tap a seat to customize")
                    .font(.caption)
                    .foregroundStyle(Theme.faint)
            }

            LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                ForEach(activeSeats) { seat in
                    Button {
                        editingSeat = seat.seat
                    } label: {
                        SeatPreviewTile(seat: seat)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .panel()
    }

    private var launchButton: some View {
        Button {
            resetScoresToPreset(preset, overrideStart: preset == .riftbound ? 0 : targetScore)
            showSession = true
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "rectangle.split.2x2.fill")
                    .font(.headline)
                Text("Start Tabletop Session")
                    .font(.headline.weight(.semibold))
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 14)
            .background(Theme.copper, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Theme.accentBorder.opacity(0.6)))
            .foregroundStyle(Theme.accentInk)
        }
        .buttonStyle(.plain)
    }

    private var historySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("SESSION HISTORY")
                    .font(Theme.kickerFont(10))
                    .tracking(0.8)
                    .foregroundStyle(Theme.kicker)
                Spacer()
                Menu {
                    Button("All Games") { historyFilter = "all" }
                    Button("Riftbound") { historyFilter = CardGame.riftbound.rawValue }
                    Button("Magic") { historyFilter = CardGame.magic.rawValue }
                } label: {
                    HStack(spacing: 4) {
                        Text(historyFilter == "all" ? "All" : historyFilter.capitalized)
                            .font(.caption.weight(.semibold))
                        Image(systemName: "chevron.down")
                            .font(.caption2)
                    }
                    .foregroundStyle(Theme.accent)
                }
            }

            if let errorMessage {
                Text(errorMessage)
                    .font(.caption)
                    .foregroundStyle(Theme.warn)
            }

            if loadingMatches && matches.isEmpty {
                ProgressView()
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 20)
            } else if filteredMatches.isEmpty {
                VStack(spacing: 6) {
                    Text("No tabletop sessions logged yet")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.muted)
                    Text("Start a session above and tap Finish & Save to track wins, legends, and match times.")
                        .font(.caption)
                        .foregroundStyle(Theme.faint)
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 20)
                .panel()
            } else {
                ForEach(filteredMatches) { match in
                    MatchHistoryCard(match: match) {
                        Task { await deleteMatch(match) }
                    }
                }
            }
        }
    }

    private func seedSeatsIfNeeded() {
        guard seats.isEmpty else { return }
        let names = household.people.map(\.displayName)
        let ids = household.people.map(\.id)
        let defaults = ["Player 1", "Player 2", "Player 3", "Player 4"]
        seats = (0..<4).map { idx in
            let name = idx < names.count ? names[idx] : defaults[idx]
            let uid = idx < ids.count ? ids[idx] : nil
            return MatchPlayer(seat: idx, name: name, userId: uid, score: preset.startingScore)
        }
    }

    private func ensureSeatCount(_ count: Int) {
        while seats.count < count {
            let idx = seats.count
            seats.append(MatchPlayer(seat: idx, name: "Player \(idx + 1)", score: preset.startingScore))
        }
    }

    private func resetScoresToPreset(_ next: TrackerPreset, overrideStart: Int? = nil) {
        let start = overrideStart ?? next.startingScore
        for idx in seats.indices {
            seats[idx].score = start
            seats[idx].secondaryScore = 0
            seats[idx].isWinner = false
        }
    }

    private func loadLegends() async {
        let fetched: [Card]? = try? await API.shared.get(
            "cards",
            query: ["game": CardGame.riftbound.rawValue, "type": "Legend", "limit": "120"]
        )
        if let fetched {
            legends = fetched
        }
    }

    private func loadMatches() async {
        loadingMatches = true
        defer { loadingMatches = false }
        do {
            matches = try await API.shared.get("matches", query: ["limit": "50"])
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func deleteMatch(_ match: TabletopMatch) async {
        do {
            try await API.shared.delete("matches/\(match.id)")
            matches.removeAll { $0.id == match.id }
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

private struct SeatSelection: Identifiable {
    let seat: Int
    var id: Int { seat }
}

private struct SeatPreviewTile: View {
    let seat: MatchPlayer
    @State private var art: UIImage?

    private var accent: Color {
        Theme.glowColor(for: seat.domains)
    }

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            if let art {
                Image(uiImage: art)
                    .resizable()
                    .scaledToFill()
                    .frame(height: 82)
                    .clipped()
                    .overlay(
                        LinearGradient(
                            colors: [.black.opacity(0.15), .black.opacity(0.78)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .allowsHitTesting(false)
            } else {
                LinearGradient(
                    colors: [accent.opacity(0.28), Theme.bgDark.opacity(0.95)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                .frame(height: 82)
                .allowsHitTesting(false)
            }

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(seat.name)
                        .font(.subheadline.weight(.bold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    Spacer()
                    if !seat.domains.isEmpty {
                        DomainDots(domains: seat.domains)
                    }
                }
                Text(seat.legendName ?? seat.deckName ?? "Tap to pick Legend / Deck")
                    .font(.caption2)
                    .foregroundStyle(Color.white.opacity(0.78))
                    .lineLimit(1)
            }
            .padding(10)
        }
        .frame(height: 82)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .contentShape(RoundedRectangle(cornerRadius: 10))
        .overlay(
            RoundedRectangle(cornerRadius: 10)
                .strokeBorder(accent.opacity(seat.domains.isEmpty ? 0.25 : 0.6), lineWidth: 1.2)
        )
        .task(id: seat.legendImgUrl) {
            guard let url = seat.legendImageURL else {
                art = nil
                return
            }
            art = await CardImageLoader.shared.load(url)
        }
    }
}

private struct MatchHistoryCard: View {
    let match: TabletopMatch
    let onDelete: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Text(match.game == CardGame.riftbound.rawValue ? "RIFTBOUND" : "MAGIC")
                    .font(Theme.kickerFont(9.5))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Theme.accent.opacity(0.18), in: Capsule())
                    .foregroundStyle(Theme.accent2)

                Text("\(match.players.count)P · \(formatClock(match.durationSeconds))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(Theme.muted)

                Spacer()

                Text(shortMatchDate(match.playedAt))
                    .font(.caption2)
                    .foregroundStyle(Theme.faint)

                Button(role: .destructive, action: onDelete) {
                    Image(systemName: "trash")
                        .font(.caption)
                        .foregroundStyle(Theme.faint)
                }
                .buttonStyle(.plain)
            }

            if !match.winnerName.isEmpty {
                HStack(spacing: 6) {
                    Image(systemName: "trophy.fill")
                        .font(.caption)
                        .foregroundStyle(Theme.accent)
                    Text("\(match.winnerName) won")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Theme.text)
                }
            }

            LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)], spacing: 8) {
                ForEach(match.players) { player in
                    HStack(spacing: 6) {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 4) {
                                Text(player.name)
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(player.isWinner ? Theme.accent2 : Theme.text)
                                    .lineLimit(1)
                                if match.firstPlayerSeat == player.seat {
                                    Text("1ST")
                                        .font(.system(size: 8, weight: .bold))
                                        .padding(.horizontal, 4)
                                        .padding(.vertical, 1)
                                        .background(Color.blue.opacity(0.35), in: Capsule())
                                        .foregroundStyle(.white)
                                }
                            }
                            if let legend = player.legendName ?? player.deckName {
                                Text(legend)
                                    .font(.caption2)
                                    .foregroundStyle(Theme.faint)
                                    .lineLimit(1)
                            }
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 1) {
                            Text("\(player.score)")
                                .font(.subheadline.weight(.bold).monospacedDigit())
                                .foregroundStyle(Theme.text)
                            if player.secondaryScore > 0 {
                                Text("\(match.game == CardGame.riftbound.rawValue ? "XP" : "2ND") \(player.secondaryScore)")
                                    .font(.system(size: 9, weight: .semibold).monospacedDigit())
                                    .foregroundStyle(Theme.muted)
                            }
                        }
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 6)
                    .background(Theme.bgDark.opacity(0.6), in: RoundedRectangle(cornerRadius: 8))
                    .overlay(
                        RoundedRectangle(cornerRadius: 8)
                            .strokeBorder(player.isWinner ? Theme.accent.opacity(0.65) : Theme.line)
                    )
                }
            }

            if !match.notes.isEmpty {
                Text(match.notes)
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
            }
        }
        .panel(radius: 12, padding: 12)
    }
}

// MARK: - Full-Screen Landscape Tabletop Session

struct TabletopSessionView: View {
    @Environment(\.dismiss) private var dismiss

    @Binding var preset: TrackerPreset
    @Binding var playerCount: Int
    @Binding var targetScore: Int
    @Binding var seats: [MatchPlayer]

    let people: [Person]
    let decks: [DeckSummary]
    let legends: [Card]
    let onSavedMatch: (TabletopMatch) -> Void

    @State private var elapsedSeconds: Int = 0
    @State private var timerRunning: Bool = true
    @State private var firstPlayerSeat: Int? = nil
    @State private var tossing: Bool = false
    @State private var flippedSeats: Set<Int> = []

    @State private var editingSeat: Int? = nil
    @State private var showFinishSheet = false
    @State private var showResetConfirm = false
    @State private var showExitConfirm = false

    private let ticker = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()

            HStack(spacing: 4) {
                leftColumn
                centerControlRail
                rightColumn
            }
            .padding(4)
            .ignoresSafeArea(edges: .vertical)
        }
        .statusBarHidden(true)
        .persistentSystemOverlays(.hidden)
        .onAppear {
            UIApplication.shared.isIdleTimerDisabled = true
            OrientationDelegate.set(.landscape, rotateTo: .landscapeRight)
            if seats.count < playerCount {
                while seats.count < playerCount {
                    let idx = seats.count
                    seats.append(MatchPlayer(seat: idx, name: "Player \(idx + 1)", score: preset.startingScore))
                }
            }
        }
        .onDisappear {
            UIApplication.shared.isIdleTimerDisabled = false
            OrientationDelegate.set(.portrait, rotateTo: .portrait)
        }
        .onReceive(ticker) { _ in
            if timerRunning { elapsedSeconds += 1 }
        }
        .sheet(item: Binding(
            get: { editingSeat.map(SeatSelection.init) },
            set: { editingSeat = $0?.seat }
        )) { sel in
            if seats.indices.contains(sel.seat) {
                SeatConfigSheet(
                    seat: $seats[sel.seat],
                    preset: preset,
                    people: people,
                    decks: decks,
                    legends: legends
                )
            }
        }
        .sheet(isPresented: $showFinishSheet) {
            FinishMatchSheet(
                preset: preset,
                targetScore: targetScore,
                durationSeconds: elapsedSeconds,
                firstPlayerSeat: firstPlayerSeat,
                players: Array(seats.prefix(playerCount)),
                onSaved: { saved in
                    onSavedMatch(saved)
                    showFinishSheet = false
                    dismiss()
                }
            )
        }
        .confirmationDialog("Reset scores and timer?", isPresented: $showResetConfirm, titleVisibility: .visible) {
            Button("Reset Session", role: .destructive) {
                resetSession()
            }
            Button("Cancel", role: .cancel) {}
        }
        .confirmationDialog("Leave tabletop session?", isPresented: $showExitConfirm, titleVisibility: .visible) {
            Button("Finish & Save Match") {
                showFinishSheet = true
            }
            Button("Discard & Exit", role: .destructive) {
                dismiss()
            }
            Button("Keep Playing", role: .cancel) {}
        }
    }

    @ViewBuilder
    private var leftColumn: some View {
        if playerCount == 2 {
            quadrant(index: 0, defaultFlipped: false)
        } else {
            VStack(spacing: 4) {
                quadrant(index: 0, defaultFlipped: true)
                quadrant(index: 2, defaultFlipped: false)
            }
        }
    }

    @ViewBuilder
    private var rightColumn: some View {
        if playerCount == 2 {
            quadrant(index: 1, defaultFlipped: true)
        } else if playerCount == 3 {
            quadrant(index: 1, defaultFlipped: false)
        } else {
            VStack(spacing: 4) {
                quadrant(index: 1, defaultFlipped: true)
                quadrant(index: 3, defaultFlipped: false)
            }
        }
    }

    @ViewBuilder
    private func quadrant(index: Int, defaultFlipped: Bool) -> some View {
        if seats.indices.contains(index) {
            let isFlipped = flippedSeats.contains(index) ? !defaultFlipped : defaultFlipped
            PlayerQuadrantView(
                seat: $seats[index],
                preset: preset,
                targetScore: targetScore,
                isFirstPlayer: firstPlayerSeat == index,
                isFlipped: isFlipped,
                onTapName: { editingSeat = index },
                onToggleFlip: {
                    if flippedSeats.contains(index) {
                        flippedSeats.remove(index)
                    } else {
                        flippedSeats.insert(index)
                    }
                }
            )
        }
    }

    private var centerControlRail: some View {
        VStack(spacing: 8) {
            Button {
                showExitConfirm = true
            } label: {
                Image(systemName: "chevron.down")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(.white.opacity(0.88))
                    .frame(width: 34, height: 34)
                    .background(Color.white.opacity(0.12), in: Circle())
            }
            .buttonStyle(.plain)

            Button {
                timerRunning.toggle()
            } label: {
                VStack(spacing: 3) {
                    Image(systemName: timerRunning ? "pause.fill" : "play.fill")
                        .font(.system(size: 10, weight: .bold))
                    Text(formatClock(elapsedSeconds))
                        .font(.system(size: 10.5, weight: .bold, design: .monospaced))
                        .fixedSize()
                }
                .foregroundStyle(timerRunning ? .white : Theme.warn)
                .rotationEffect(.degrees(90))
                .frame(width: 36, height: 74)
                .background(Color.white.opacity(0.10), in: Capsule())
            }
            .buttonStyle(.plain)

            Spacer(minLength: 4)

            Button {
                showFinishSheet = true
            } label: {
                Image(systemName: "checkmark.seal.fill")
                    .font(.system(size: 17, weight: .bold))
                    .foregroundStyle(Theme.accentInk)
                    .frame(width: 36, height: 36)
                    .background(Theme.copper, in: RoundedRectangle(cornerRadius: 10))
                    .shadow(color: Theme.accent.opacity(0.4), radius: 6)
            }
            .buttonStyle(.plain)

            Spacer(minLength: 4)

            Button {
                showResetConfirm = true
            } label: {
                Image(systemName: "arrow.counterclockwise")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(.white.opacity(0.9))
                    .frame(width: 34, height: 34)
                    .background(Color.white.opacity(0.12), in: Circle())
            }
            .buttonStyle(.plain)

            Button {
                runFirstPlayerToss()
            } label: {
                VStack(spacing: 3) {
                    Image(systemName: "die.face.5.fill")
                        .font(.system(size: 12, weight: .bold))
                    Text("Toss")
                        .font(.system(size: 10, weight: .bold))
                }
                .foregroundStyle(tossing ? Theme.accent2 : .white)
                .rotationEffect(.degrees(90))
                .frame(width: 36, height: 64)
                .background(Color(hex: 0x3b4894).opacity(0.85), in: Capsule())
            }
            .buttonStyle(.plain)
            .disabled(tossing)
        }
        .padding(.vertical, 8)
        .padding(.horizontal, 4)
        .frame(width: 46)
        .background(Color(hex: 0x11151d).opacity(0.94), in: Capsule())
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.14), lineWidth: 1))
    }

    private func resetSession() {
        let start = preset == .riftbound ? 0 : targetScore
        for idx in seats.indices {
            seats[idx].score = start
            seats[idx].secondaryScore = 0
            seats[idx].isWinner = false
        }
        elapsedSeconds = 0
        timerRunning = true
        firstPlayerSeat = nil
    }

    private func runFirstPlayerToss() {
        guard playerCount >= 2, !tossing else { return }
        tossing = true
        let winner = Int.random(in: 0..<playerCount)
        let light = UIImpactFeedbackGenerator(style: .light)
        let notify = UINotificationFeedbackGenerator()
        Task {
            for step in 0..<8 {
                firstPlayerSeat = step % playerCount
                light.impactOccurred()
                try? await Task.sleep(for: .milliseconds(75 + step * 18))
            }
            firstPlayerSeat = winner
            notify.notificationOccurred(.success)
            tossing = false
        }
    }
}

private struct PlayerQuadrantView: View {
    @Binding var seat: MatchPlayer
    let preset: TrackerPreset
    let targetScore: Int
    let isFirstPlayer: Bool
    let isFlipped: Bool
    let onTapName: () -> Void
    let onToggleFlip: () -> Void

    @State private var art: UIImage?

    private var glow: Color {
        Theme.glowColor(for: seat.domains)
    }

    private var reachedTarget: Bool {
        preset == .riftbound && seat.score >= targetScore
    }

    var body: some View {
        GeometryReader { geo in
            ZStack {
                backgroundLayer(size: geo.size)

                // Inner gilded frame matching the Riftbound tabletop look
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(
                        LinearGradient(
                            colors: [
                                (reachedTarget ? Theme.accent2 : Color(hex: 0xd9b86c)).opacity(0.85),
                                glow.opacity(0.55),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: reachedTarget ? 2.5 : 1.5
                    )
                    .padding(5)
                    .allowsHitTesting(false)

                VStack(spacing: 0) {
                    topBar
                    Spacer(minLength: 2)
                    scoreRow
                    Spacer(minLength: 2)
                    bottomBar
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
            }
            .frame(width: geo.size.width, height: geo.size.height)
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .contentShape(RoundedRectangle(cornerRadius: 14))
            .rotationEffect(.degrees(isFlipped ? 180 : 0))
        }
        .task(id: seat.legendImgUrl) {
            guard let url = seat.legendImageURL else {
                art = nil
                return
            }
            art = await CardImageLoader.shared.load(url)
        }
    }

    @ViewBuilder
    private func backgroundLayer(size: CGSize) -> some View {
        ZStack {
            if let art {
                Image(uiImage: art)
                    .resizable()
                    .scaledToFill()
                    .frame(width: size.width, height: size.height)
                    .clipped()
            } else {
                LinearGradient(
                    colors: [glow.opacity(0.55), Color(hex: 0x161b22)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            }

            // Vignette for crisp legibility over bright card art
            RadialGradient(
                colors: [Color.black.opacity(0.24), Color.black.opacity(0.62)],
                center: .center,
                startRadius: 20,
                endRadius: max(size.width, size.height) * 0.7
            )
        }
        .frame(width: size.width, height: size.height)
        .clipped()
        .allowsHitTesting(false)
    }

    private var topBar: some View {
        HStack(spacing: 6) {
            if isFirstPlayer {
                HStack(spacing: 4) {
                    Text("1st")
                        .font(.system(size: 11, weight: .heavy))
                    Image(systemName: "trophy.fill")
                        .font(.system(size: 10))
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(Color(hex: 0x3b5bff), in: Capsule())
                .shadow(color: Color(hex: 0x3b5bff).opacity(0.65), radius: 6)
            }

            Spacer(minLength: 4)

            Button(action: onTapName) {
                HStack(spacing: 5) {
                    Text(seat.name)
                        .font(.system(size: 13.5, weight: .bold))
                        .lineLimit(1)
                    Image(systemName: "pencil")
                        .font(.system(size: 9.5, weight: .semibold))
                        .opacity(0.7)
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(Color.black.opacity(0.58), in: Capsule())
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 1))
            }
            .buttonStyle(.plain)

            Spacer(minLength: 4)

            Button(action: onToggleFlip) {
                Image(systemName: "arrow.triangle.2.circlepath")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.72))
                    .frame(width: 26, height: 26)
                    .background(Color.black.opacity(0.42), in: Circle())
            }
            .buttonStyle(.plain)
        }
    }

    private var scoreRow: some View {
        HStack(spacing: 0) {
            // Domain badges stacked on outer edge
            if !seat.domains.isEmpty {
                VStack(spacing: 6) {
                    ForEach(seat.domains.filter { $0 != "Colorless" }.prefix(3), id: \.self) { domain in
                        DomainBadgeCircle(domain: domain)
                    }
                }
                .padding(.trailing, 8)
            }

            Spacer(minLength: 4)

            Button {
                adjustScore(-1)
            } label: {
                Image(systemName: "minus")
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 48, height: 48)
                    .background(Color.black.opacity(0.48), in: Circle())
                    .overlay(Circle().strokeBorder(Color.white.opacity(0.24), lineWidth: 1.2))
            }
            .buttonStyle(.plain)

            Text("\(seat.score)")
                .font(.system(size: 56, weight: .heavy, design: .rounded).monospacedDigit())
                .foregroundStyle(reachedTarget ? Theme.accent2 : .white)
                .shadow(color: .black.opacity(0.8), radius: 6, y: 2)
                .frame(minWidth: 84)
                .contentTransition(.numericText())

            Button {
                adjustScore(1)
            } label: {
                Image(systemName: "plus")
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 48, height: 48)
                    .background(Color.black.opacity(0.48), in: Circle())
                    .overlay(Circle().strokeBorder(Color.white.opacity(0.24), lineWidth: 1.2))
            }
            .buttonStyle(.plain)

            Spacer(minLength: 4)
        }
    }

    private var bottomBar: some View {
        HStack {
            if let legend = seat.legendName ?? seat.deckName {
                Text(legend)
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.75))
                    .lineLimit(1)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Color.black.opacity(0.42), in: Capsule())
            }

            Spacer()

            // Secondary counter pill (XP in Riftbound, CMD/PSN in Magic)
            HStack(spacing: 8) {
                Text(preset.secondaryLabel)
                    .font(.system(size: 11, weight: .heavy, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.88))

                Button {
                    seat.secondaryScore = max(0, seat.secondaryScore - 1)
                    UIImpactFeedbackGenerator(style: .light).impactOccurred()
                } label: {
                    Image(systemName: "minus")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(width: 24, height: 24)
                        .background(Color.white.opacity(0.14), in: Circle())
                }
                .buttonStyle(.plain)

                Text("\(seat.secondaryScore)")
                    .font(.system(size: 13, weight: .bold).monospacedDigit())
                    .foregroundStyle(.white)
                    .frame(minWidth: 16)

                Button {
                    seat.secondaryScore += 1
                    UIImpactFeedbackGenerator(style: .light).impactOccurred()
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(width: 24, height: 24)
                        .background(Color.white.opacity(0.14), in: Circle())
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Color.black.opacity(0.58), in: Capsule())
            .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 1))
        }
    }

    private func adjustScore(_ delta: Int) {
        if preset == .riftbound {
            seat.score = max(0, seat.score + delta)
        } else {
            seat.score += delta
        }
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
    }
}

private struct DomainBadgeCircle: View {
    let domain: String

    private var color: Color { Theme.domains[domain] ?? Theme.muted }

    private var symbol: String {
        switch domain {
        case "Fury", "Red": "flame.fill"
        case "Calm", "Green": "leaf.fill"
        case "Mind", "Blue": "drop.fill"
        case "Body": "figure.strengthtraining.traditional"
        case "Chaos", "Black": "sparkles"
        case "Order", "White": "sun.max.fill"
        default: "circle.fill"
        }
    }

    var body: some View {
        ZStack {
            Circle()
                .fill(color.opacity(0.92))
                .frame(width: 26, height: 26)
                .overlay(Circle().strokeBorder(Color.white.opacity(0.7), lineWidth: 1.5))
                .shadow(color: color.opacity(0.5), radius: 4)
            Image(systemName: symbol)
                .font(.system(size: 11, weight: .bold))
                .foregroundStyle(.white)
        }
    }
}

// MARK: - Seat Configuration Sheet (Player, Deck, Legend Art)

private struct SeatConfigSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var seat: MatchPlayer

    let preset: TrackerPreset
    let people: [Person]
    let decks: [DeckSummary]
    let legends: [Card]

    @State private var searchText = ""

    private var filteredLegends: [Card] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return legends }
        return legends.filter { $0.name.lowercased().contains(q) }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Player") {
                    TextField("Player name", text: $seat.name)
                        .autocorrectionDisabled()
                    if !people.isEmpty {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                ForEach(people) { person in
                                    Button {
                                        seat.name = person.displayName
                                        seat.userId = person.id
                                    } label: {
                                        Text(person.displayName)
                                            .font(.caption.weight(.semibold))
                                            .padding(.horizontal, 10)
                                            .padding(.vertical, 6)
                                            .background(
                                                seat.userId == person.id ? Theme.accent.opacity(0.25) : Theme.buttonSurface,
                                                in: Capsule()
                                            )
                                            .overlay(Capsule().strokeBorder(seat.userId == person.id ? Theme.accent : Theme.line))
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                            .padding(.vertical, 2)
                        }
                    }
                }

                if !decks.isEmpty {
                    Section("Pick a Deckbound Deck") {
                        ForEach(decks) { deck in
                            Button {
                                seat.deckId = deck.id
                                seat.deckName = deck.name
                                if let legend = deck.legend {
                                    seat.legendCardId = legend.id
                                    seat.legendName = legend.name
                                    seat.legendImgUrl = legend.imgUrl
                                    seat.domains = legend.domains
                                }
                                dismiss()
                            } label: {
                                HStack(spacing: 10) {
                                    if let legend = deck.legend {
                                        CardImage(card: legend, fill: true, cornerRadius: 6)
                                            .frame(width: 34, height: 34)
                                            .clipShape(RoundedRectangle(cornerRadius: 6))
                                    }
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(deck.name)
                                            .font(.subheadline.weight(.semibold))
                                            .foregroundStyle(Theme.text)
                                        if let owner = deck.ownerName {
                                            Text(owner)
                                                .font(.caption)
                                                .foregroundStyle(Theme.muted)
                                        }
                                    }
                                    Spacer()
                                    if seat.deckId == deck.id {
                                        Image(systemName: "checkmark")
                                            .foregroundStyle(Theme.accent)
                                    }
                                }
                            }
                        }
                    }
                }

                if preset == .riftbound && !legends.isEmpty {
                    Section("Pick a Riftbound Legend") {
                        TextField("Search legends…", text: $searchText)
                        ForEach(filteredLegends.prefix(40)) { card in
                            Button {
                                seat.legendCardId = card.id
                                seat.legendName = card.name
                                seat.legendImgUrl = card.imgUrl
                                seat.domains = card.domains
                                dismiss()
                            } label: {
                                HStack(spacing: 10) {
                                    CardImage(card: card, fill: true, cornerRadius: 6)
                                        .frame(width: 34, height: 34)
                                        .clipShape(RoundedRectangle(cornerRadius: 6))
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(card.name)
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(Theme.text)
                                        DomainDots(domains: card.domains)
                                    }
                                    Spacer()
                                    if seat.legendCardId == card.id {
                                        Image(systemName: "checkmark")
                                            .foregroundStyle(Theme.accent)
                                    }
                                }
                            }
                        }
                    }
                }

                if seat.legendImgUrl != nil {
                    Section {
                        Button("Clear Legend / Art", role: .destructive) {
                            seat.deckId = nil
                            seat.deckName = nil
                            seat.legendCardId = nil
                            seat.legendName = nil
                            seat.legendImgUrl = nil
                            seat.domains = []
                        }
                    }
                }
            }
            .navigationTitle("Seat \(seat.seat + 1)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .preferredColorScheme(.dark)
    }
}

// MARK: - Finish & Save Match Sheet

private struct FinishMatchSheet: View {
    @Environment(\.dismiss) private var dismiss

    let preset: TrackerPreset
    let targetScore: Int
    let durationSeconds: Int
    let firstPlayerSeat: Int?
    let players: [MatchPlayer]
    let onSaved: (TabletopMatch) -> Void

    @State private var winnerSeat: Int? = nil
    @State private var notes: String = ""
    @State private var saving = false
    @State private var error: String? = nil

    var body: some View {
        NavigationStack {
            Form {
                Section("Session Summary") {
                    LabeledContent("Game", value: preset.title)
                    LabeledContent("Duration", value: formatClock(durationSeconds))
                }

                Section("Winner") {
                    Picker("Winner", selection: $winnerSeat) {
                        Text("No winner / Draw").tag(Int?.none)
                        ForEach(players) { p in
                            Text("\(p.name) (\(p.score))").tag(Optional(p.seat))
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }

                Section("Notes (optional)") {
                    TextField("Highlight plays, table notes…", text: $notes, axis: .vertical)
                        .lineLimit(2...4)
                }

                if let error {
                    Section {
                        Text(error)
                            .font(.caption)
                            .foregroundStyle(Theme.bad)
                    }
                }
            }
            .navigationTitle("Save Tabletop Session")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(saving ? "Saving…" : "Save") {
                        Task { await save() }
                    }
                    .disabled(saving)
                }
            }
            .onAppear {
                if winnerSeat == nil {
                    winnerSeat = players.max(by: { $0.score < $1.score })?.seat
                }
            }
        }
        .preferredColorScheme(.dark)
    }

    private func save() async {
        saving = true
        error = nil
        defer { saving = false }
        let finalPlayers = players.map { p in
            var copy = p
            copy.isWinner = (winnerSeat == p.seat)
            return copy
        }
        let payload = CreateMatchRequest(
            game: preset.game,
            format: preset.format,
            targetScore: targetScore,
            durationSeconds: durationSeconds,
            firstPlayerSeat: firstPlayerSeat,
            winnerSeat: winnerSeat,
            notes: notes.trimmingCharacters(in: .whitespacesAndNewlines),
            players: finalPlayers
        )
        do {
            let saved: TabletopMatch = try await API.shared.post("matches", payload)
            onSaved(saved)
        } catch {
            self.error = error.localizedDescription
        }
    }
}
