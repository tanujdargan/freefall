import AppKit
import FreefallCore

/// Reads the target app's element table (`ax.elements`) with the same walk
/// `ax.query` uses (`AXSearch`), and re-reads one element before acting.
///
/// Privacy: only the app the capture is bound to (pid plus start time) is
/// read, never another app; without a target, only what the whole-screen
/// frame shows of the app being worked in (`Shown`); password fields are listed by role and frame
/// only and nothing under them is read; elements whose top-left is not on the frame are skipped.
public enum ElementReader {
    /// Roles the model acts on directly (listed first).
    static let actionable: Set<String> = AXNode.textRoles.union(AXNode.pressRoles).union(["AXCell", "AXRow", "AXSecureTextField"])

    public static func snapshot(_ n: AXNode) -> ElementSnapshot? {
        let role = n.role
        guard !role.isEmpty, let f = n.frame else { return nil }  // gone, or not on screen
        let name = [n.title, n.label, n.string("AXPlaceholderValue") ?? "", n.identifier].joined(separator: "\u{1F}")
        return ElementSnapshot(role: role, name: name, frame: [Double(f.minX), Double(f.minY), Double(f.width), Double(f.height)],
                               enabled: n.enabled, pid: n.pid)
    }

    /// The numbered table for one frame: actionable and enabled first, at most `limit`.
    public static func table(of app: NSRunningApplication?, mapping: Mapping?, limit: Int = ElementOrdering.defaultLimit,
                             shown: Shown? = nil) -> (entries: [ElementEntry<AXNode>], truncated: Bool)
    {
        // On the whole screen the app can be any app, however large its tree:
        // a slow one gives the elements read in time, marked truncated.
        let end = shown == nil ? nil : Date().addingTimeInterval(readBudget)
        let (_, found) = AXSearch.collect(of: app, mapping: mapping, limit: limit * 3, maxNodes: 4000, until: end)
        let late = end.map { Date() >= $0 } ?? false
        let entries: [ElementEntry<AXNode>] = found.compactMap { node, info in
            guard let snap = snapshot(node) else { return nil }
            if let shown, !(snap.center.map { shown.shows(CGPoint(x: $0.x, y: $0.y)) } ?? false) { return nil }
            return ElementEntry(info: info, actionable: actionable.contains(info.role), snapshot: snap, ref: node)
        }
        let (numbered, cut) = ElementOrdering.numbered(entries, limit: limit)
        return (numbered, cut || late || found.count >= limit * 3)
    }

    /// Under the 0.3 s a turn waits for the table of its frame.
    static let readBudget: TimeInterval = 0.2

    /// Which points of one app a whole-screen frame shows: not covered by
    /// another app's window, and not blacked out as a password manager.
    public struct Shown {
        let pid: pid_t
        let windows: [(pid: pid_t, layer: Int, frame: CGRect)]  // front to back
        let hidden: [CGRect]

        init(pid: pid_t, windows: [(pid: pid_t, layer: Int, frame: CGRect)], hidden: [CGRect] = []) {
            self.pid = pid
            self.windows = windows
            self.hidden = hidden
        }

        public init(pid: pid_t, hidePasswordManagers: Bool) {
            let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
            self.init(pid: pid, windows: list.compactMap { w in
                guard let owner = w[kCGWindowOwnerPID as String] as? pid_t, let layer = w[kCGWindowLayer as String] as? Int,
                      let b = w[kCGWindowBounds as String] as? NSDictionary,
                      let r = CGRect(dictionaryRepresentation: b as CFDictionary) else { return nil }
                return (owner, layer, r)
            }, hidden: hidePasswordManagers
                ? PasswordManagers.rects(list) { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier } : [])
        }

        /// The first normal window at the point decides; the app's own menus
        /// and panels count as its windows, other apps' floating ones (the
        /// Dock, this overlay) do not cover it.
        func shows(_ p: CGPoint) -> Bool {
            guard !hidden.contains(where: { $0.contains(p) }) else { return false }
            return windows.first { ($0.pid == pid || $0.layer == 0) && $0.frame.contains(p) }?.pid == pid
        }
    }
}
