import CoreGraphics
import Foundation

/// The processes macOS draws its own questions with: privacy and screen
/// recording alerts, passwords, Touch ID, Gatekeeper. Only the user answers
/// those, so nothing is clicked, pressed or typed there in any mode, and no
/// approval changes it. Matched by bundle id, else by the process name (the
/// password window runs as another user, whose bundle id cannot be read).
public enum SystemAlerts {
    /// Lower case. CoreServicesUIAgent's real id is com.apple.coreservices.uiagent; both spellings are listed.
    static let bundleIDs: Set<String> = [
        "com.apple.usernotificationcenter", "com.apple.securityagent",
        "com.apple.coreservices.uiagent", "com.apple.coreservicesuiagent",
        "com.apple.localauthentication.uiagent", "com.apple.accessibility.universalaccessauthwarn",
        "com.apple.authorizationhost",
    ]
    static let names: Set<String> = [
        "usernotificationcenter", "securityagent", "coreservicesuiagent", "coreautha", "universalaccessauthwarn", "authorizationhost",
    ]

    public static func matches(bundleID: String?, name: String?) -> Bool {
        bundleID.map { bundleIDs.contains($0.lowercased()) } == true || name.map { names.contains($0.lowercased()) } == true
    }

    /// Where those questions are on screen (Quartz global points), from a
    /// CGWindowList answer. What lies above them does not count: an overlay
    /// that lets clicks through would hide the alert that takes them.
    public static func rects(_ windows: [[String: Any]], bundleOf: (pid_t) -> String?) -> [CGRect] {
        windows.compactMap { w in
            guard let pid = (w[kCGWindowOwnerPID as String] as? NSNumber).map({ pid_t($0.int32Value) }),
                  ((w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1) > 0,
                  let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: b as CFDictionary), r.width > 1, r.height > 1,
                  matches(bundleID: bundleOf(pid), name: w[kCGWindowOwnerName as String] as? String)
            else { return nil }
            return r
        }
    }
}
