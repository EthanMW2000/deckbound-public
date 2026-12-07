import AVFoundation
import SwiftUI
import Vision

/// Full-screen camera that adds every card it reads straight to the collection, one copy per appearance.
struct ScanView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @State private var model = ScanModel()

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if model.cameraAvailable {
                CameraPreview(session: model.camera.session).ignoresSafeArea()
            } else {
                Text(model.cameraDenied ? "Camera access is off. Turn it on for Deckbound in Settings."
                                         : "No camera available.")
                    .foregroundStyle(.white).multilineTextAlignment(.center).padding()
            }
            VStack(spacing: 12) {
                HStack {
                    Button("Done") { dismiss() }.buttonStyle(.borderedProminent)
                    Spacer()
                    Text("\(model.count) added").font(.headline).foregroundStyle(.white)
                        .padding(.horizontal, 10).padding(.vertical, 6).background(.black.opacity(0.5), in: Capsule())
                }
                Picker("Add to", selection: $model.mode) {
                    Text("Me").tag(ScanModel.Mode.me)
                    Text("Binder (no one)").tag(ScanModel.Mode.binder)
                }
                .pickerStyle(.segmented)
                .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 8))
                Spacer()
                Text("Hold a card so its name or the collector number at the bottom is in view.")
                    .font(.caption).foregroundStyle(.white.opacity(0.8)).multilineTextAlignment(.center)
                if !model.added.isEmpty || model.error != nil {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(model.added.suffix(4).reversed()) { a in
                            Text("+1 \(a.name)").font(a.id == model.added.last?.id ? .headline : .subheadline)
                                .foregroundStyle(a.id == model.added.last?.id ? .primary : .secondary)
                        }
                        if let error = model.error { Text(error).font(.caption).foregroundStyle(.red) }
                        if !model.added.isEmpty {
                            Button("Undo last", systemImage: "arrow.uturn.backward") { Task { await model.undo() } }
                                .buttonStyle(.bordered).disabled(model.undoing).padding(.top, 4)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .padding()
        }
        .onAppear { model.me = state.user?.userId; model.start() }
        .onDisappear { model.stop() }
    }
}

@MainActor @Observable
final class ScanModel {
    enum Mode { case me, binder }
    struct Added: Identifiable { let id = UUID(); let copyId: String; let name: String }

    var mode = Mode.me
    var me: String?
    var added: [Added] = []
    var count = 0
    var error: String?
    var undoing = false
    let camera = Camera()
    private(set) var cameraAvailable: Bool
    private(set) var cameraDenied: Bool
    @ObservationIgnored private var stopped = false

    @ObservationIgnored private lazy var matcher = ScanMatcher(
        fetch: { id in
            do {
                return try await API.shared.get("cards/\(id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id)") as Card
            } catch let error as APIError where error.status == 404 {
                return nil
            }
        },
        search: { name in try await API.shared.get("cards", query: ["q": name, "limit": "5"]) },
        setTotal: { set in
            // Promos (tcg:…) and runes/tokens (unl-r01, unl-t01) sort first; the total is on numbered ids like unl-001-219.
            let cards: [Card] = try await API.shared.get("cards", query: ["set": set, "limit": "60"])
            return cards.lazy.compactMap { c -> Int? in
                let parts = c.id.split(separator: "-")
                guard parts.count >= 3, parts[1].first?.isNumber == true else { return nil }
                return Int(parts[parts.count - 1])
            }.first
        })
    @ObservationIgnored private var ticker: Timer?

    init() {
        cameraAvailable = camera.available
        cameraDenied = camera.denied
    }

    func start() {
        stopped = false
        camera.onDenied = { [weak self] in
            self?.cameraAvailable = false
            self?.cameraDenied = true
        }
        matcher.onMatch = { [weak self] card in Task { await self?.add(card) } }
        camera.onText = { [weak self] lines in self?.matcher.see(lines) }
        camera.start()
        ticker = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.matcher.tick() }
        }
    }

    func stop() {
        stopped = true
        ticker?.invalidate()
        camera.stop()
    }

    private func add(_ card: Card) async {
        // Lookups still in flight when the scanner closes must not save anything.
        guard !stopped else { return }
        let finish = card.finishes.contains("normal") ? "normal" : card.finishes.first ?? "normal"
        let body = mode == .binder
            ? CopyIn(cardId: card.id, finish: finish, ownerId: nil, deckId: nil, qty: 1, unassigned: true)
            : CopyIn(cardId: card.id, finish: finish, ownerId: me, deckId: nil, qty: 1)
        do {
            let copy: Copy = try await API.shared.post("copies", body)
            added.append(Added(copyId: copy.id, name: card.name))
            count += 1
            error = nil
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } catch {
            self.error = "Couldn't add \(card.name): \(error.localizedDescription)"
        }
    }

    func undo() async {
        guard !undoing, let last = added.last else { return }
        undoing = true
        defer { undoing = false }
        do {
            try await API.shared.delete("copies/\(last.copyId)", query: ["qty": "1"])
            added.removeLast()
            count -= 1
            error = nil
        } catch { self.error = "Couldn't undo: \(error.localizedDescription)" }
    }
}

/// Back camera feeding on-device Vision text recognition, at most one frame in flight.
final class Camera: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate, @unchecked Sendable {
    let session = AVCaptureSession()
    private(set) var available = false
    private(set) var denied = false
    var onText: @MainActor ([String]) -> Void = { _ in }
    var onDenied: @MainActor () -> Void = {}

    private let queue = DispatchQueue(label: "scan.camera")
    private var busy = false
    private var configured = false
    private lazy var request: VNRecognizeTextRequest = {
        let r = VNRecognizeTextRequest()
        r.recognitionLevel = .accurate
        r.usesLanguageCorrection = false
        r.minimumTextHeight = 0.012
        return r
    }()

    override init() {
        super.init()
        let status = AVCaptureDevice.authorizationStatus(for: .video)
        denied = status == .denied || status == .restricted
        available = !denied && AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) != nil
    }

    func start() {
        guard available else { return }
        AVCaptureDevice.requestAccess(for: .video) { ok in
            guard ok else {
                Task { @MainActor in
                    self.available = false
                    self.denied = true
                    self.onDenied()
                }
                return
            }
            self.queue.async {
                self.configure()
                if !self.session.isRunning { self.session.startRunning() }
            }
        }
    }

    func stop() {
        queue.async { if self.session.isRunning { self.session.stopRunning() } }
    }

    private func configure() {
        guard !configured,
              let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: device) else { return }
        configured = true
        session.beginConfiguration()
        session.sessionPreset = .hd1920x1080
        if session.canAddInput(input) { session.addInput(input) }
        let output = AVCaptureVideoDataOutput()
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: queue)
        if session.canAddOutput(output) { session.addOutput(output) }
        session.commitConfiguration()
        if (try? device.lockForConfiguration()) != nil {
            if device.isFocusModeSupported(.continuousAutoFocus) { device.focusMode = .continuousAutoFocus }
            device.unlockForConfiguration()
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard !busy, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        busy = true
        defer { busy = false }
        // Portrait phone: the back camera's buffers are rotated 90° clockwise.
        try? VNImageRequestHandler(cvPixelBuffer: pixels, orientation: .right).perform([request])
        let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        Task { @MainActor in self.onText(lines) }
    }
}

struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession

    final class PreviewView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var preview: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    }

    func makeUIView(context: Context) -> PreviewView {
        let v = PreviewView()
        v.preview.session = session
        v.preview.videoGravity = .resizeAspectFill
        return v
    }

    func updateUIView(_ uiView: PreviewView, context: Context) {}
}
