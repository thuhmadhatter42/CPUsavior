import Darwin
import Foundation

struct CPUTicks: Equatable {
    var user: UInt32
    var system: UInt32
    var idle: UInt32
    var nice: UInt32
}

struct CPULoad: Equatable {
    var user: Double
    var system: Double
    var idle: Double
    var busy: Double { min(1, max(0, user + system)) }

    static func between(_ a: CPUTicks, _ b: CPUTicks) -> CPULoad? {
        let user = Double(b.user &- a.user) + Double(b.nice &- a.nice)
        let system = Double(b.system &- a.system)
        let idle = Double(b.idle &- a.idle)
        let total = user + system + idle
        guard total > 0 else { return nil }
        return CPULoad(user: user / total, system: system / total, idle: idle / total)
    }
}

struct VMCounts: Equatable {
    var free: UInt64 = 0
    var active: UInt64 = 0
    var inactive: UInt64 = 0
    var wired: UInt64 = 0
    var speculative: UInt64 = 0
    var compressed: UInt64 = 0
    var purgeable: UInt64 = 0
    var external: UInt64 = 0
    var internalPages: UInt64 = 0
    var swapins: UInt64 = 0
    var swapouts: UInt64 = 0
}

struct SwapFlow: Equatable {
    var inPerSecond: Double
    var outPerSecond: Double

    static func between(_ a: VMCounts, _ b: VMCounts, seconds: Double, pageSize: UInt64) -> SwapFlow? {
        guard seconds > 0, b.swapins >= a.swapins, b.swapouts >= a.swapouts else { return nil }
        let page = Double(pageSize)
        return SwapFlow(inPerSecond: Double(b.swapins - a.swapins) * page / seconds,
                        outPerSecond: Double(b.swapouts - a.swapouts) * page / seconds)
    }
}

struct SwapWindow: Equatable {
    static let seconds: TimeInterval = 10
    static let minOutBytesPerSecond: Double = 1_048_576

    struct Entry: Equatable {
        var at: Date
        var seconds: Double
        var outBytes: Double
    }

    private(set) var entries: [Entry] = []

    mutating func push(_ flow: SwapFlow, seconds: Double, at: Date) {
        entries.append(Entry(at: at, seconds: seconds, outBytes: flow.outPerSecond * seconds))
        entries.removeAll { at.timeIntervalSince($0.at) >= Self.seconds }
    }

    mutating func clear() { entries = [] }

    func swappingOut(now: Date) -> Bool {
        let live = entries.filter { now.timeIntervalSince($0.at) < Self.seconds }
        let span = live.reduce(0) { $0 + $1.seconds }
        guard span > 0 else { return false }
        return live.reduce(0) { $0 + $1.outBytes } / span >= Self.minOutBytesPerSecond
    }
}

enum MemoryState: Equatable {
    case calm, leftover, swapping, strained, critical
}

enum MemoryPressure: Int32, Equatable {
    case normal = 1, warn = 2, critical = 4

    var words: String {
        switch self {
        case .normal: return "Normal"
        case .warn: return "Warning"
        case .critical: return "Critical"
        }
    }
}

struct MemoryStats: Equatable {
    var total: UInt64
    var app: UInt64
    var wired: UInt64
    var compressed: UInt64
    var cached: UInt64
    var swapUsed: UInt64
    var swapTotal: UInt64
    var pressure: MemoryPressure
    var flow: SwapFlow?
    var swappingNow: Bool

    var state: MemoryState {
        if pressure == .critical { return .critical }
        if swappingNow { return .swapping }
        if pressure == .warn { return .strained }
        return swapUsed > 0 ? .leftover : .calm
    }

    var used: UInt64 { app + wired + compressed }
    var fill: Double { total == 0 ? 0 : min(1, Double(used) / Double(total)) }

    static func make(vm: VMCounts, pageSize: UInt64, total: UInt64, swapUsed: UInt64, swapTotal: UInt64,
                     pressure: MemoryPressure, flow: SwapFlow? = nil, swappingNow: Bool = false) -> MemoryStats {
        let appPages = vm.internalPages >= vm.purgeable ? vm.internalPages - vm.purgeable : 0
        return MemoryStats(total: total, app: appPages * pageSize, wired: vm.wired * pageSize,
                           compressed: vm.compressed * pageSize, cached: (vm.external + vm.purgeable) * pageSize,
                           swapUsed: swapUsed, swapTotal: swapTotal, pressure: pressure,
                           flow: flow, swappingNow: swappingNow)
    }
}

struct IfCounters: Equatable {
    var inBytes: UInt32
    var outBytes: UInt32
    var inPackets: UInt32
    var outPackets: UInt32
}

struct NetRate: Equatable {
    static let scaleBytesPerSecond: Double = 125_000_000

    var inPerSecond: Double
    var outPerSecond: Double
    var inPacketsPerSecond: Double
    var outPacketsPerSecond: Double
    var interfaces: Int

    var fill: Double { min(1, ((inPerSecond + outPerSecond) / Self.scaleBytesPerSecond).squareRoot()) }

    static func between(_ a: [String: IfCounters], _ b: [String: IfCounters], seconds: Double) -> NetRate? {
        guard seconds > 0 else { return nil }
        var rate = NetRate(inPerSecond: 0, outPerSecond: 0, inPacketsPerSecond: 0, outPacketsPerSecond: 0, interfaces: 0)
        for (name, now) in b {
            guard let was = a[name] else { continue }
            rate.inPerSecond += Double(now.inBytes &- was.inBytes) / seconds
            rate.outPerSecond += Double(now.outBytes &- was.outBytes) / seconds
            rate.inPacketsPerSecond += Double(now.inPackets &- was.inPackets) / seconds
            rate.outPacketsPerSecond += Double(now.outPackets &- was.outPackets) / seconds
            if now.inBytes != was.inBytes || now.outBytes != was.outBytes { rate.interfaces += 1 }
        }
        return rate
    }
}

enum MachineText {
    static func bytes(_ b: Double) -> String {
        guard b.isFinite else { return "–" }
        let units = ["B", "K", "M", "G", "T"]
        var v = max(0, b), i = 0
        while v >= 1000 && i < units.count - 1 { v /= 1024; i += 1 }
        if i == 0 { return "\(Whole.clamped(v))B" }
        return v >= 100 ? "\(Whole.clamped(v.rounded()))\(units[i])" : String(format: "%.1f%@", v, units[i])
    }

    static func rate(_ bytesPerSecond: Double) -> String { bytesPerSecond.isFinite ? bytes(bytesPerSecond) + "/s" : "–" }

    static func percent(_ f: Double) -> String {
        guard f.isFinite else { return "–" }
        return "\(Whole.clamped((min(1, max(0, f)) * 100).rounded()))%"
    }
}

enum MachineError: Error, Equatable, CustomStringConvertible {
    case kern(String, Int32)
    case sysctl(String, Int32)
    case unknownPressure(Int32)

    var description: String {
        switch self {
        case let .kern(call, rc): return "\(call) returned kern_return \(rc)"
        case let .sysctl(name, err): return "sysctl \(name) failed: \(String(cString: strerror(err)))"
        case let .unknownPressure(v): return "kern.memorystatus_vm_pressure_level is \(v), not 1, 2 or 4"
        }
    }
}

enum MachineReader {
    static func cpuTicks() -> Result<CPUTicks, MachineError> {
        var info = host_cpu_load_info()
        var count = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info>.size / MemoryLayout<integer_t>.size)
        let rc = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics(mach_host_self(), HOST_CPU_LOAD_INFO, $0, &count) }
        }
        guard rc == KERN_SUCCESS else { return .failure(.kern("host_statistics(HOST_CPU_LOAD_INFO)", rc)) }
        let t = info.cpu_ticks
        return .success(CPUTicks(user: t.0, system: t.1, idle: t.2, nice: t.3))
    }

    static func vm() -> Result<VMCounts, MachineError> {
        var s = vm_statistics64()
        var count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.size / MemoryLayout<integer_t>.size)
        let rc = withUnsafeMutablePointer(to: &s) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics64(mach_host_self(), HOST_VM_INFO64, $0, &count) }
        }
        guard rc == KERN_SUCCESS else { return .failure(.kern("host_statistics64(HOST_VM_INFO64)", rc)) }
        return .success(VMCounts(free: UInt64(s.free_count), active: UInt64(s.active_count), inactive: UInt64(s.inactive_count),
                                 wired: UInt64(s.wire_count), speculative: UInt64(s.speculative_count),
                                 compressed: UInt64(s.compressor_page_count), purgeable: UInt64(s.purgeable_count),
                                 external: UInt64(s.external_page_count), internalPages: UInt64(s.internal_page_count),
                                 swapins: s.swapins, swapouts: s.swapouts))
    }

    static var pageSize: UInt64 { UInt64(vm_kernel_page_size) }
    static var physicalMemory: UInt64 { ProcessInfo.processInfo.physicalMemory }

    static func swap() -> Result<(used: UInt64, total: UInt64), MachineError> {
        var x = xsw_usage()
        var size = MemoryLayout<xsw_usage>.size
        guard sysctlbyname("vm.swapusage", &x, &size, nil, 0) == 0 else { return .failure(.sysctl("vm.swapusage", errno)) }
        return .success((UInt64(x.xsu_used), UInt64(x.xsu_total)))
    }

    static func pressure() -> Result<MemoryPressure, MachineError> {
        var v: Int32 = 0
        var size = MemoryLayout<Int32>.size
        guard sysctlbyname("kern.memorystatus_vm_pressure_level", &v, &size, nil, 0) == 0 else {
            return .failure(.sysctl("kern.memorystatus_vm_pressure_level", errno))
        }
        guard let p = MemoryPressure(rawValue: v) else { return .failure(.unknownPressure(v)) }
        return .success(p)
    }

    static func interfaces() -> Result<[String: IfCounters], MachineError> {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return .failure(.sysctl("getifaddrs", errno)) }
        defer { freeifaddrs(head) }
        var out: [String: IfCounters] = [:]
        var p: UnsafeMutablePointer<ifaddrs>? = first
        while let a = p {
            defer { p = a.pointee.ifa_next }
            let flags = a.pointee.ifa_flags
            guard let addr = a.pointee.ifa_addr, addr.pointee.sa_family == UInt8(AF_LINK),
                  flags & UInt32(IFF_UP) != 0, flags & UInt32(IFF_LOOPBACK) == 0,
                  let data = a.pointee.ifa_data?.assumingMemoryBound(to: if_data.self) else { continue }
            let d = data.pointee
            out[String(cString: a.pointee.ifa_name)] = IfCounters(inBytes: d.ifi_ibytes, outBytes: d.ifi_obytes,
                                                                  inPackets: d.ifi_ipackets, outPackets: d.ifi_opackets)
        }
        return .success(out)
    }
}

struct MachineSource {
    var cpuTicks: () -> Result<CPUTicks, MachineError>
    var vm: () -> Result<VMCounts, MachineError>
    var swap: () -> Result<(used: UInt64, total: UInt64), MachineError>
    var pressure: () -> Result<MemoryPressure, MachineError>
    var interfaces: () -> Result<[String: IfCounters], MachineError>

    static let live = MachineSource(cpuTicks: MachineReader.cpuTicks, vm: MachineReader.vm, swap: MachineReader.swap,
                                    pressure: MachineReader.pressure, interfaces: MachineReader.interfaces)
}
