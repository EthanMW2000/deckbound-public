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
                    VStack(spacing: 16) {
                        ZStack {
                            CardBack().frame(width: 92).rotationEffect(.degrees(-14)).offset(x: -46).brightness(-0.3)
                            CardBack().frame(width: 92).rotationEffect(.degrees(14)).offset(x: 46).brightness(-0.3)
                            CardBack().frame(width: 92).offset(y: -8)
                        }
                        .frame(height: 160)
                        .shadow(color: .black.opacity(0.9), radius: 20, y: 18)
                        HStack(spacing: 10) { LogoMark(size: 34); Text("Deckbound").font(.title2.bold()) }
                        Text(signup ? "Create your account" : "Welcome back").font(.title3.bold())
                        Text(signup ? "You'll need the sign-up code." : "Sign in to your shared collection.")
                            .font(.subheadline).foregroundStyle(Theme.muted)
                    }
                    .frame(maxWidth: .infinity).padding(.vertical, 8)
                    .listRowBackground(Color.clear)
                }
                Section {
                    TextField("Username", text: $username).textContentType(.username)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    if signup { TextField("Your name (shown on cards)", text: $displayName) }
                    SecureField("Password", text: $password).textContentType(signup ? .newPassword : .password)
                    if signup { TextField("Sign-up code", text: $code).textInputAutocapitalization(.never) }
                }
                Section {
                    Button { Task { await submit() } } label: { Text(signup ? "Create account" : "Sign in").frame(maxWidth: .infinity) }
                        .buttonStyle(PrimaryButtonStyle()).disabled(busy)
                    Button(signup ? "Have an account? Sign in" : "New here? Create an account") { signup.toggle() }
                        .frame(maxWidth: .infinity).foregroundStyle(Theme.muted)
                }
                .listRowBackground(Color.clear)
                Section("Server") {
                    TextField("HTTPS API URL", text: $server).textInputAutocapitalization(.never)
                        .autocorrectionDisabled().keyboardType(.URL)
                }
                ErrorText(error: error)
            }
            .scrollDismissesKeyboard(.interactively)
            .page()
            .onAppear { server = state.server }
        }
    }

    private func submit() async {
        busy = true
        defer { busy = false }
        error = nil
        guard state.setServer(server) else { error = "Enter your server's HTTPS API URL."; return }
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

struct ProfileView: View {
    @Environment(AppState.self) private var state

    var body: some View {
        List {
            Section {
                HStack(spacing: 12) {
                    Avatar(id: state.user?.userId, name: state.user?.displayName, size: 42)
                    VStack(alignment: .leading) {
                        Text(state.user?.displayName ?? "").font(.headline)
                        Text(state.user?.username ?? "").font(.caption).foregroundStyle(Theme.muted)
                    }
                }
            }.listRowBackground(Theme.surface2)
            Section {
                NavigationLink { GuideView() } label: { Label("How to play", systemImage: "book") }
            }.listRowBackground(Theme.surface2)
            Section {
                Button("Sign out", role: .destructive) { Task { await state.signOut() } }
            } footer: {
                Text("Deckbound was created under Riot Games' \"Legal Jibber Jabber\" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project. Card data and prices from RiftHunt.")
            }.listRowBackground(Theme.surface2)
        }
        .page()
        .navigationTitle("Me")
    }
}
