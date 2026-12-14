import AVFoundation
import CoreMedia
import Foundation
import Speech

/// Nhận giọng nói liên tục bằng Apple Speech, tách câu khi người nói ngừng.
public final class SpeechTranscriber {
    public var onPartial: ((String) -> Void)?
    public var onSentence: ((String) -> Void)?
    public var onError: ((String) -> Void)?

    /// Ngừng nói bao lâu thì coi là hết câu.
    public var pauseThreshold: TimeInterval = 0.9
    /// Câu dài quá thì cắt luôn để không bị trễ.
    public var maxSentenceDuration: TimeInterval = 12

    private var recognizer: SFSpeechRecognizer?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private let lock = NSLock()
    private var partial = ""
    private var lastChange = Date()
    private var sentenceStart = Date()
    private var timer: DispatchSourceTimer?
    private let queue = DispatchQueue(label: "livesub.speech")
    private var generation = 0

    public init() {}

    public static func requestAuthorization() async -> Bool {
        await withCheckedContinuation { cont in
            SFSpeechRecognizer.requestAuthorization { cont.resume(returning: $0 == .authorized) }
        }
    }

    public func start(language: SourceLanguage) {
        stop()
        guard let rec = SFSpeechRecognizer(locale: Locale(identifier: language.speechLocale)), rec.isAvailable else {
            onError?("Không có bộ nhận giọng nói cho \(language.displayName)")
            return
        }
        recognizer = rec
        startTask()
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now() + 0.2, repeating: 0.2)
        t.setEventHandler { [weak self] in self?.tick() }
        t.resume()
        timer = t
    }

    public func stop() {
        timer?.cancel()
        timer = nil
        lock.lock()
        request?.endAudio()
        task?.cancel()
        request = nil
        task = nil
        partial = ""
        generation += 1
        lock.unlock()
    }

    public func append(_ sampleBuffer: CMSampleBuffer) {
        guard let pcm = Self.pcmBuffer(from: sampleBuffer) else { return }
        lock.lock()
        request?.append(pcm)
        lock.unlock()
    }

    private func startTask() {
        guard let rec = recognizer else { return }
        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        req.addsPunctuation = true
        if rec.supportsOnDeviceRecognition { req.requiresOnDeviceRecognition = true }

        lock.lock()
        generation += 1
        let gen = generation
        request = req
        partial = ""
        sentenceStart = Date()
        lock.unlock()

        task = rec.recognitionTask(with: req) { [weak self] result, error in
            guard let self else { return }
            self.queue.async {
                self.lock.lock()
                let current = self.generation == gen
                self.lock.unlock()
                guard current else { return }
                if let result {
                    let text = result.bestTranscription.formattedString
                    self.lock.lock()
                    if text != self.partial { self.partial = text; self.lastChange = Date() }
                    self.lock.unlock()
                    self.onPartial?(text)
                    if result.isFinal { self.flush() }
                } else if let error {
                    let ns = error as NSError
                    // 1110 = không nghe thấy giọng nói; chỉ cần khởi động lại.
                    if ns.code != 1110 && ns.code != 216 { self.onError?(error.localizedDescription) }
                    self.flush(force: true)
                }
            }
        }
    }

    private func tick() {
        lock.lock()
        let text = partial
        let idle = Date().timeIntervalSince(lastChange)
        let age = Date().timeIntervalSince(sentenceStart)
        lock.unlock()
        if !text.isEmpty && (idle > pauseThreshold || age > maxSentenceDuration) { flush() }
    }

    /// Chốt câu hiện tại, khởi động phiên nhận dạng mới.
    private func flush(force: Bool = false) {
        lock.lock()
        let text = partial.trimmingCharacters(in: .whitespacesAndNewlines)
        let oldReq = request
        let oldTask = task
        request = nil
        task = nil
        partial = ""
        lock.unlock()
        guard force || !text.isEmpty else { return }
        oldReq?.endAudio()
        oldTask?.cancel()
        if !text.isEmpty { onSentence?(text) }
        guard timer != nil else { return }
        if force {
            // Sau lỗi thì đợi một chút rồi mới thử lại, tránh vòng lặp lỗi liên tục.
            queue.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                guard let self, self.timer != nil else { return }
                self.startTask()
            }
        } else {
            startTask()
        }
    }

    static func pcmBuffer(from sb: CMSampleBuffer) -> AVAudioPCMBuffer? {
        guard let fd = CMSampleBufferGetFormatDescription(sb),
              let asbdPtr = CMAudioFormatDescriptionGetStreamBasicDescription(fd) else { return nil }
        var asbd = asbdPtr.pointee
        guard let format = AVAudioFormat(streamDescription: &asbd) else { return nil }
        let frames = AVAudioFrameCount(CMSampleBufferGetNumSamples(sb))
        guard frames > 0, let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames) else { return nil }
        buffer.frameLength = frames
        let status = CMSampleBufferCopyPCMDataIntoAudioBufferList(sb, at: 0, frameCount: Int32(frames), into: buffer.mutableAudioBufferList)
        return status == noErr ? buffer : nil
    }
}
