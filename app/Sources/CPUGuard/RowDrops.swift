import Foundation

final class RowDrops: @unchecked Sendable {
    static let shared = RowDrops()
    static let dropsKey = CodingUserInfoKey(rawValue: "cpuguard.rowdrops")!
    static let logKey = CodingUserInfoKey(rawValue: "cpuguard.rowdrops.log")!

    private let lock = NSLock()
    private var last: [String: Int] = [:]
    private var unread: Set<String> = []

    func report(_ list: String, owner: String = "", missing: String, dropped: Int, log: AppLog = .shared) {
        let key = owner.isEmpty ? list : "\(list)\u{1F}\(owner)"
        lock.lock(); defer { lock.unlock() }
        guard last[key] != dropped else { return }
        last[key] = dropped
        if dropped > 0 {
            let whose = owner.isEmpty ? "" : " (\(owner))"
            log.warn("rows", "dropped \(dropped) row\(dropped == 1 ? "" : "s") with no \(missing) from \(list)\(whose); the rest were read")
        }
    }

    func unreadable(_ part: String, error: Error?, log: AppLog = .shared) {
        lock.lock(); defer { lock.unlock() }
        guard let error else { unread.remove(part); return }
        if unread.insert(part).inserted { log.warn("rows", "could not read \(part), the rest was read: \(error)") }
    }

    static func extra<T>(_ d: Decoder, _ part: String, _ read: () throws -> T) -> T? {
        let drops = d.userInfo[dropsKey] as? RowDrops ?? shared
        let log = d.userInfo[logKey] as? AppLog ?? .shared
        do {
            let value = try read()
            drops.unreadable(part, error: nil, log: log)
            return value
        } catch {
            drops.unreadable(part, error: error, log: log)
            return nil
        }
    }

    static func rows<T: Decodable, K: CodingKey>(_ d: Decoder, _ c: KeyedDecodingContainer<K>, _ key: K, _ list: String,
                                                 idKey: String, missing: String, owner: String = "", required: Bool = true) throws -> [T] {
        if !required {
            guard c.contains(key) else { return [] }
            if try c.decodeNil(forKey: key) { return [] }
        }
        var rows = try c.nestedUnkeyedContainer(forKey: key)
        var out: [T] = []
        var dropped = 0
        while !rows.isAtEnd {
            let row = try rows.superDecoder()
            guard let probe = try? row.container(keyedBy: PlainKey.self), probe.contains(PlainKey(idKey)),
                  (try? probe.decodeNil(forKey: PlainKey(idKey))) == false else {
                dropped += 1
                continue
            }
            out.append(try T(from: row))
        }
        let drops = d.userInfo[dropsKey] as? RowDrops ?? shared
        let log = d.userInfo[logKey] as? AppLog ?? .shared
        drops.report(list, owner: owner, missing: missing, dropped: dropped, log: log)
        return out
    }

    struct PlainKey: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }
        init(_ s: String) { stringValue = s }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { nil }
    }
}

extension JSONDecoder {
    func decodingRows(log: AppLog?, drops: RowDrops?) -> JSONDecoder {
        if let log { userInfo[RowDrops.logKey] = log }
        if let drops { userInfo[RowDrops.dropsKey] = drops }
        return self
    }
}
