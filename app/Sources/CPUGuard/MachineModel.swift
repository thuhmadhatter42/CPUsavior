import Foundation
import SwiftUI

@MainActor
final class MachineModel: ObservableObject {
    static let shared = MachineModel()

    @Published private(set) var cpu: CPULoad?
    @Published private(set) var memory: MemoryStats?
    @Published private(set) var net: NetRate?

    private var lastTicks: CPUTicks?
    private var lastIfs: [String: IfCounters]?
    private var lastAt: Date?
    private var lastVM: VMCounts?
    private var lastVMAt: Date?
    private var swapWindow = SwapWindow()
    private var failing: [String: MachineError] = [:]
    private let source: MachineSource

    init(source: MachineSource = .live) { self.source = source }

    func sample(now: Date = Date()) {
        if let t = take("cpu", source.cpuTicks()) {
            if let was = lastTicks { cpu = CPULoad.between(was, t) }
            lastTicks = t
        }
        let vm = take("memory", source.vm())
        let swap = take("swap", source.swap())
        let pressure = take("pressure", source.pressure())
        var flow: SwapFlow?
        if let vm {
            if let was = lastVM, let at = lastVMAt {
                let seconds = now.timeIntervalSince(at)
                flow = SwapFlow.between(was, vm, seconds: seconds, pageSize: MachineReader.pageSize)
                if let flow {
                    swapWindow.push(flow, seconds: seconds, at: now)
                } else {
                    AppLog.shared.error("machine", "swap counters went backwards or no time passed between samples")
                    swapWindow.clear()
                }
            }
            lastVM = vm
            lastVMAt = now
        } else {
            lastVM = nil
            lastVMAt = nil
            swapWindow.clear()
        }
        if let vm, let swap, let pressure {
            memory = MemoryStats.make(vm: vm, pageSize: MachineReader.pageSize, total: MachineReader.physicalMemory,
                                      swapUsed: swap.used, swapTotal: swap.total, pressure: pressure,
                                      flow: flow, swappingNow: swapWindow.swappingOut(now: now))
        } else {
            memory = nil
        }
        if let ifs = take("network", source.interfaces()) {
            if let was = lastIfs, let at = lastAt { net = NetRate.between(was, ifs, seconds: now.timeIntervalSince(at)) }
            lastIfs = ifs
            lastAt = now
        }
    }

    private func take<T>(_ source: String, _ r: Result<T, MachineError>) -> T? {
        switch r {
        case let .success(v):
            if failing.removeValue(forKey: source) != nil { AppLog.shared.info("machine", "\(source) reads again") }
            return v
        case let .failure(e):
            if failing[source] != e { AppLog.shared.error("machine", "\(source): \(e.description)") }
            failing[source] = e
            return nil
        }
    }

    var summary: [String] {
        var out: [String] = []
        if let c = cpu { out.append("CPU \(MachineText.percent(c.busy)) busy") }
        if let m = memory {
            out.append("Memory \(MachineText.bytes(Double(m.used))) of \(MachineText.bytes(Double(m.total))), cached \(MachineText.bytes(Double(m.cached))), swap \(MachineText.bytes(Double(m.swapUsed))) of \(MachineText.bytes(Double(m.swapTotal))) (\(m.swappingNow ? "swapping now" : "not moving")), pressure \(m.pressure.words)")
        }
        if let n = net { out.append("Network in \(MachineText.rate(n.inPerSecond)), out \(MachineText.rate(n.outPerSecond))") }
        for (k, e) in failing.sorted(by: { $0.key < $1.key }) { out.append("Machine \(k) failing: \(e.description)") }
        return out
    }
}
