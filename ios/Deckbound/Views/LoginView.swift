import SwiftUI

struct LoginView: View {
    @Environment(AppState.self) private var state
    @State private var signup = false
    @State private var username = ""
    @State private var password = ""
    @State private var displayName = ""
    @State private var code = ""
    @State private var server = ""
    @State private var error: String?
    @State private var busy = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    VStack(spacing: 14) {
                        HStack(spacing: 10) {
                            LogoMark(size: 36)
                            Text("Deckbound")
                                .font(Theme.serif(30, relativeTo: .largeTitle))
                                .foregroundStyle(Theme.text)
                        }
                        Text(signup ? "Create your account" : "Welcome back")
                            .font(Theme.serif(20, relativeTo: .title3))
                            .foregroundStyle(Theme.text)
                        Text(signup ? "You'll need the sign-up code." : "Sign in to your shared collection.")
                            .font(.subheadline).foregroundStyle(Theme.muted)
                    }
                    .frame(maxWidth: .infinity).padding(.vertical, 12)
                    .listRowBackground(Color.clear)
                }
                Section {
                    TextField("Username", text: $username).textContentType(.username)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    if signup { TextField("Your name (shown on cards)", text: $displayName) }
                    SecureField("Password", text: $password).textContentType(signup ? .newPassword : .password)
                    if signup {
                        TextField("Sign-up code", text: $code)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                }.listRowBackground(Theme.surface2)
                Section {
                    Button { Task { await submit() } } label: { Text(signup ? "Create account" : "Sign in").frame(maxWidth: .infinity) }
                        .buttonStyle(PrimaryButtonStyle()).disabled(busy)
                    Button(signup ? "Have an account? Sign in" : "New here? Create an account") { signup.toggle() }
                        .frame(maxWidth: .infinity).foregroundStyle(Theme.muted)
                }
                .listRowBackground(Color.clear)
                Section("Server") {
                    TextField(API.defaultServer, text: $server).textInputAutocapitalization(.never)
                        .autocorrectionDisabled().keyboardType(.URL)
                }.listRowBackground(Theme.surface2)
                ErrorText(error: error)
            }
            .scrollDismissesKeyboard(.interactively)
            .toolbar { ToolbarItemGroup(placement: .keyboard) { Spacer(); Button("Done") { dismissKeyboard() } } }
            .page()
            .onAppear { server = state.server }
        }
    }

    private func submit() async {
        busy = true
        defer { busy = false }
        error = nil
        guard !server.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, state.setServer(server) else { error = "Enter a valid server address."; return }
        do {
            let s: SessionOut = signup
                ? try await API.shared.post("auth/signup", SignupIn(username: username, displayName: displayName,
                                                                     password: password, signupCode: code))
                : try await API.shared.post("auth/login", LoginIn(username: username, password: password))
            state.signedIn(s)
        } catch {
            self.error = error.localizedDescription
        }
    }
}

/// Household & settings screen matching Phone 5 in `ios-utility.png`:
/// workspace summary, members, invite action, default preferences, activity, guide, about, and sign out.
struct ProfileView: View {
    @Environment(AppState.self) private var state
    @Environment(Household.self) private var household
    @AppStorage("defaultGame") private var defaultGame = CardGame.riftbound.rawValue
    @AppStorage("defaultCollectionView") private var defaultCollectionView = CollectionDensity.list.rawValue
    @AppStorage("showOtherOwners") private var showOtherOwners = true

    private var workspaceName: String {
        let name = state.user?.workspace?.name ?? ""
        if !name.isEmpty { return name }
        return state.isHousehold ? "Household" : (state.user?.displayName ?? "Personal")
    }

    private var memberCount: Int {
        max(state.user?.workspace?.memberCount ?? 0, household.people.count, 1)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                UtilityHeader(
                    kicker: "MEMBERS & SETTINGS",
                    title: state.isHousehold ? "Household" : "Account"
                )

                // Household summary
                VStack(alignment: .leading, spacing: 4) {
                    Text(workspaceName)
                        .font(Theme.serif(24, relativeTo: .title2))
                        .foregroundStyle(Theme.text)
                    Text("\(memberCount) \(memberCount == 1 ? "member" : "members") · \(state.isHousehold ? "Shared collection" : "Personal workspace")")
                        .font(.subheadline)
                        .foregroundStyle(Theme.muted)
                }

                // Members (hidden until a partner turns a personal workspace into a household)
                VStack(alignment: .leading, spacing: 4) {
                    if state.isHousehold {
                        SectionLabel(text: "Members")
                        if household.people.isEmpty, let me = state.user {
                            memberRow(name: me.displayName, isMe: true, role: "Owner")
                        } else {
                            ForEach(Array(household.people.enumerated()), id: \.element.id) { index, person in
                                let isMe = person.id == state.user?.userId || person.id == state.user?.id
                                let role = (isMe && state.user?.isAdmin == true) || index == 0 ? "Owner" : "Member"
                                memberRow(name: person.displayName, isMe: isMe, role: role)
                            }
                        }
                    }

                    if state.user?.isAdmin == true {
                        NavigationLink {
                            HouseholdInviteView(newHousehold: true)
                        } label: {
                            DeckLabel(title: "Start a separate household", icon: .invite, iconSize: 16, spacing: 7)
                        }
                        .buttonStyle(PillButtonStyle())
                        .padding(.top, 8)
                    } else if state.user?.capabilities?.manageInvites == true {
                        NavigationLink {
                            HouseholdInviteView(newHousehold: false, solo: !state.isHousehold)
                        } label: {
                            DeckLabel(title: "Invite a partner", icon: .invite, iconSize: 16, spacing: 7)
                        }
                        .buttonStyle(PillButtonStyle())
                        .padding(.top, state.isHousehold ? 8 : 0)
                    }
                }

                // Preferences
                VStack(alignment: .leading, spacing: 4) {
                    SectionLabel(text: "Preferences")

                    HStack {
                        Text("Default game")
                            .font(.subheadline)
                            .foregroundStyle(Theme.text)
                        Spacer()
                        Menu {
                            Picker("Default game", selection: $defaultGame) {
                                ForEach(CardGame.allCases) { g in Text(g.title).tag(g.rawValue) }
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Text((CardGame(rawValue: defaultGame) ?? .riftbound).title)
                                Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.muted)
                            }
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Theme.text)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 6))
                            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.line2))
                        }
                    }
                    .padding(.vertical, 8)
                    .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }

                    HStack {
                        Text("Default view")
                            .font(.subheadline)
                            .foregroundStyle(Theme.text)
                        Spacer()
                        Menu {
                            Picker("Default view", selection: $defaultCollectionView) {
                                ForEach(CollectionDensity.allCases, id: \.rawValue) { d in Text(d.title).tag(d.rawValue) }
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Text((CollectionDensity(rawValue: defaultCollectionView) ?? .list).title)
                                Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.muted)
                            }
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Theme.text)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(Theme.surface2, in: RoundedRectangle(cornerRadius: 6))
                            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.line2))
                        }
                    }
                    .padding(.vertical, 8)
                    .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }

                    if state.isHousehold {
                        Toggle(isOn: $showOtherOwners) {
                            Text("Show other owners")
                                .font(.subheadline)
                                .foregroundStyle(Theme.text)
                        }
                        .tint(Theme.accent)
                        .padding(.vertical, 6)
                        .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                    }
                }

                // More links
                VStack(alignment: .leading, spacing: 4) {
                    SectionLabel(text: "More")

                    NavigationLink { ActivityView() } label: {
                        navRow(title: "Activity", icon: .activity)
                    }
                    .buttonStyle(.plain)

                    NavigationLink { GuideView() } label: {
                        navRow(title: "How to play", icon: .riftbound)
                    }
                    .buttonStyle(.plain)

                    NavigationLink { AboutView() } label: {
                        navRow(title: "About", icon: .owned)
                    }
                    .buttonStyle(.plain)
                }

                Button("Sign out", role: .destructive) { Task { await state.signOut() } }
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.bad)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                    .background(Theme.bad.opacity(0.1), in: RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.bad.opacity(0.32)))
                    .padding(.top, 4)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        }
        .page()
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func memberRow(name: String, isMe: Bool, role: String) -> some View {
        HStack {
            Text(isMe ? "\(name) · You" : name)
                .font(.subheadline)
                .foregroundStyle(Theme.text)
            Spacer()
            Text(role)
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
        }
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
    }

    private func navRow(title: String, icon: DeckIcon) -> some View {
        HStack(spacing: 10) {
            icon.image(size: 16).foregroundStyle(Theme.kicker)
            Text(title).font(.subheadline).foregroundStyle(Theme.text)
            Spacer()
            Image(systemName: "chevron.right").font(.caption2.weight(.semibold)).foregroundStyle(Theme.faint)
        }
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
    }
}

private struct AboutView: View {
    var body: some View {
        List {
            Section {
                Text("Unofficial fan app, not affiliated with Wizards of the Coast or Riot Games.")
                Text("Deckbound was created under Riot Games' \"Legal Jibber Jabber\" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project. Card data and prices from RiftHunt.")
                    .foregroundStyle(Theme.muted)
            }.listRowBackground(Theme.surface2)
        }
        .page()
        .navigationTitle("About")
        .navigationBarTitleDisplayMode(.inline)
        .customBackButton()
    }
}

private struct HouseholdInviteView: View {
    let newHousehold: Bool
    var solo = false
    @State private var label = ""
    @State private var code: String?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        Form {
            Section {
                TextField("Label (optional)", text: $label)
                Button("Create invite") { Task { await create() } }
                    .disabled(busy || label.count > 80)
            } footer: {
                Text(newHousehold
                     ? "Starts a separate shared household when the recipient signs up. The code is single-use and expires in 7 days."
                     : solo
                     ? "When your partner signs up with this code, your workspace becomes a shared household with your collection and decks. The code is single-use and expires in 7 days."
                     : "Gives your partner access to this household’s collection and decks. The code is single-use and expires in 7 days.")
            }
            .listRowBackground(Theme.surface2)
            if let code {
                Section {
                    Text(code).font(.system(.body, design: .monospaced)).textSelection(.enabled)
                        .accessibilityIdentifier("household-invite-code")
                    ShareLink(item: code) { Label("Share code", systemImage: "square.and.arrow.up") }
                    Button("Hide code") { self.code = nil }
                } header: {
                    Text("Invite code")
                } footer: {
                    Text("Share this code privately. It’s shown only when you create the invite.")
                }
                .listRowBackground(Theme.surface2)
            }
            ErrorText(error: error)
        }
        .page()
        .navigationTitle(newHousehold ? "New household" : "Invite a partner")
        .navigationBarTitleDisplayMode(.inline)
        .customBackButton()
    }

    private func create() async {
        guard !busy, label.count <= 80 else { return }
        busy = true; error = nil
        defer { busy = false }
        do {
            let route = newHousehold ? "admin/invites" : "workspace/invites"
            let invite: InviteCreated = try await API.shared.post(route, InviteIn(
                label: label.trimmingCharacters(in: .whitespacesAndNewlines),
                workspaceKind: newHousehold ? "new_household" : nil))
            code = invite.code
            label = ""
        } catch {
            self.error = error.localizedDescription
        }
    }
}
