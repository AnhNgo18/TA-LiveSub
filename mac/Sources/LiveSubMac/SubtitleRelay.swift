import Darwin
import Foundation
import Network

/// Gửi phụ đề qua mạng nội bộ sang máy khác (app "TA-LiveSub Overlay" trên Windows chơi game).
///
/// - TCP cổng 47800: mỗi dòng một gói JSON. Máy nhận gửi `{"type":"hello","code":"1234","name":"PC"}`,
///   đúng mã ghép nối thì được nhận phụ đề (`sub`), kiểu chữ + vị trí khung vàng (`style`), xoá (`clear`).
/// - UDP cổng 47801: máy nhận hỏi "TA-LIVESUB?" (broadcast) → Mac trả lời tên máy + cổng, khỏi gõ IP.
/// Chỉ gửi chữ (vài trăm byte mỗi câu) nên không ảnh hưởng tốc độ OCR/dịch.
final class SubtitleRelay: ObservableObject {
    static let tcpPort: UInt16 = 47800
    static let udpPort: UInt16 = 47801

    @Published private(set) var isRunning = false
    @Published private(set) var clients: [String] = []
    @Published private(set) var lastError = ""
    /// Mã ghép nối 4 số: máy cùng mạng không biết mã thì không nhận được phụ đề.
    let code: String

    private let queue = DispatchQueue(label: "livesub.relay")
    private var listener: NWListener?
    private var sessions: [ObjectIdentifier: Session] = [:]
    private var udpSocket: Int32 = -1
    private var lastStyle: [String: Any]?
    private var lastSub: [String: Any]?
    private var pendingPartial: [String: Any]?
    private var partialScheduled = false

    private final class Session {
        let conn: NWConnection
        var buffer = Data()
        var name: String?
        var authed = false
        init(_ c: NWConnection) { conn = c }
    }

    init() {
        if let saved = UserDefaults.standard.string(forKey: "relayCode"), saved.count == 4 {
            code = saved
        } else {
            code = String(format: "%04d", Int.random(in: 0...9999))
            UserDefaults.standard.set(code, forKey: "relayCode")
        }
    }

    static var hostName: String { Host.current().localizedName ?? "MacBook" }

    /// Địa chỉ IPv4 trong mạng nhà (để hiện cho người dùng nếu cần gõ tay).
    static func localAddresses() -> [String] {
        var out: [String] = []
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0, let first = ifaddr else { return [] }
        defer { freeifaddrs(ifaddr) }
        for p in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let ifa = p.pointee
            guard let addr = ifa.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET),
                  (ifa.ifa_flags & UInt32(IFF_LOOPBACK)) == 0, (ifa.ifa_flags & UInt32(IFF_UP)) != 0 else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            if getnameinfo(addr, socklen_t(addr.pointee.sa_len), &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST) == 0 {
                let ip = String(cString: host)
                if !ip.hasPrefix("169.254") { out.append(ip) }
            }
        }
        return out
    }

    // MARK: - Bật / tắt

    func start() {
        queue.async {
            guard self.listener == nil else { return }
            do {
                let params = NWParameters.tcp
                params.allowLocalEndpointReuse = true
                let l = try NWListener(using: params, on: NWEndpoint.Port(rawValue: Self.tcpPort)!)
                l.newConnectionHandler = { [weak self] c in self?.accept(c) }
                l.stateUpdateHandler = { [weak self] st in
                    if case .failed(let e) = st { self?.publishError("Không mở được cổng \(Self.tcpPort): \(e)") }
                }
                l.start(queue: self.queue)
                self.listener = l
                self.startDiscovery()
                DispatchQueue.main.async { self.isRunning = true; self.lastError = "" }
            } catch {
                self.publishError("Không bật được máy chủ phụ đề: \(error.localizedDescription)")
            }
        }
    }

    func stop() {
        queue.async {
            self.listener?.cancel()
            self.listener = nil
            for s in self.sessions.values { s.conn.cancel() }
            self.sessions.removeAll()
            if self.udpSocket >= 0 {
                shutdown(self.udpSocket, SHUT_RDWR)   // đánh thức luồng đang chờ recvfrom
                Darwin.close(self.udpSocket)
                self.udpSocket = -1
            }
            DispatchQueue.main.async { self.isRunning = false; self.clients = [] }
        }
    }

    private func publishError(_ s: String) {
        DispatchQueue.main.async { self.lastError = s }
    }

    // MARK: - Gửi

    /// Phụ đề đang hiện. `final = false`: bản dịch đang chạy dần (gửi tối đa ~12 lần/giây).
    func sendSubtitle(original: String, translation: String, final: Bool) {
        let msg: [String: Any] = ["type": "sub", "original": original, "translation": translation, "final": final]
        queue.async {
            self.lastSub = msg
            if final {
                self.pendingPartial = nil
                self.broadcast(msg)
                return
            }
            self.pendingPartial = msg
            guard !self.partialScheduled else { return }
            self.partialScheduled = true
            self.queue.asyncAfter(deadline: .now() + 0.08) {
                self.partialScheduled = false
                if let p = self.pendingPartial { self.pendingPartial = nil; self.broadcast(p) }
            }
        }
    }

    /// Kiểu chữ và vị trí khung vàng (0…1, gốc trên-trái) để máy nhận đặt phụ đề đè đúng chỗ sub gốc.
    func sendStyle(fontSize: Double, opacity: Double, showOriginal: Bool, roi: CGRect) {
        let msg: [String: Any] = ["type": "style", "fontSize": fontSize, "opacity": opacity, "showOriginal": showOriginal,
                                  "roi": [roi.minX, roi.minY, roi.width, roi.height]]
        queue.async {
            if let last = self.lastStyle, NSDictionary(dictionary: last).isEqual(to: msg) { return }
            self.lastStyle = msg
            self.broadcast(msg)
        }
    }

    func clear() {
        queue.async {
            self.lastSub = nil
            self.broadcast(["type": "clear"])
        }
    }

    private func broadcast(_ msg: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        let line = data + Data("\n".utf8)
        for s in sessions.values where s.authed {
            s.conn.send(content: line, completion: .contentProcessed { _ in })
        }
    }

    private func send(_ msg: [String: Any], to s: Session) {
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        s.conn.send(content: data + Data("\n".utf8), completion: .contentProcessed { _ in })
    }

    // MARK: - Kết nối

    private func accept(_ c: NWConnection) {
        let s = Session(c)
        let id = ObjectIdentifier(s)
        sessions[id] = s
        c.stateUpdateHandler = { [weak self] st in
            switch st {
            case .failed, .cancelled:
                self?.queue.async { self?.sessions.removeValue(forKey: id); self?.publishClients() }
            default: break
            }
        }
        c.start(queue: queue)
        receive(s, id: id)
        // Không chào hỏi trong 10 giây thì đóng.
        queue.asyncAfter(deadline: .now() + 10) { if !s.authed { c.cancel() } }
    }

    private func receive(_ s: Session, id: ObjectIdentifier) {
        s.conn.receive(minimumIncompleteLength: 1, maximumLength: 16_384) { [weak self] data, _, done, err in
            guard let self else { return }
            if let data { s.buffer.append(data) }
            while let nl = s.buffer.firstIndex(of: 0x0A) {
                let line = s.buffer[s.buffer.startIndex..<nl]
                s.buffer.removeSubrange(s.buffer.startIndex...nl)
                self.handle(line, from: s)
            }
            if s.buffer.count > 65_536 { s.conn.cancel(); return }
            if done || err != nil { s.conn.cancel(); return }
            self.receive(s, id: id)
        }
    }

    private func handle(_ line: Data, from s: Session) {
        guard let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
              let type = obj["type"] as? String else { return }
        switch type {
        case "hello":
            guard (obj["code"] as? String) == code else {
                send(["type": "denied", "reason": "Sai mã ghép nối"], to: s)
                queue.asyncAfter(deadline: .now() + 0.2) { s.conn.cancel() }
                return
            }
            s.authed = true
            s.name = (obj["name"] as? String).map { String($0.prefix(40)) } ?? "Máy Windows"
            send(["type": "welcome", "name": Self.hostName], to: s)
            if let st = lastStyle { send(st, to: s) }
            if let sub = lastSub { send(sub, to: s) }
            publishClients()
        case "ping":
            send(["type": "pong"], to: s)
        default:
            break
        }
    }

    private func publishClients() {
        let names = sessions.values.filter(\.authed).compactMap(\.name).sorted()
        DispatchQueue.main.async { self.clients = names }
    }

    // MARK: - Tự dò tìm (UDP)

    private func startDiscovery() {
        let fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard fd >= 0 else { return }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        setsockopt(fd, SOL_SOCKET, SO_REUSEPORT, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = Self.udpPort.bigEndian
        addr.sin_addr.s_addr = INADDR_ANY
        let ok = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard ok == 0 else {
            Darwin.close(fd)
            publishError("Cổng dò tìm \(Self.udpPort) đang bận; máy Windows có thể cần gõ địa chỉ IP.")
            return
        }
        udpSocket = fd
        let reply = (try? JSONSerialization.data(withJSONObject: [
            "type": "here", "app": "TA-LiveSub", "name": Self.hostName, "port": Int(Self.tcpPort),
        ])) ?? Data()
        Thread.detachNewThread {
            var buf = [UInt8](repeating: 0, count: 512)
            while true {
                var from = sockaddr_in()
                var len = socklen_t(MemoryLayout<sockaddr_in>.size)
                let n = withUnsafeMutablePointer(to: &from) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { recvfrom(fd, &buf, buf.count, 0, $0, &len) }
                }
                if n <= 0 { return }   // socket đã đóng (tắt gửi phụ đề)
                guard String(decoding: buf[0..<n], as: UTF8.self).hasPrefix("TA-LIVESUB?") else { continue }
                _ = reply.withUnsafeBytes { raw in
                    withUnsafePointer(to: &from) {
                        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                            sendto(fd, raw.baseAddress, raw.count, 0, $0, len)
                        }
                    }
                }
            }
        }
    }
}
