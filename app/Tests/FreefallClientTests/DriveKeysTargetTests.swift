import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Drive posts keys as HID events, so they land in the app in front. The
/// state report's `keys_bundle` must name that app, not the app an element
/// line last acted in: `press #N` in a browser, then `open "TextEdit"` in
/// Drive, reported the browser, and the brain counted a focus read of
/// TextEdit as read in another app. Offline: no AX read,
/// no capture, no input tap.
@MainActor @Suite struct DriveKeysTargetTests {
    func session(_ mode: InputMode) -> (ClientSession, Executor) {
        var cfg = SessionConfig()
        cfg.mode = mode
        cfg.captureEnabled = false
        cfg.inputTap = false
        let s = ClientSession(config: cfg)
        s.readingFocus = true  // no AX read of the app in front
        s.connection.sentTap = { _ in }
        return (s, s.executor)
    }

    @Test func driveKeysGoToTheAppInFrontNotWhereAnElementLineLastActed() {
        let (s, e) = session(.drive)
        e.lastPID = 4242  // a press #N in the browser
        e.frontmostPID = { 5151 }  // the app Drive opened, now in front
        #expect(e.keysTarget() == .app(5151))
        #expect(s.reportedKeysPID() == 5151)
        // Freefall in front: keys go nowhere, never to the browser behind.
        let own = e.ownPID
        e.frontmostPID = { own }
        #expect(e.keysTarget() == .none)
        e.frontmostPID = { nil }
        #expect(e.keysTarget() == .none)
    }

    @Test func backgroundKeysStillGoWhereTheLastLineWent() {
        let (s, e) = session(.background)
        e.lastPID = 4242
        e.frontmostPID = { 5151 }
        #expect(e.keysTarget() == .app(4242))
        #expect(s.reportedKeysPID() == 4242)
    }

    @Test func aNewBackgroundRequestFollowsTheUserToAnotherApp() {
        let (s, e) = session(.background)
        e.frontmostPID = { 5151 }
        e.lastPID = 4242
        func start(_ id: String) {
            s.noteTask(TaskUpdated(taskID: id, state: "active", title: "Next", origin: "user"))
            s.work.sync {}
        }
        start("one")
        #expect(e.keysTarget() == .app(4242))
        e.frontmostPID = { 6161 }
        start("one")
        #expect(e.keysTarget() == .app(4242))
        start("two")
        #expect(e.keysTarget() == .app(6161))
    }
}
