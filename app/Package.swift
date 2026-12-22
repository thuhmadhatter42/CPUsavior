// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "CPUGuard",
    platforms: [.macOS(.v12)],
    dependencies: [.package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1")],
    targets: [
        .executableTarget(
            name: "CPUGuard",
            dependencies: [.product(name: "Sparkle", package: "Sparkle")],
            path: "Sources/CPUGuard",
            linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]
        ),
        .testTarget(name: "CPUGuardTests", dependencies: ["CPUGuard"], path: "Tests/CPUGuardTests"),
    ]
)
