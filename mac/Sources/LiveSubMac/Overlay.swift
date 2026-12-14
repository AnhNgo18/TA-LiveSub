#if canImport(LiveSubCore)
import LiveSubCore
#endif
import AppKit
import SwiftUI

/// Khung phụ đề nổi, luôn nằm trên cùng, kéo thả và đổi kích thước được.
final class OverlayController: ObservableObject {
    @Published private(set) var isVisible = false
    private var panel: NSPanel?

    func toggle(engine: TranslatorEngine, settings: AppSettings) {
        isVisible ? hide() : show(engine: engine, settings: settings)
    }

    func show(engine: TranslatorEngine, settings: AppSettings) {
        if panel == nil {
            let p = NSPanel(
                contentRect: NSRect(x: 0, y: 0, width: 900, height: 160),
                styleMask: [.titled, .resizable, .closable, .fullSizeContentView, .nonactivatingPanel, .utilityWindow],
                backing: .buffered, defer: false
            )
            p.title = "TA-LiveSub"
            p.titleVisibility = .hidden
            p.titlebarAppearsTransparent = true
            p.isMovableByWindowBackground = true
            p.level = .floating
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = false
            p.hidesOnDeactivate = false
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            p.contentView = NSHostingView(rootView: OverlayView().environmentObject(engine).environmentObject(settings))
            if let screen = NSScreen.main {
                let f = screen.visibleFrame
                p.setFrameOrigin(NSPoint(x: f.midX - 450, y: f.minY + 60))
            }
            NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: p, queue: .main) { [weak self] _ in
                self?.isVisible = false
            }
            panel = p
        }
        panel?.orderFrontRegardless()
        isVisible = true
    }

    func hide() {
        panel?.orderOut(nil)
        isVisible = false
    }
}

struct OverlayView: View {
    @EnvironmentObject var engine: TranslatorEngine
    @EnvironmentObject var settings: AppSettings

    var body: some View {
        VStack(spacing: 6) {
            if settings.showOriginal && !engine.currentOriginal.isEmpty {
                Text(engine.currentOriginal)
                    .font(.system(size: settings.overlayFontSize * 0.55))
                    .foregroundStyle(.white.opacity(0.7))
                    .lineLimit(2)
            }
            Text(engine.currentTranslation.isEmpty ? "…" : engine.currentTranslation)
                .font(.system(size: settings.overlayFontSize, weight: .semibold))
                .foregroundStyle(.white)
                .shadow(color: .black, radius: 2)
                .lineLimit(4)
                .minimumScaleFactor(0.5)
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RoundedRectangle(cornerRadius: 14).fill(Color.black.opacity(settings.overlayOpacity)))
    }
}
