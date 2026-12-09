// swift-tools-version:5.9
import PackageDescription

// CPU Savior (target and module keep the name CPUGuard): the menu-bar window onto the machine-wide CPU door (plan: vault 10-dev/CPUsavior/PLAN-cpu-guard.md §5).
//   ./build-app.sh       universal (arm64 + x86_64) CPU Savior.app, build output outside the repo
//   swift test           the house-kit module tests + the app's own (decode, commands, the fake CLI)
// macOS 12 is the floor: Sofia runs 12.7.6 Intel.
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
