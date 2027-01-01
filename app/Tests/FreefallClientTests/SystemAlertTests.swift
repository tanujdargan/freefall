import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Questions macOS asks (screen recording, passwords, Gatekeeper) are the
/// user's alone: nothing reaches them in either acting mode, whether or not
/// the line was approved. Offline: recorded events, no real window.
@Suite struct SystemAlertTests {
    static let alert = CGRect(x: 100, y: 100, width: 200, height: 100)
    static let map = Mapping(shotW: 1000, shotH: 1000,
                             display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 1000, scale: 1))

    func executor(_ mode: InputMode, alerts: [CGRect] = [alert]) -> (Executor, RecordingPoster) {
        let poster = RecordingPoster()
        let e = Executor(mode: mode, poster: poster)
        e.systemAlerts = { alerts }
        e.typesIntoSecureField = { false }
        e.pointerLocation = { (150, 150) }
        e.frontmostPID = { 1_500_000 }
        e.readFocus = { _ in .element(FocusedInput(role: "AXTextField", editable: true)) }
        e.menuTakesKeys = { _ in false }
        e.openMenuItemAt = { _ in nil }
        e.ownWindowAt = { _ in false }
        return (e, poster)
    }

    @Test(arguments: [InputMode.background, .drive])
    func nothingIsPressedInsideAnAlertEvenWhenApproved(mode: InputMode) {
        let (e, poster) = executor(mode)
        let lines: [Command] = [
            .click(x: 150, y: 150, button: .left, count: 1),
            .click(x: 150, y: 150, button: .right, count: 1),
            .click(x: 150, y: 150, button: .left, count: 2),
            .scroll(x: 150, y: 150, dx: 0, dy: 100),
            .drag(x1: 500, y1: 500, x2: 150, y2: 150),
        ]
        for line in lines {
            let out = e.execute(line, mapping: Self.map, confirmed: true)
            #expect(!out.ok && out.error == Executor.systemAlertRefused, "\(line)")
        }
        #expect(poster.log.isEmpty && e.postedCount == 0)
    }

    @Test func cursorSendsNoKeysWhileAnAlertIsUpButStillClicksElsewhere() {
        let (e, poster) = executor(.drive)
        for line in [Command.press(keys: ["return"]), .type(text: "yes")] {
            #expect(e.execute(line, mapping: Self.map, confirmed: true).error == Executor.systemAlertRefused)
        }
        #expect(poster.log.isEmpty)
        #expect(e.execute(.click(x: 700, y: 700, button: .left, count: 1), mapping: Self.map).ok)
        let (clear, typed) = executor(.drive, alerts: [])
        #expect(clear.execute(.press(keys: ["return"]), mapping: Self.map).ok && !typed.log.isEmpty)
    }

    @Test func anAlertThatOpensWhileTypingStopsTheRest() {
        let (e, poster) = executor(.drive)
        var looks = 0
        e.systemAlerts = { looks += 1; return looks <= 3 ? [] : [Self.alert] }
        let long = String(repeating: "abcdefghij", count: 40)
        #expect(e.execute(.type(text: long), mapping: Self.map).error == Executor.systemAlertRefused)
        let typed = poster.log.compactMap(\.0.text).joined()
        #expect(!typed.isEmpty && typed.count < long.count)
    }

    @Test func keysNeverGoToTheProcessThatAsks() {
        let (e, _) = executor(.background)
        e.asksForSystem = { $0 == 42 }
        #expect(e.reachesSystemAlert([OSEvent(.keyDown, key: "return")], keysTo: .process(42)))
        #expect(!e.reachesSystemAlert([OSEvent(.keyDown, key: "return")], keysTo: .process(43)))
        #expect(!e.reachesSystemAlert([OSEvent(.keyUp, key: "return"), OSEvent(.mouseUp)], keysTo: .process(42)))
    }

    @Test func aPromptInsideAnAppsWindowIsNotPressed() throws {
        let (e, poster) = executor(.background, alerts: [])
        let node = AXNode.application(pid: 1)  // never acted on, only its pid is read
        e.asksForSystem = { $0 == 1 }
        let out = try #require(e.axClick(node, planned: [], cursor: .zero))
        #expect(!out.ok && out.error == Executor.systemAlertRefused && poster.log.isEmpty)
    }

    @Test func findsAlertsByBundleOrProcessName() {
        #expect(SystemAlerts.matches(bundleID: "com.apple.UserNotificationCenter", name: nil))
        #expect(SystemAlerts.matches(bundleID: "com.apple.accessibility.universalAccessAuthWarn", name: nil))
        #expect(SystemAlerts.matches(bundleID: nil, name: "SecurityAgent"))  // runs as another user
        #expect(!SystemAlerts.matches(bundleID: "com.apple.Safari", name: "Safari"))
        #expect(!SystemAlerts.matches(bundleID: nil, name: nil))
        func window(_ pid: Int, _ x: Double, alpha: Double = 1, w: Double = 200) -> [String: Any] {
            [kCGWindowOwnerPID as String: NSNumber(value: pid), kCGWindowAlpha as String: NSNumber(value: alpha),
             kCGWindowLayer as String: NSNumber(value: 8),
             kCGWindowBounds as String: ["X": x, "Y": 100.0, "Width": w, "Height": 100.0] as NSDictionary]
        }
        // An app's overlay over the whole screen comes first and does not hide the alert.
        let windows = [window(7, 0, w: 2000), window(42, 100), window(42, 900, alpha: 0)]
        #expect(SystemAlerts.rects(windows) { $0 == 42 ? "com.apple.UserNotificationCenter" : "com.example.overlay" } == [Self.alert])
    }
}
