#if canImport(LiveSubCore)
import LiveSubCore
#endif
import SwiftUI

/// Cửa sổ "Giấy phép & ghi công": giấy phép của app (LICENSE) + THIRD_PARTY_NOTICES.md (model, giọng đọc, dịch vụ).
struct AboutView: View {
    @Environment(\.dismiss) private var dismiss

    private static func load(_ name: String) -> String {
        guard let url = Bundle.main.resourceURL?.appendingPathComponent(name),
              let s = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        return s
    }

    /// Markdown đơn giản: giữ xuống dòng, hiện chữ đậm và liên kết bấm được.
    private static func render(_ md: String) -> AttributedString {
        (try? AttributedString(markdown: md, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
            ?? AttributedString(md)
    }

    var body: some View {
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
        let notices = Self.load("THIRD_PARTY_NOTICES.md")
        let license = Self.load("LICENSE")
        VStack(alignment: .leading, spacing: 10) {
            Text("TA-LiveSub \(version) · Giấy phép & ghi công").font(.title3.weight(.semibold))
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Text(Self.render(notices.isEmpty ? "(Không tìm thấy THIRD_PARTY_NOTICES.md trong app.)" : notices))
                        .textSelection(.enabled)
                    if !license.isEmpty {
                        Divider()
                        Text("Giấy phép mã nguồn TA-LiveSub (LICENSE)").font(.headline)
                        Text(license).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.trailing, 8)
            }
            HStack {
                Spacer()
                Button("Đóng") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(18)
        .frame(width: 720, height: 600)
    }
}
