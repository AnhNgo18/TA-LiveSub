// Vẽ logo TA-LiveSub (1024×1024) ra PNG.
// Chạy qua tools/make_icon.sh để tạo Resources/AppIcon.icns.
import AppKit

let S: CGFloat = 1024
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon_1024.png"

func rgb(_ hex: UInt32, _ a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255,
            green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: a)
}

let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(S), pixelsHigh: Int(S),
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
let g = NSGraphicsContext(bitmapImageRep: rep)!
// Lật trục để toạ độ tính từ góc trên-trái (dễ hình dung như thiết kế).
let flipped = NSGraphicsContext(cgContext: g.cgContext, flipped: true)
NSGraphicsContext.current = flipped
let ctx = flipped.cgContext
ctx.translateBy(x: 0, y: S)
ctx.scaleBy(x: 1, y: -1)

// 1. Nền: ô vuông bo góc kiểu macOS, chuyển màu chàm → xanh ngọc.
let body = CGRect(x: 100, y: 100, width: 824, height: 824)
let bodyPath = CGPath(roundedRect: body, cornerWidth: 186, cornerHeight: 186, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: 14), blur: 28, color: NSColor.black.withAlphaComponent(0.35).cgColor)
ctx.addPath(bodyPath); ctx.setFillColor(rgb(0x1B1F4B).cgColor); ctx.fillPath()
ctx.restoreGState()

ctx.saveGState()
ctx.addPath(bodyPath); ctx.clip()
let bg = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                    colors: [rgb(0x2A1F6E).cgColor, rgb(0x1D4F9C).cgColor, rgb(0x0FA3A3).cgColor] as CFArray,
                    locations: [0, 0.55, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 100, y: 100), end: CGPoint(x: 924, y: 924), options: [])
// Ánh sáng nhẹ phía trên.
let shine = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                       colors: [NSColor.white.withAlphaComponent(0.18).cgColor, NSColor.white.withAlphaComponent(0).cgColor] as CFArray,
                       locations: [0, 1])!
ctx.drawLinearGradient(shine, start: CGPoint(x: 512, y: 100), end: CGPoint(x: 512, y: 520), options: [])
ctx.restoreGState()

// 2. Bong bóng thoại trắng có đuôi (lời thoại được dịch).
let bubble = CGRect(x: 196, y: 196, width: 632, height: 372)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: 10), blur: 24, color: NSColor.black.withAlphaComponent(0.28).cgColor)
ctx.beginTransparencyLayer(auxiliaryInfo: nil)
ctx.setFillColor(rgb(0xFFFFFF).cgColor)
ctx.addPath(CGPath(roundedRect: bubble, cornerWidth: 118, cornerHeight: 118, transform: nil)); ctx.fillPath()
let tail = CGMutablePath()
tail.move(to: CGPoint(x: 290, y: 520))
tail.addLine(to: CGPoint(x: 262, y: 640))
tail.addLine(to: CGPoint(x: 410, y: 548))
tail.closeSubpath()
ctx.addPath(tail); ctx.fillPath()
ctx.endTransparencyLayer()
ctx.restoreGState()

// 3. Chữ "TA" đậm, bo tròn, màu chàm.
var font = NSFont.systemFont(ofSize: 268, weight: .black)
if let d = font.fontDescriptor.withDesign(.rounded), let f = NSFont(descriptor: d, size: 268) { font = f }
let para = NSMutableParagraphStyle(); para.alignment = .center
let text = NSAttributedString(string: "TA", attributes: [
    .font: font, .foregroundColor: rgb(0x26206A), .kern: -6, .paragraphStyle: para,
])
let ts = text.size()
text.draw(in: CGRect(x: bubble.minX, y: bubble.midY - ts.height / 2 + 4, width: bubble.width, height: ts.height))

// 4. Chấm đỏ "LIVE" có viền trắng.
let dot = CGPoint(x: 800, y: 222)
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 30, color: rgb(0xFF3B5C, 0.9).cgColor)
ctx.setFillColor(rgb(0xFFFFFF).cgColor)
ctx.fillEllipse(in: CGRect(x: dot.x - 62, y: dot.y - 62, width: 124, height: 124))
ctx.restoreGState()
ctx.setFillColor(rgb(0xFF3B5C).cgColor)
ctx.fillEllipse(in: CGRect(x: dot.x - 44, y: dot.y - 44, width: 88, height: 88))

// 5. Hai dòng phụ đề: dòng vàng (như khung vàng chọn vùng OCR) và dòng trắng mờ.
let bar1 = CGRect(x: 236, y: 676, width: 552, height: 66)
ctx.addPath(CGPath(roundedRect: bar1, cornerWidth: 33, cornerHeight: 33, transform: nil))
ctx.setFillColor(rgb(0xFFC93C).cgColor); ctx.fillPath()
let bar2 = CGRect(x: 316, y: 772, width: 392, height: 52)
ctx.addPath(CGPath(roundedRect: bar2, cornerWidth: 26, cornerHeight: 26, transform: nil))
ctx.setFillColor(NSColor.white.withAlphaComponent(0.6).cgColor); ctx.fillPath()

NSGraphicsContext.current = nil
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("✓ \(out)")
