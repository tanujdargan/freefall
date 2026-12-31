import AppKit
import FreefallCore

/// Reads the target app's element table (`ax.elements`) with the same walk
/// `ax.query` uses (`AXSearch`), and re-reads one element before acting.
///
/// Privacy: only the app the capture is bound to (pid plus start time) is
/// read, never another app; without a target, the app being worked in
/// (`Shown`): what the whole-screen frame shows of it, and what other windows
/// cover only once the task opened or used it in Background, never a password
/// manager. Password fields are listed by role and frame only and nothing under them is read; elements whose top-left is not on the frame are skipped.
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
    /// `everyTab`: no tab of the app's windows is missing from it.
    public static func table(of app: NSRunningApplication?, mapping: Mapping?, limit: Int = ElementOrdering.defaultLimit,
                             shown: Shown? = nil, owner: pid_t? = nil) -> (entries: [ElementEntry<AXNode>], truncated: Bool, everyTab: Bool)
    {
        // On the whole screen the app can be any app, however large its tree:
        // a slow one gives the elements read in time, marked truncated.
        let end = shown == nil ? nil : Date().addingTimeInterval(readBudget)
        let (_, found, everyTabRead) = AXSearch.collect(of: app, mapping: mapping, limit: limit * 3, maxNodes: 4000, until: end, owner: owner)
        let late = end.map { Date() >= $0 } ?? false
        let entries: [ElementEntry<AXNode>] = found.compactMap { node, info in
            guard let snap = snapshot(node) else { return nil }
            var info = info
            if let shown {
                guard let c = snap.center.map({ CGPoint(x: $0.x, y: $0.y) }), !shown.hides(c) else { return nil }
                if !shown.shows(c) {
                    guard shown.behind else { return nil }
                    info.covered = true
                }
            }
            return ElementEntry(info: info, actionable: actionable.contains(info.role), snapshot: snap, ref: node)
        }
        let (numbered, cut) = ElementOrdering.numbered(entries, limit: limit)
        let everyTab = everyTabRead && ElementOrdering.keepsTabs(numbered, of: entries)
            && entries.filter { $0.info.role == "AXTab" }.count == found.filter { $0.1.role == "AXTab" }.count
        return (numbered, cut || late || found.count >= limit * 3, everyTab)
    }

    /// Under the 0.3 s a turn waits for the table of its frame.
    static let readBudget: TimeInterval = 0.2

    /// Which points of one app a whole-screen frame shows: not covered by
    /// another app's window, and not blacked out as a password manager.
    public struct Shown {
        let pid: pid_t
        let windows: [(pid: pid_t, layer: Int, frame: CGRect)]  // front to back
        let hidden: [CGRect]
        /// List what other windows cover too, marked. A Background task works
        /// in the app it opened, which stays behind the window in front.
        let behind: Bool

        init(pid: pid_t, windows: [(pid: pid_t, layer: Int, frame: CGRect)], hidden: [CGRect] = [], behind: Bool = false) {
            self.behind = behind
            self.pid = pid
            self.windows = windows
            self.hidden = hidden
        }

        public init(pid: pid_t, hidePasswordManagers: Bool, behind: Bool = false) {
            let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
            self.init(pid: pid, windows: list.compactMap { w in
                guard let owner = w[kCGWindowOwnerPID as String] as? pid_t, let layer = w[kCGWindowLayer as String] as? Int,
                      let b = w[kCGWindowBounds as String] as? NSDictionary,
                      let r = CGRect(dictionaryRepresentation: b as CFDictionary) else { return nil }
                return (owner, layer, r)
            }, hidden: hidePasswordManagers
                ? PasswordManagers.rects(list) { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier } : [], behind: behind)
        }

        func hides(_ p: CGPoint) -> Bool { hidden.contains { $0.contains(p) } }

        /// The first normal window at the point decides; the app's own menus
        /// and panels count as its windows, other apps' floating ones (the
        /// Dock, this overlay) do not cover it.
        func shows(_ p: CGPoint) -> Bool {
            guard !hides(p) else { return false }
            return windows.first { ($0.pid == pid || $0.layer == 0) && $0.frame.contains(p) }?.pid == pid
        }
    }
}
