import Foundation

/// Tự dò LM Studio trên máy này và các máy khác trong mạng nhà (port từ `talivesub/lan_lm.py` của bản Windows 2.5).
///
/// Máy chạy LM Studio: tab Developer → Start Server + bật "Serve on Local Network" (cổng mặc định 1234).
/// Mọi hàm đều chặn: gọi từ luồng nền.
public enum LanLM {
    public static let port = 1234
    public static let defaultURL = "http://localhost:\(port)/v1"
    public static let setupHint = "Trên máy chạy LM Studio: tab Developer → bật Start Server và \"Serve on Local Network\" "
        + "(cổng \(port)); hai máy cùng một mạng."

    public struct Model: Hashable {
        public let id: String
        public let loaded: Bool?   // nil = máy chủ không cho biết
    }

    public struct Found: Identifiable, Hashable {
        public let base: String      // http://192.168.1.20:1234 (chưa có /v1)
        public let models: Int
        public let isThisMac: Bool
        public var id: String { base }
        public var host: String { URL(string: base)?.host ?? base }
        public var url: String { base + "/v1" }
    }

    public struct LanError: LocalizedError {
        public let message: String
        public var http: Int?
        public var unreachable = false
        public var errorDescription: String? { message }
    }

    /// "192.168.1.20" / "192.168.1.20:1234" / "http://may-kia:1234/v1" → "http://192.168.1.20:1234/v1".
    public static func normalize(_ raw: String) -> String? {
        var s = raw.trimmingCharacters(in: .whitespaces)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = "http://" + s }
        guard let u = URLComponents(string: s), let host = u.host, !host.isEmpty,
              u.scheme == "http" || u.scheme == "https" else { return nil }
        return "\(u.scheme!)://\(host):\(u.port ?? port)/v1"
    }

    public static func baseOf(_ url: String) -> String {
        var u = url.trimmingCharacters(in: .whitespaces)
        while u.hasSuffix("/") { u.removeLast() }
        return u.hasSuffix("/v1") ? String(u.dropLast(3)) : u
    }

    public static func hostOf(_ url: String) -> String { URL(string: url)?.host ?? url }

    public static func isThisMac(_ host: String) -> Bool {
        ["localhost", "127.0.0.1", "::1"].contains(host) || RemoteDiscovery.localIPv4().contains(host)
    }

    static func getJSON(_ url: String, timeout: Double) throws -> [String: Any] {
        guard let u = URL(string: url) else { throw LanError(message: "Địa chỉ không hợp lệ") }
        var req = URLRequest(url: u, timeoutInterval: timeout)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        let sem = DispatchSemaphore(value: 0)
        var out: Result<[String: Any], LanError> = .failure(LanError(message: "Hết thời gian chờ", unreachable: true))
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = timeout
        cfg.timeoutIntervalForResource = timeout + 1
        cfg.waitsForConnectivity = false
        let session = URLSession(configuration: cfg)
        session.dataTask(with: req) { data, resp, err in
            defer { sem.signal() }
            if let err = err as? URLError {
                out = .failure(LanError(message: err.localizedDescription,
                                        unreachable: [.timedOut, .cannotConnectToHost, .cannotFindHost,
                                                      .networkConnectionLost, .notConnectedToInternet].contains(err.code)))
                return
            }
            if let h = resp as? HTTPURLResponse, h.statusCode >= 400 {
                out = .failure(LanError(message: "HTTP \(h.statusCode)", http: h.statusCode))
                return
            }
            let obj = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            out = obj.map { .success($0) } ?? .failure(LanError(message: "Máy kia trả lời nhưng không phải JSON"))
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 2)
        session.invalidateAndCancel()
        return try out.get()
    }

    /// Danh sách model. Ưu tiên API riêng của LM Studio (/api/v0/models: biết model nào đang nạp).
    public static func fetchModels(_ url: String, timeout: Double = 4) throws -> [Model] {
        let base = baseOf(url)
        do {
            if let data = try getJSON(base + "/api/v0/models", timeout: timeout)["data"] as? [[String: Any]] {
                return data.compactMap { m in
                    guard let id = m["id"] as? String, m["type"] as? String != "embeddings" else { return nil }
                    return Model(id: id, loaded: (m["state"] as? String).map { $0 == "loaded" })
                }
            }
        } catch let e as LanError {
            if e.http == 401 || e.http == 403 || e.unreachable { throw e }
        }
        guard let data = try getJSON(base + "/v1/models", timeout: timeout)["data"] as? [[String: Any]] else {
            throw LanError(message: "Máy kia trả lời nhưng không phải LM Studio / máy chủ OpenAI-compatible")
        }
        return data.compactMap { m in
            guard let id = m["id"] as? String, !id.lowercased().contains("embed") else { return nil }
            return Model(id: id, loaded: nil)
        }
    }

    public static func explain(_ error: Error, url: String) -> String {
        let host = hostOf(url)
        if let e = error as? LanError {
            if e.http == 401 || e.http == 403 {
                return "LM Studio ở máy kia đang bật yêu cầu API token: tắt nó (Developer → Server Settings)."
            }
            if e.unreachable { return "Không kết nối được \(host). \(setupHint)" }
        }
        return "Lỗi kết nối \(host): \(error.localizedDescription)"
    }

    /// Hỏi cổng 1234 của mọi máy cùng dải /24 với máy này (+ chính máy này). Mất vài giây.
    /// Máy khác xếp trước, máy này xếp sau cùng.
    public static func scan() -> [Found] {
        let mine = RemoteDiscovery.localIPv4()
        var targets = ["127.0.0.1"]
        for ip in mine {
            let prefix = ip.split(separator: ".").prefix(3).joined(separator: ".")
            for i in 1...254 { let t = "\(prefix).\(i)"; if !targets.contains(t) { targets.append(t) } }
        }
        var found: [Found] = []
        let lock = NSLock()
        let q = OperationQueue()
        q.maxConcurrentOperationCount = 64
        for ip in targets {
            q.addOperation {
                // Cổng 1234 không mở thì bỏ qua ngay, chỉ máy trả lời mới hỏi kỹ.
                guard let s = try? TCPSocket.connect(host: ip, port: UInt16(port), timeout: 0.6) else { return }
                s.close()
                let base = "http://\(ip):\(port)"
                guard let models = try? fetchModels(base, timeout: 3) else { return }
                lock.lock()
                found.append(Found(base: base, models: models.count, isThisMac: ip == "127.0.0.1" || mine.contains(ip)))
                lock.unlock()
            }
        }
        q.waitUntilAllOperationsAreFinished()
        // Máy này trả lời cả 127.0.0.1 lẫn IP LAN: giữ một.
        if found.contains(where: { $0.isThisMac && $0.host != "127.0.0.1" }) {
            found.removeAll { $0.host == "127.0.0.1" }
        }
        func key(_ ip: String) -> Int { ip.split(separator: ".").reduce(0) { $0 * 256 + (Int($1) ?? 0) } }
        return found.sorted { ($0.isThisMac ? 1 : 0, key($0.host)) < ($1.isThisMac ? 1 : 0, key($1.host)) }
    }
}
