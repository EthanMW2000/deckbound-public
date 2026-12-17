import SwiftUI

/// Who added, moved and built what, grouped by day like the web's Activity page.
struct ActivityView: View {
    @Environment(Household.self) private var household
    @State private var rows: [Activity] = []
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                UtilityHeader(kicker: "RECENT MOVES", title: "Activity", subtitle: "Who added, moved and built what.")
                ErrorText(error: error)
                if rows.isEmpty && error == nil { EmptyNote(text: "Nothing yet.") }
                ForEach(days, id: \.label) { day in
                    VStack(alignment: .leading, spacing: 4) {
                        SectionLabel(text: day.label).padding(.bottom, 6)
                        ForEach(Array(day.rows.enumerated()), id: \.offset) { _, a in
                            HStack(alignment: .top, spacing: 12) {
                                Avatar(id: household.people.first { $0.displayName == a.who }?.id ?? (a.who.isEmpty ? nil : a.who), name: a.who)
                                (Text(a.who).fontWeight(.semibold) + Text(" \(a.message)"))
                                    .font(.subheadline).frame(maxWidth: .infinity, alignment: .leading).padding(.top, 5)
                                Text(Self.date(a.at).map { $0.formatted(date: .omitted, time: .shortened) } ?? "")
                                    .font(.caption).foregroundStyle(Theme.faint).monospacedDigit().padding(.top, 7)
                            }.padding(.vertical, 6)
                        }
                    }
                }
            }.padding()
        }
        .page()
        .navigationTitle("").navigationBarTitleDisplayMode(.inline)
        .customBackButton()
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        do { rows = try await API.shared.get("activity"); error = nil }
        catch is CancellationError {}
        catch { self.error = error.localizedDescription }
    }

    private var days: [(label: String, rows: [Activity])] {
        var out: [(label: String, rows: [Activity])] = []
        for a in rows {
            let label = Self.date(a.at).map(Self.dayLabel) ?? "Earlier"
            if out.last?.label == label { out[out.count - 1].rows.append(a) } else { out.append((label, [a])) }
        }
        return out
    }

    private static func dayLabel(_ d: Date) -> String {
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "Today" }
        if cal.isDateInYesterday(d) { return "Yesterday" }
        let sameYear = cal.component(.year, from: d) == cal.component(.year, from: .now)
        return d.formatted(sameYear ? .dateTime.weekday(.wide).month(.abbreviated).day() : .dateTime.weekday(.wide).month(.abbreviated).day().year())
    }

    private static func date(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: s)
    }
}
