import AppKit
import AVFoundation
import CoreImage
import ImageIO
import ScreenCaptureKit

struct VideoSource: Identifiable, Hashable {
    enum Kind: Hashable { case camera, display, window }
    let id: String
    let name: String
    let kind: Kind
}

struct AudioSource: Identifiable, Hashable {
    let id: String
    let name: String
}

enum CaptureError: LocalizedError {
    case noSource, deviceNotFound, cannotAddInput, permissionDenied(String), displayNotFound, windowNotFound

    var errorDescription: String? {
        switch self {
        case .noSource: return "Chưa chọn nguồn hình"
        case .deviceNotFound: return "Không tìm thấy thiết bị (đã rút capture card?)"
        case .cannotAddInput: return "Không mở được thiết bị"
        case .permissionDenied(let what): return "Chưa cấp quyền \(what) trong Cài đặt hệ thống > Quyền riêng tư"
        case .displayNotFound: return "Không tìm thấy màn hình (cần cấp quyền Ghi màn hình rồi mở lại app)"
        case .windowNotFound: return "Cửa sổ đã đóng hoặc thu nhỏ. Bấm ↻ rồi chọn lại cửa sổ"
        }
    }
}

/// Lấy hình + tiếng từ capture card / camera / iPhone (Continuity Camera) hoặc từ chính màn hình Mac.
final class CaptureManager: NSObject, ObservableObject {
    @Published var videoSources: [VideoSource] = []
    @Published var audioSources: [AudioSource] = []
    @Published var preview: CGImage?
    @Published var isCapturing = false
    @Published var frameSize: CGSize = .zero
    /// Danh sách cửa sổ cần quyền Ghi màn hình mới đọc được.
    @Published var windowsNeedPermission = false

    var onVideoFrame: ((CVPixelBuffer) -> Void)?
    var onAudio: ((CMSampleBuffer) -> Void)?

    private var session: AVCaptureSession?
    private var stream: SCStream?
    private let videoQueue = DispatchQueue(label: "livesub.video", qos: .userInitiated)
    private let audioQueue = DispatchQueue(label: "livesub.audio", qos: .userInitiated)
    private let ciContext = CIContext(options: [.useSoftwareRenderer: false])
    private var lastPreview: CFAbsoluteTime = 0
    // Màn hình/cửa sổ đứng yên thì ScreenCaptureKit không gửi khung mới:
    // giữ khung cuối và tự đưa lại cho OCR theo nhịp.
    private var lastPixelBuffer: CVPixelBuffer?
    private var lastFrameTime: CFAbsoluteTime = 0
    private var repeatTimer: DispatchSourceTimer?
    private var lastCopyTime: CFAbsoluteTime = 0

    private func copyBuffer(_ src: CVPixelBuffer) -> CVPixelBuffer? {
        var dst: CVPixelBuffer?
        let attrs = [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary
        CVPixelBufferCreate(nil, CVPixelBufferGetWidth(src), CVPixelBufferGetHeight(src),
                            kCVPixelFormatType_32BGRA, attrs, &dst)
        guard let dst else { return nil }
        ciContext.render(CIImage(cvPixelBuffer: src), to: dst)
        return dst
    }

    private var deviceObservers: [NSObjectProtocol] = []

    override init() {
        super.init()
        // Tự làm mới danh sách khi cắm/rút capture card, bật OBS Virtual Camera, iPhone…
        for name in [AVCaptureDevice.wasConnectedNotification, AVCaptureDevice.wasDisconnectedNotification] {
            deviceObservers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.refreshSources()
            })
        }
    }

    func refreshSources() {
        let cams = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.external, .builtInWideAngleCamera, .continuityCamera],
            mediaType: .video, position: .unspecified
        ).devices
        var list = cams.map { VideoSource(id: "cam:\($0.uniqueID)", name: "📷 \($0.localizedName)", kind: .camera) }
        for screen in NSScreen.screens {
            if let num = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber {
                list.append(VideoSource(id: "display:\(num.uint32Value)", name: "🖥 Màn hình Mac: \(screen.localizedName)", kind: .display))
            }
        }
        // Giữ lại danh sách cửa sổ cũ cho tới khi quét xong.
        videoSources = list + videoSources.filter { $0.kind == .window }
        Task { await loadWindows(base: list) }

        let mics = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.microphone, .external],
            mediaType: .audio, position: .unspecified
        ).devices
        audioSources = [AudioSource(id: "", name: "Theo nguồn hình (âm thanh Mac nếu chọn màn hình)")]
            + mics.map { AudioSource(id: $0.uniqueID, name: "🎙 \($0.localizedName)") }
    }

    /// Liệt kê các cửa sổ đang mở (giống "Window Capture" của OBS).
    private func loadWindows(base: [VideoSource]) async {
        guard CGPreflightScreenCaptureAccess() else {
            await MainActor.run { windowsNeedPermission = true; videoSources = base }
            return
        }
        guard let content = try? await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true) else { return }
        let myID = Bundle.main.bundleIdentifier
        let skipApps: Set<String> = ["com.apple.dock", "com.apple.controlcenter", "com.apple.WindowManager",
                                     "com.apple.notificationcenterui", "com.apple.Spotlight", "com.apple.talagent"]
        let windows = content.windows
            .filter { w in
                guard w.windowLayer == 0, w.frame.width >= 200, w.frame.height >= 120,
                      let app = w.owningApplication else { return false }
                return app.bundleIdentifier != myID && !skipApps.contains(app.bundleIdentifier)
            }
            .map { w -> VideoSource in
                let app = w.owningApplication?.applicationName ?? "?"
                var title = (w.title ?? "").trimmingCharacters(in: .whitespaces)
                if title.count > 50 { title = String(title.prefix(50)) + "…" }
                let name = title.isEmpty || title == app ? "🪟 \(app)" : "🪟 \(app) — \(title)"
                return VideoSource(id: "window:\(w.windowID)", name: name, kind: .window)
            }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        await MainActor.run {
            windowsNeedPermission = false
            videoSources = base + windows
        }
    }

    func start(sourceID: String, audioID: String, captureAudio: Bool) async throws {
        await stop()
        if sourceID.hasPrefix("cam:") {
            try await startCamera(uniqueID: String(sourceID.dropFirst(4)), audioID: audioID, captureAudio: captureAudio)
        } else if sourceID.hasPrefix("display:"), let id = UInt32(sourceID.dropFirst(8)) {
            try await startDisplay(displayID: id, audioID: audioID, captureAudio: captureAudio)
        } else if sourceID.hasPrefix("window:"), let id = UInt32(sourceID.dropFirst(7)) {
            try await startWindow(windowID: id, audioID: audioID, captureAudio: captureAudio)
        } else {
            throw CaptureError.noSource
        }
        let t = DispatchSource.makeTimerSource(queue: videoQueue)
        t.schedule(deadline: .now() + 0.25, repeating: 0.25)
        t.setEventHandler { [weak self] in
            guard let self, let pb = self.lastPixelBuffer,
                  CFAbsoluteTimeGetCurrent() - self.lastFrameTime > 0.25 else { return }
            self.onVideoFrame?(pb)
        }
        t.resume()
        repeatTimer = t
        await MainActor.run { isCapturing = true }
    }

    func stop() async {
        repeatTimer?.cancel()
        repeatTimer = nil
        videoQueue.sync { lastPixelBuffer = nil }
        if let s = session {
            videoQueue.sync { s.stopRunning() }
            session = nil
        }
        if let st = stream {
            try? await st.stopCapture()
            stream = nil
        }
        await MainActor.run {
            isCapturing = false
            preview = nil
            frameSize = .zero
        }
    }

    // MARK: - Camera / capture card

    private func startCamera(uniqueID: String, audioID: String, captureAudio: Bool) async throws {
        guard await AVCaptureDevice.requestAccess(for: .video) else { throw CaptureError.permissionDenied("Camera") }
        guard let device = AVCaptureDevice(uniqueID: uniqueID) else { throw CaptureError.deviceNotFound }

        let s = AVCaptureSession()
        s.beginConfiguration()
        // Gắn thiết bị trước, rồi mới chọn độ phân giải nó hỗ trợ
        // (camera FaceTime 720p sẽ bị từ chối nếu đặt 1080p trước).
        s.sessionPreset = .high
        let input = try AVCaptureDeviceInput(device: device)
        guard s.canAddInput(input) else { throw CaptureError.cannotAddInput }
        s.addInput(input)
        if s.canSetSessionPreset(.hd1920x1080) { s.sessionPreset = .hd1920x1080 }

        let out = AVCaptureVideoDataOutput()
        out.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        out.alwaysDiscardsLateVideoFrames = true
        out.setSampleBufferDelegate(self, queue: videoQueue)
        if s.canAddOutput(out) { s.addOutput(out) }

        if captureAudio {
            guard await AVCaptureDevice.requestAccess(for: .audio) else { throw CaptureError.permissionDenied("Micro") }
            // Không chọn mic riêng thì thử dùng tiếng của chính capture card (thường có cùng tên).
            let audioDevice: AVCaptureDevice? = audioID.isEmpty
                ? AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone, .external], mediaType: .audio, position: .unspecified)
                    .devices.first(where: { $0.localizedName == device.localizedName })
                : AVCaptureDevice(uniqueID: audioID)
            if let ad = audioDevice, let ain = try? AVCaptureDeviceInput(device: ad), s.canAddInput(ain) {
                s.addInput(ain)
                let aout = AVCaptureAudioDataOutput()
                aout.setSampleBufferDelegate(self, queue: audioQueue)
                if s.canAddOutput(aout) { s.addOutput(aout) }
            } else {
                throw CaptureError.permissionDenied("âm thanh: hãy chọn thiết bị âm thanh của capture card ở mục Âm thanh")
            }
        }
        s.commitConfiguration()
        session = s
        videoQueue.async { s.startRunning() }
    }

    // MARK: - Màn hình Mac (ScreenCaptureKit)

    private func shareableContent() async throws -> SCShareableContent {
        // Đăng ký đúng bản app hiện tại vào danh sách Ghi màn hình của macOS.
        if !CGPreflightScreenCaptureAccess() {
            CGRequestScreenCaptureAccess()
            throw CaptureError.permissionDenied("Ghi màn hình: bật LiveSub trong danh sách rồi tắt (⌘Q) và mở lại app")
        }
        do {
            return try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        } catch {
            throw CaptureError.permissionDenied("Ghi màn hình (\(error.localizedDescription))")
        }
    }

    private func startDisplay(displayID: UInt32, audioID: String, captureAudio: Bool) async throws {
        let content = try await shareableContent()
        guard let display = content.displays.first(where: { $0.displayID == displayID }) else { throw CaptureError.displayNotFound }
        // Không chụp cửa sổ của chính app, tránh OCR lại phụ đề của mình.
        let me = content.applications.filter { $0.bundleIdentifier == Bundle.main.bundleIdentifier }
        let filter = SCContentFilter(display: display, excludingApplications: me, exceptingWindows: [])
        try await startStream(filter: filter, audioID: audioID, captureAudio: captureAudio)
    }

    /// Chụp riêng một cửa sổ: vẫn lấy được hình khi cửa sổ bị che bởi cửa sổ khác.
    private func startWindow(windowID: UInt32, audioID: String, captureAudio: Bool) async throws {
        let content = try await shareableContent()
        guard let window = content.windows.first(where: { $0.windowID == windowID }) else { throw CaptureError.windowNotFound }
        let filter = SCContentFilter(desktopIndependentWindow: window)
        try await startStream(filter: filter, audioID: audioID, captureAudio: captureAudio)
    }

    private func startStream(filter: SCContentFilter, audioID: String, captureAudio: Bool) async throws {
        let cfg = SCStreamConfiguration()
        let scale = Double(filter.pointPixelScale)
        cfg.width = max(2, min(Int(filter.contentRect.width * scale), 3840))
        cfg.height = max(2, min(Int(filter.contentRect.height * scale), 2160))
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: 10)
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.showsCursor = false
        cfg.queueDepth = 4
        let useSystemAudio = captureAudio && audioID.isEmpty
        if useSystemAudio {
            cfg.capturesAudio = true
            cfg.excludesCurrentProcessAudio = true
            cfg.sampleRate = 48000
            cfg.channelCount = 1
        }

        let st = SCStream(filter: filter, configuration: cfg, delegate: self)
        try st.addStreamOutput(self, type: .screen, sampleHandlerQueue: videoQueue)
        if useSystemAudio { try st.addStreamOutput(self, type: .audio, sampleHandlerQueue: audioQueue) }
        try await st.startCapture()
        stream = st

        // Chọn mic riêng khi đang chụp màn hình / cửa sổ.
        if captureAudio && !audioID.isEmpty {
            guard await AVCaptureDevice.requestAccess(for: .audio) else { throw CaptureError.permissionDenied("Micro") }
            guard let ad = AVCaptureDevice(uniqueID: audioID) else { throw CaptureError.deviceNotFound }
            let s = AVCaptureSession()
            let ain = try AVCaptureDeviceInput(device: ad)
            guard s.canAddInput(ain) else { throw CaptureError.cannotAddInput }
            s.addInput(ain)
            let aout = AVCaptureAudioDataOutput()
            aout.setSampleBufferDelegate(self, queue: audioQueue)
            if s.canAddOutput(aout) { s.addOutput(aout) }
            session = s
            videoQueue.async { s.startRunning() }
        }
    }

    // MARK: - Khung hình

    private func handle(pixelBuffer: CVPixelBuffer) {
        lastFrameTime = CFAbsoluteTimeGetCurrent()
        onVideoFrame?(pixelBuffer)
        // Hệ thống tái sử dụng vùng nhớ của khung hình, nên phải giữ BẢN SAO
        // để quét lại khi màn hình đứng yên (tối đa 4 lần/giây).
        if lastFrameTime - lastCopyTime > 0.25, let copy = copyBuffer(pixelBuffer) {
            lastCopyTime = lastFrameTime
            lastPixelBuffer = copy
        }
        let now = CFAbsoluteTimeGetCurrent()
        guard now - lastPreview > 0.12 else { return }
        lastPreview = now
        let ci = CIImage(cvPixelBuffer: pixelBuffer)
        let w = ci.extent.width
        let scale = min(1, 960 / max(w, 1))
        let small = ci.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        guard let cg = ciContext.createCGImage(small, from: small.extent) else { return }
        // Chế độ kiểm tra: LIVESUB_DUMP=/đường/dẫn.png để lưu khung hình đang chụp.
        if let dump = ProcessInfo.processInfo.environment["LIVESUB_DUMP"],
           let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: dump) as CFURL, "public.png" as CFString, 1, nil) {
            CGImageDestinationAddImage(dest, cg, nil)
            CGImageDestinationFinalize(dest)
        }
        let size = CGSize(width: CVPixelBufferGetWidth(pixelBuffer), height: CVPixelBufferGetHeight(pixelBuffer))
        DispatchQueue.main.async {
            self.preview = cg
            if self.frameSize != size { self.frameSize = size }
        }
    }
}

extension CaptureManager: AVCaptureVideoDataOutputSampleBufferDelegate, AVCaptureAudioDataOutputSampleBufferDelegate {
    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        if output is AVCaptureAudioDataOutput {
            onAudio?(sampleBuffer)
        } else if let pb = CMSampleBufferGetImageBuffer(sampleBuffer) {
            handle(pixelBuffer: pb)
        }
    }
}

extension CaptureManager: SCStreamOutput, SCStreamDelegate {
    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard sampleBuffer.isValid else { return }
        switch type {
        case .screen:
            if let pb = CMSampleBufferGetImageBuffer(sampleBuffer) { handle(pixelBuffer: pb) }
        case .audio:
            onAudio?(sampleBuffer)
        default:
            break
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        DispatchQueue.main.async { self.isCapturing = false }
    }
}
