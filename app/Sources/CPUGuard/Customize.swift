import Foundation
import SwiftUI
import UniformTypeIdentifiers

// The house Customize control (house-kit). J 2026-12-01: "the customization is SICKKK ... that needs to go in the house kit."
// His rule: screens start bare. The user adds fields, columns and buttons himself, so everything on screen has a reason he
// remembers. Nothing he turned off comes back on its own. His model is axiom.trade.
// Lifted from Loops Activator (macos/Activator: RowPrefs.swift, CustomizeView.swift, LOOPS-MAC-0.1.10) and the Loops iPhone app
// (ios/Loops/Agents/AgentsPrefs.swift, LOOPS-IOS-0.1.17), made general: the areas and their fields live in the per-app
// CustomizeTable.swift, and where the choices are kept is a parameter (CustomizeConfig.backend()).
//
// The pattern: one Customize sheet with a rail of the app's areas; presets 1 / 2 / 3; a live preview drawn by the app; a strip of
// every field (click to show or hide, drag the ⠿ ones to reorder, or right-click > Move); one switch per field with one plain
// sentence (a dependent one greys out and says what it needs); a reset arrow. No Save button: every change shows at once.
// A round sliders button per area opens it, with a dot while that area differs from its default.
// Storage keeps, per area: presets p1/p2/p3, and in each ONLY the switches the user touched, as explicit on/off. A field he
// turned off stays off when the app's default changes later. The same shape as the web module and house_prefs.py.
// Errors: every failed read or save is one AppLog line ("customize"), and the sheet says it in words.

/// One thing an area can show.
struct CustomizeField: Identifiable, Hashable, Sendable {
    let id: String              // short lowercase name, stored as the switch's key
    let label: String           // what the user sees on screen, never an API name
    let hint: String            // ONE plain sentence: what it shows
    var on = false              // shown by default. Keep most off: screens start bare
    var movable = false         // the user can drag it to a new place
    var needs: String? = nil    // another field's id: off (greyed) while that one is off
}

/// One area of the app with its own fields (a list's rows, a card, a toolbar).
struct CustomizeArea: Identifiable, Hashable, Sendable {
    let id: String              // the view key in storage (short lowercase)
    let title: String           // "Takes": the rail and the sheet's head say "Customize Takes"
    var noun = "row"            // "Show on each <noun>."
    var resetLabel = "Reset to default"
    let fields: [CustomizeField]

    static let nameRule = #"^[a-z][a-z0-9_-]{0,31}$"#
    static func validName(_ s: String) -> Bool { s.range(of: nameRule, options: .regularExpression) != nil }

    func field(_ id: String) -> CustomizeField? { fields.first { $0.id == id } }

    /// What is wrong with this table entry, in words ([] = nothing). The tests run it over CustomizeArea.all.
    var problems: [String] {
        var out: [String] = []
        if !Self.validName(id) { out.append("\(id): an area id is a short lowercase name") }
        if fields.isEmpty { out.append("\(id): no fields") }
        var seen = Set<String>()
        for f in fields {
            if !Self.validName(f.id) { out.append("\(id).\(f.id): a field id is a short lowercase name") }
            if !seen.insert(f.id).inserted { out.append("\(id).\(f.id): used twice") }
            if f.label.trimmingCharacters(in: .whitespaces).isEmpty { out.append("\(id).\(f.id): no label") }
            let h = f.hint.trimmingCharacters(in: .whitespaces)
            if h.isEmpty || !h.hasSuffix(".") { out.append("\(id).\(f.id): the hint is one plain sentence ending in a full stop") }
            if let n = f.needs, field(n) == nil || n == f.id { out.append("\(id).\(f.id): needs '\(n)', which is not another field here") }
        }
        if fields.count > CustomizeEntry.maxFields { out.append("\(id): more than \(CustomizeEntry.maxFields) fields") }
        return out
    }
}

/// One area's saved choices: which preset is lit, and per preset the touched switches and the order of the movable fields.
struct CustomizeEntry: Equatable, Sendable {
    static let presets = ["p1", "p2", "p3"]
    static let maxFields = 40

    struct Preset: Equatable, Sendable {
        var fields: [String: Bool] = [:]
        var order: [String] = []
    }

    var active = "p1"
    var saved: [String: Preset] = [:]

    var fields: [String: Bool] { saved[active]?.fields ?? [:] }
    var order: [String] { saved[active]?.order ?? [] }
    /// The lit preset has anything in it (the reset arrow is live).
    var presetTouched: Bool { !fields.isEmpty || !order.isEmpty }

    /// The same rules as house_prefs.py `apply` and customize.js `applyChange`.
    func applying(_ change: CustomizeChange) throws -> CustomizeEntry {
        var e = self
        var p = e.saved[e.active] ?? Preset()
        switch change {
        case .preset(let k):
            guard Self.presets.contains(k) else { throw CustomizeError.refused("A preset is p1, p2 or p3.") }
            e.active = k
            return e
        case .reset:
            p = Preset()
        case .order(let ids):
            guard !ids.isEmpty, Set(ids).count == ids.count, ids.allSatisfy(CustomizeArea.validName) else {
                throw CustomizeError.refused("The order is a list of field names, each once.")
            }
            p.order = ids
        case .fields(let f):
            guard !f.isEmpty, f.keys.allSatisfy(CustomizeArea.validName) else { throw CustomizeError.refused("A field name is short lowercase words.") }
            p.fields.merge(f) { $1 }
            guard p.fields.count <= Self.maxFields else { throw CustomizeError.refused("Too many fields (\(Self.maxFields) at most).") }
        }
        e.saved[e.active] = p
        return e
    }

    /// From the server's answer or the local store: `{active, presets: {p1: {fields, order}, ...}}`, or the flat
    /// `{active, fields, order}` a server sends for the lit preset only. Junk is dropped, never thrown.
    static func decode(_ o: [String: Any]) -> CustomizeEntry {
        var e = CustomizeEntry()
        if let a = o["active"] as? String, presets.contains(a) { e.active = a }
        func preset(_ d: [String: Any]?) -> Preset {
            var p = Preset()
            for (k, v) in (d?["fields"] as? [String: Any]) ?? [:] where CustomizeArea.validName(k) {
                if let b = v as? Bool { p.fields[k] = b }
            }
            for k in (d?["order"] as? [Any]) ?? [] {
                if let s = k as? String, CustomizeArea.validName(s), !p.order.contains(s) { p.order.append(s) }
            }
            return p
        }
        if let ps = o["presets"] as? [String: Any] {
            for k in presets { if let d = ps[k] as? [String: Any] { e.saved[k] = preset(d) } }
        } else if o["fields"] != nil || o["order"] != nil {
            e.saved[e.active] = preset(o)
        }
        return e
    }

    var object: [String: Any] {
        var ps: [String: Any] = [:]
        for (k, p) in saved { ps[k] = ["fields": p.fields, "order": p.order] }
        return ["active": active, "presets": ps]
    }
}

/// One change the sheet makes. Its JSON body is the house_prefs.py contract.
enum CustomizeChange: Equatable, Sendable {
    case fields([String: Bool]), order([String]), preset(String), reset

    var body: [String: Any] {
        switch self {
        case .fields(let f): return ["fields": f]
        case .order(let o): return ["order": o]
        case .preset(let p): return ["preset": p]
        case .reset: return ["reset": true]
        }
    }

    var words: String {
        switch self {
        case .fields(let f): return f.keys.sorted().map { "\($0) \(f[$0]! ? "on" : "off")" }.joined(separator: ", ")
        case .order(let o): return "order \(o.joined(separator: ","))"
        case .preset(let p): return "preset \(p)"
        case .reset: return "reset"
        }
    }
}

enum CustomizeError: Error, CustomStringConvertible, Equatable {
    case refused(String), server(String)
    var description: String { switch self { case .refused(let s), .server(let s): return s } }
}

// MARK: - where the choices are kept (CustomizeConfig.backend() picks one)

protocol CustomizeBackend: Sendable {
    func load(_ view: String) async throws -> CustomizeEntry
    func save(_ view: String, _ change: CustomizeChange) async throws -> CustomizeEntry
}

/// This Mac only: UserDefaults "customize.<view>", JSON.
final class LocalCustomizeBackend: CustomizeBackend, @unchecked Sendable {   // UserDefaults is thread-safe
    private let defaults: UserDefaults
    private let lock = NSLock()
    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    static func key(_ view: String) -> String { "customize.\(view)" }

    func load(_ view: String) async throws -> CustomizeEntry {
        guard let data = defaults.data(forKey: Self.key(view)) else { return CustomizeEntry() }
        guard let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw CustomizeError.server("the saved choices for \(view) are unreadable")
        }
        return .decode(o)
    }

    func save(_ view: String, _ change: CustomizeChange) async throws -> CustomizeEntry { try update(view, change) }

    private func update(_ view: String, _ change: CustomizeChange) throws -> CustomizeEntry {
        lock.lock(); defer { lock.unlock() }
        let before = (defaults.data(forKey: Self.key(view)))
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }.map(CustomizeEntry.decode) ?? CustomizeEntry()
        let next = try before.applying(change)
        defaults.set(try JSONSerialization.data(withJSONObject: next.object, options: [.sortedKeys]), forKey: Self.key(view))
        return next
    }
}

/// The app's server (modules/customize/server/house_prefs.py): every device shows the same.
/// GET <base>/<view>, POST <base>/<view> with the change. `headers` adds the sign-in header ({ await HouseSignIn.shared.authHeaders }).
struct ServerCustomizeBackend: CustomizeBackend {
    let base: URL                                   // https://<host>/api/prefs
    var headers: @Sendable () async -> [String: String] = { [:] }
    var send: @Sendable (URLRequest) async throws -> (Data, URLResponse) = { try await URLSession.shared.data(for: $0) }

    func request(_ view: String, _ change: CustomizeChange?) async throws -> URLRequest {
        var r = URLRequest(url: base.appendingPathComponent(view), cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        if let change {
            r.httpMethod = "POST"
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
            r.httpBody = try JSONSerialization.data(withJSONObject: change.body, options: [.sortedKeys])
        }
        for (k, v) in await headers() { r.setValue(v, forHTTPHeaderField: k) }
        return r
    }

    func load(_ view: String) async throws -> CustomizeEntry { try await call(try await request(view, nil)) }
    func save(_ view: String, _ change: CustomizeChange) async throws -> CustomizeEntry { try await call(try await request(view, change)) }

    private func call(_ r: URLRequest) async throws -> CustomizeEntry {
        let (data, resp) = try await send(r)
        let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        guard (200..<300).contains(status), let o, o["ok"] as? Bool == true else {
            throw CustomizeError.server((o?["error"] as? String) ?? "The server answered \(status).")
        }
        return .decode(o)
    }
}

// MARK: - one area's choices on screen

/// The one owner of an area's choices in the app: reads the store, applies every change at once, then saves it. A failed read
/// or save is one AppLog line; the area falls back to the last answer the store gave, else the defaults, and `problem` says so.
@MainActor
final class CustomizeStore: ObservableObject, Identifiable {
    let area: CustomizeArea
    nonisolated var id: String { area.id }
    @Published private(set) var entry = CustomizeEntry()
    @Published private(set) var problem: String?
    private(set) var confirmed: CustomizeEntry?
    private let backend: CustomizeBackend

    init(area: CustomizeArea, backend: CustomizeBackend) {
        self.area = area
        self.backend = backend
    }

    /// Is this field shown now. A field that needs another is off while that one is off.
    func shows(_ id: String) -> Bool { shows(id, in: entry) }
    private func shows(_ id: String, in e: CustomizeEntry, depth: Int = 0) -> Bool {
        guard let f = area.field(id) else { return false }
        if depth < 8, let n = f.needs, !shows(n, in: e, depth: depth + 1) { return false }
        return e.fields[id] ?? f.on
    }

    /// The movable fields in the user's order, then any he never placed, in their table order.
    var order: [String] { order(in: entry) }
    private func order(in e: CustomizeEntry) -> [String] {
        let movable = area.fields.filter(\.movable).map(\.id)
        var out: [String] = []
        for id in e.order where movable.contains(id) && !out.contains(id) { out.append(id) }
        return out + movable.filter { !out.contains($0) }
    }

    /// Anything differs from the bare default: the button's dot.
    var differsFromDefault: Bool {
        let bare = CustomizeEntry()
        return entry.active != "p1" || area.fields.contains { shows($0.id) != shows($0.id, in: bare) } || order != order(in: bare)
    }

    func refresh() async {
        do {
            let e = try await backend.load(area.id)
            confirmed = e
            if e != entry { entry = e }
            if problem != nil { problem = nil; AppLog.shared.info("customize", "\(area.id): read fine again") }
        } catch {
            fail("read", error)
            entry = confirmed ?? CustomizeEntry()
        }
    }

    func set(_ id: String, _ on: Bool) async { await send(.fields([id: on])) }
    func toggle(_ id: String) async { await set(id, !shows(id)) }
    func choosePreset(_ p: String) async { guard p != entry.active else { return }; await send(.preset(p)) }
    func reset() async { await send(.reset) }

    /// Moves movable field `id` to just before `target` (nil = the end).
    func move(_ id: String, before target: String?) async {
        var ids = order.filter { $0 != id }
        guard order.contains(id) else { return }
        if let target, let i = ids.firstIndex(of: target) { ids.insert(id, at: i) } else { ids.append(id) }
        guard ids != order else { return }
        await send(.order(ids))
    }

    /// One step left (-1) or right (+1): the right-click menu's Move, and the keyboard's way.
    func nudge(_ id: String, by step: Int) async {
        var ids = order
        guard let i = ids.firstIndex(of: id), ids.indices.contains(i + step) else { return }
        ids.swapAt(i, i + step)
        await send(.order(ids))
    }

    /// Shows the change at once (no Save button), then saves it; the store's answer is what stays.
    private func send(_ change: CustomizeChange) async {
        let before = entry
        do { entry = try entry.applying(change) } catch { fail(change.words, error); return }
        do {
            let e = try await backend.save(area.id, change)
            confirmed = e
            entry = e
            problem = nil
            AppLog.shared.info("customize", "\(area.id): saved \(change.words)")
        } catch {
            entry = confirmed ?? before
            fail("save \(change.words)", error)
        }
    }

    private func fail(_ doing: String, _ error: Error) {
        AppLog.shared.error("customize", "\(area.id): \(doing) failed: \(error)")
        problem = doing == "read"
            ? "Your saved choices did not load (\(error)). Showing \(confirmed == nil ? "the defaults" : "the last ones read")."
            : "Not saved: \(error)"
    }
}

/// Every area of the app, and which one the sheet shows.
@MainActor
final class CustomizeCenter: ObservableObject {
    static let shared = CustomizeCenter(areas: CustomizeArea.all, backend: CustomizeConfig.backend())

    let stores: [CustomizeStore]
    @Published var openArea: String?

    init(areas: [CustomizeArea], backend: CustomizeBackend) {
        stores = areas.map { CustomizeStore(area: $0, backend: backend) }
        for a in areas where !a.problems.isEmpty { AppLog.shared.error("customize", "table: \(a.problems.joined(separator: "; "))") }
    }

    func store(_ area: String) -> CustomizeStore? {
        if let s = stores.first(where: { $0.id == area }) { return s }
        AppLog.shared.error("customize", "no area '\(area)' in CustomizeTable.swift")
        return nil
    }

    func open(_ area: String) { if store(area) != nil { openArea = area } }
    func close() { openArea = nil }
    func refreshAll() async { for s in stores { await s.refresh() } }
}

// MARK: - the sheet

struct CustomizeSheet: View {
    @ObservedObject var center: CustomizeCenter
    /// The app draws one real row of the area from the store's choices (nil = no preview for that area).
    var preview: (CustomizeStore) -> AnyView? = { _ in nil }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            if center.stores.count > 1 {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(center.stores) { s in
                        RailItem(title: s.area.title, current: s.id == center.openArea) { center.openArea = s.id }
                    }
                    Spacer()
                }
                .padding(8)
                .frame(width: 150)
                .background(Color.black.opacity(0.18))
            }
            if let s = center.openArea.flatMap(center.store) {
                CustomizeAreaPane(store: s, preview: preview(s)) { center.close() }
                    .id(s.id)
            }
        }
        .frame(width: center.stores.count > 1 ? 620 : 470, height: 560)
        .background(Accent.base.color)
    }
}

private struct RailItem: View {
    let title: String
    let current: Bool
    let action: () -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 13, weight: current ? .semibold : .regular))
                .foregroundColor(current ? .primary : .secondary)
                .frame(maxWidth: .infinity, minHeight: 30, alignment: .leading)
                .padding(.horizontal, 10)
                .background(RoundedRectangle(cornerRadius: 6).fill(current ? Color.white.opacity(0.07) : .clear))
                .overlay(alignment: .leading) { if current { Rectangle().fill(theme.color).frame(width: 3) } }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(current ? .isSelected : [])
    }
}

/// One area in the sheet: head, presets, preview, the strip, the switches, the reset.
struct CustomizeAreaPane: View {
    @ObservedObject var store: CustomizeStore
    var preview: AnyView?
    var close: () -> Void = {}
    @Environment(\.accent) private var theme
    @State private var dragging: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    presets
                    if let preview {
                        caption("Preview")
                        preview
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(10)
                            .background(RoundedRectangle(cornerRadius: 8).fill(Color.black.opacity(0.25)))
                            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.white.opacity(0.1)))
                    }
                    strip
                    switches
                    if let p = store.problem {
                        Label(p, systemImage: "exclamationmark.triangle")
                            .font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                    }
                    HStack { Spacer(); Button(store.area.resetLabel) { Task { await store.reset() } }.buttonStyle(.crisp) }
                }
                .padding(14)
            }
        }
    }

    private var head: some View {
        HStack(alignment: .top, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Customize \(store.area.title)").font(.headline)
                Text("Show on each \(store.area.noun). Changes apply at once.").font(.caption).foregroundColor(.secondary)
            }
            Spacer()
            Button { Task { await store.reset() } } label: { Image(systemName: "arrow.counterclockwise") }
                .buttonStyle(.crisp)
                .disabled(!store.entry.presetTouched)
                .help(store.area.resetLabel)
                .accessibilityLabel("\(store.area.resetLabel), preset \(store.entry.active.dropFirst())")
            Button { close() } label: { Image(systemName: "xmark") }
                .buttonStyle(.crisp)
                .keyboardShortcut(.cancelAction)
                .accessibilityLabel("Close Customize")
        }
        .padding(14)
    }

    private func caption(_ s: String, _ hint: String? = nil) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(s.uppercased()).font(.system(size: 10, weight: .semibold)).tracking(1.2).foregroundColor(.secondary)
            if let hint { Text(hint).font(.system(size: 11)).foregroundColor(.secondary).lineLimit(1) }
        }
    }

    private var presets: some View {
        HStack(spacing: 6) {
            caption("Preset")
            ForEach(Array(CustomizeEntry.presets.enumerated()), id: \.element) { i, p in
                let on = store.entry.active == p
                Button { Task { await store.choosePreset(p) } } label: {
                    Text("\(i + 1)").font(.system(size: 12, weight: .semibold, design: .monospaced))
                        .foregroundColor(on ? theme.color : .secondary)
                        .frame(width: 40, height: 26)
                        .background(Capsule().fill(on ? theme.color(0.12) : Color.white.opacity(0.03)))
                        .overlay(Capsule().strokeBorder(on ? theme.color(0.8) : Color.white.opacity(0.12)))
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Preset \(i + 1)")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }

    /// Every field as a chip, lit = shown: the fixed ones first, then the movable ones in the user's order.
    private var strip: some View {
        VStack(alignment: .leading, spacing: 6) {
            caption("Fields", "Click to show or hide. Drag ⠿ to reorder.")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 104), spacing: 6, alignment: .leading)], alignment: .leading, spacing: 6) {
                ForEach(store.area.fields.filter { !$0.movable }) { chip($0) }
                ForEach(store.order.compactMap(store.area.field)) { chip($0) }
            }
        }
    }

    private func chip(_ f: CustomizeField) -> some View {
        let on = store.shows(f.id)
        let blocked = f.needs.map { !store.shows($0) } ?? false
        let body = HStack(spacing: 4) {
            if f.movable { Text("⠿").font(.system(size: 10)).foregroundColor(.secondary) }
            Text(f.label).strikethrough(!on).font(.system(size: 12, weight: .medium))
                .foregroundColor(on ? .primary : .secondary)
                .lineLimit(1)
        }
        .padding(.horizontal, 9).frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 13).fill(on ? Color.white.opacity(0.06) : .clear))
        .overlay(RoundedRectangle(cornerRadius: 13).strokeBorder(on ? Color.white.opacity(0.2) : Color.white.opacity(0.1),
                                                                 style: StrokeStyle(lineWidth: 1, dash: on ? [] : [3, 2])))
        .opacity(blocked ? 0.45 : 1)
        .contentShape(Rectangle())
        .onTapGesture { if !blocked { Task { await store.toggle(f.id) } } }
        .help(f.hint)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(f.label)
        .accessibilityValue(on ? "shown" : "hidden")
        .accessibilityAddTraits(.isButton)
        return Group {
            if f.movable {
                body
                    .onDrag { dragging = f.id; return NSItemProvider(object: f.id as NSString) }
                    .onDrop(of: [UTType.text], isTargeted: nil) { _ in
                        guard let moved = dragging, moved != f.id else { return false }
                        dragging = nil
                        Task { await store.move(moved, before: f.id) }
                        return true
                    }
                    .contextMenu {
                        Button("Move Left") { Task { await store.nudge(f.id, by: -1) } }
                        Button("Move Right") { Task { await store.nudge(f.id, by: 1) } }
                    }
            } else {
                body
            }
        }
    }

    private var switches: some View {
        VStack(alignment: .leading, spacing: 0) {
            caption("What each field is").padding(.bottom, 4)
            ForEach(store.area.fields) { f in
                let need = f.needs.flatMap { n in store.shows(n) ? nil : store.area.field(n)?.label ?? n }
                HStack(alignment: .center, spacing: 10) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(f.label).font(.system(size: 13)).foregroundColor(need == nil ? .primary : .secondary)
                        Text(f.hint).font(.system(size: 11)).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                        if let need { Text("Needs \(need) on.").font(.system(size: 11)).foregroundColor(.primary) }
                    }
                    Spacer(minLength: 8)
                    Toggle("", isOn: Binding(get: { store.shows(f.id) }, set: { v in Task { await store.set(f.id, v) } }))
                        .toggleStyle(.switch).labelsHidden().tint(theme.color)
                        .disabled(need != nil)
                        .accessibilityLabel(f.label)
                }
                .padding(.vertical, 6)
                Divider().opacity(0.5)
            }
        }
    }
}

/// The round sliders button for an area. Put it beside the area's other controls (top right of a list).
/// Carries a dot in the accent while that area differs from its default.
struct CustomizeButton: View {
    let area: String
    @ObservedObject private var center = CustomizeCenter.shared

    init(_ area: String) { self.area = area }

    var body: some View {
        if let s = center.store(area) {
            CustomizeButtonFace(store: s) { center.open(area) }
        }
    }
}

struct CustomizeButtonFace: View {
    @ObservedObject var store: CustomizeStore
    let action: () -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        Button(action: action) {
            Image(systemName: "slider.horizontal.3")
                .font(.system(size: 12, weight: .medium))
                .frame(width: 26, height: 26)
                .background(Circle().fill(Color.white.opacity(0.04)))
                .overlay(Circle().strokeBorder(Color.white.opacity(0.14)))
                .overlay(alignment: .topTrailing) {
                    if store.differsFromDefault { Circle().fill(theme.color).frame(width: 6, height: 6).offset(x: -2, y: 2) }
                }
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help("Customize \(store.area.title).")
        .accessibilityLabel("Customize \(store.area.title)")
        .accessibilityValue(store.differsFromDefault ? "changed" : "default")
    }
}

extension View {
    /// Put this on the main window's root view: the Customize sheet is its sheet, and every area's choices are read at launch.
    /// `preview` draws one real row of an area from its store (return nil for none).
    func customizeSheet(preview: @escaping (CustomizeStore) -> AnyView? = { _ in nil }) -> some View {
        modifier(CustomizeSheetModifier(preview: preview))
    }
}

private struct CustomizeSheetModifier: ViewModifier {
    @ObservedObject private var center = CustomizeCenter.shared
    let preview: (CustomizeStore) -> AnyView?

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: Binding(get: { center.openArea != nil }, set: { if !$0 { center.close() } })) {
                CustomizeSheet(center: center, preview: preview).accentRoot()
            }
            .task { await center.refreshAll() }
    }
}
