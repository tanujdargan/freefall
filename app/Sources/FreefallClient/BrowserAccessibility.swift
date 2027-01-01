import AppKit
import ApplicationServices
import FreefallCore

/// Chromium's basic web tree has link names and frames, but no default
/// actions. Request the actionable tree for a Background session only.
final class BrowserAccessibility: @unchecked Sendable {
    struct Flag {
        var read: () -> Bool?
        var write: (Bool) -> Void

        static func live(_ pid: pid_t) -> Flag {
            let app = AXUIElementCreateApplication(pid)
            let key = "AXEnhancedUserInterface" as CFString
            AXUIElementSetMessagingTimeout(app, SecureFieldMask.messagingTimeout)
            return Flag(read: {
                var value: CFTypeRef?
                guard AXUIElementCopyAttributeValue(app, key, &value) == .success else { return nil }
                return value as? Bool
            }, write: { enabled in
                // Brave can return notImplemented even when the change took
                // effect. Chromium counts requests, so check the value first.
                AXUIElementSetAttributeValue(app, key, enabled ? kCFBooleanTrue : kCFBooleanFalse)
            })
        }
    }

    private let lock = NSLock()
    private var ledger = SecureFieldMask.ManualLedger()
    private var warmingUntil: [ProcessIdentity: Double] = [:]
    private var closed = false
    private let current: (pid_t) -> ProcessIdentity?
    private let flag: (pid_t) -> Flag
    private let uptime: () -> Double

    init(current: @escaping (pid_t) -> ProcessIdentity? = ProcessIdentity.of,
         flag: @escaping (pid_t) -> Flag = Flag.live,
         uptime: @escaping () -> Double = { ProcessInfo.processInfo.systemUptime }) {
        self.current = current
        self.flag = flag
        self.uptime = uptime
    }

    struct Warmup {
        let process: ProcessIdentity
        let remaining: Double
    }

    @discardableResult
    func prepare(pid: pid_t, bundleID: String?) -> Warmup? {
        guard let bundleID, SecureFieldMask.chromiumBrowsers.contains(bundleID) else { return nil }
        lock.lock()
        defer { lock.unlock() }
        let now = uptime()
        guard !closed, let id = current(pid) else { return nil }
        if let until = warmingUntil[id], until > now {
            return Warmup(process: id, remaining: until - now)
        }
        guard ledger.due(id, now: now) else { return nil }
        let setting = flag(pid)
        let outcome: SecureFieldMask.FlagOutcome
        switch setting.read() {
        case .some(true): outcome = .alreadyOn
        case nil: outcome = .failed
        case .some(false):
            setting.write(true)
            // A read timeout after the write leaves a possible change to
            // check at close. Never send another enable on that uncertainty.
            outcome = setting.read() == false ? .failed : .flipped
        }
        guard ledger.record(id, outcome, now: now) else { return nil }
        // Chromium waits two seconds after the last request. A click may
        // still arrive before this one-time delay elapses.
        let delay = 2.1
        warmingUntil[id] = uptime() + delay
        return Warmup(process: id, remaining: delay)
    }

    func close() {
        lock.lock()
        defer { lock.unlock() }
        guard !closed else { return }
        closed = true
        for id in ledger.flipped where ProcessIdentity.stillBound(id, current: current(id.pid)) {
            let setting = flag(id.pid)
            if setting.read() == true { setting.write(false) }
        }
    }

    deinit { close() }
}
