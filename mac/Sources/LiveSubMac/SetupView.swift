import AppKit
import SwiftUI

/// Trang "Cài đặt model & giọng đọc": chọn thư mục lưu, tích chọn mục cần dùng, app tự tải và cài.
struct SetupView: View {
    @ObservedObject var setup: SetupManager
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Cài đặt model & giọng đọc").font(.title2.bold())
                Text("Tích chọn mục muốn dùng, app tự tải và cài, không cần làm gì thêm. Cần mạng trong lúc tải; tải xong dùng offline hoàn toàn.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }

            GroupBox {
                VStack(alignment: .leading, spacing: 8) {
                    Label("Thư mục lưu dữ liệu", systemImage: "folder").font(.headline)
                    Text(setup.root.path)
                        .font(.callout.monospaced()).textSelection(.enabled)
                        .lineLimit(2).truncationMode(.middle)
                    HStack {
                        Button("Chọn thư mục…") { setup.chooseFolder() }.disabled(setup.busy)
                        Button("Mở trong Finder") {
                            try? FileManager.default.createDirectory(at: setup.root, withIntermediateDirectories: true)
                            NSWorkspace.shared.activateFileViewerSelecting([setup.root])
                        }
                        Spacer()
                        Text("Ổ đĩa còn trống: \(formatBytes(setup.freeBytes))").foregroundStyle(.secondary)
                    }
                }
                .padding(6)
            }

            VStack(spacing: 10) {
                ForEach(SetupItem.allCases) { item in
                    SetupRow(item: item, setup: setup)
                }
            }

            if setup.busy && !setup.lastLine.isEmpty {
                Text(setup.lastLine).font(.caption.monospaced()).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.tail)
            }

            Divider()
            HStack {
                let need = setup.neededBytes
                let enough = need < setup.freeBytes
                if need > 0 {
                    Text("Cần tải khoảng \(formatBytes(need))")
                        .foregroundStyle(enough ? Color.secondary : Color.red)
                    if !enough { Text("— ổ đĩa không đủ chỗ").foregroundStyle(.red) }
                } else if setup.allInstalled {
                    Label("Đã cài đủ tất cả", systemImage: "checkmark.seal.fill").foregroundStyle(.green)
                }
                Spacer()
                if setup.busy {
                    Button("Dừng tải") { setup.cancel() }
                } else {
                    Button("Đóng") { dismiss() }.keyboardShortcut(.cancelAction)
                }
                Button("Tải và cài đặt") { setup.install() }
                    .buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
                    .disabled(setup.busy || need == 0 || !enough)
            }
        }
        .padding(24)
        .frame(width: 620)
    }
}

private struct SetupRow: View {
    let item: SetupItem
    @ObservedObject var setup: SetupManager

    var body: some View {
        let state = setup.states[item] ?? .notInstalled
        HStack(alignment: .top, spacing: 12) {
            Toggle("", isOn: Binding(
                get: { state == .installed || setup.selected.contains(item) },
                set: { on in if on { setup.selected.insert(item) } else { setup.selected.remove(item) } }
            ))
            .toggleStyle(.checkbox).labelsHidden()
            .disabled(setup.busy || state == .installed)

            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(item.title).font(.headline)
                    Spacer()
                    switch state {
                    case .installed:
                        Label("Đã cài", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                    case .notInstalled:
                        Text("~\(formatBytes(item.bytes))").foregroundStyle(.secondary)
                    case .working:
                        ProgressView().controlSize(.small)
                    case .failed:
                        Label("Lỗi", systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red)
                    }
                }
                Text(item.detail).font(.callout).foregroundStyle(.secondary)
                switch state {
                case .working(let text, let fraction):
                    if let fraction { ProgressView(value: fraction) }
                    Text(text).font(.caption).foregroundStyle(.secondary)
                case .failed(let msg):
                    Text(msg + " Bấm \"Tải và cài đặt\" để thử lại.").font(.caption).foregroundStyle(.red)
                        .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                default:
                    EmptyView()
                }
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.primary.opacity(0.04)))
    }
}
