// swift-tools-version:5.10
import PackageDescription

// LiveSubCore: logic dùng chung cho macOS và iOS (OCR, nhận giọng nói, dịch, cài đặt).
// LiveSubMac:  giao diện + chụp hình riêng cho macOS.
let package = Package(
    name: "LiveSub",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [
        .executable(name: "LiveSub", targets: ["LiveSubMac"]),
        .library(name: "LiveSubCore", targets: ["LiveSubCore"]),
    ],
    targets: [
        .target(name: "LiveSubCore"),
        .executableTarget(name: "LiveSubMac", dependencies: ["LiveSubCore"]),
    ]
)
