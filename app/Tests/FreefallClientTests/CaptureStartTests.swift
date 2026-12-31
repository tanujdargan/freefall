import Foundation
import Testing
@testable import FreefallClient
import FreefallCore

/// No screen capture or system permission prompt.
@MainActor
@Suite struct CaptureStartTests {
    @Test func aPidSelectionSurvivesRestartButRejectsPidReuse() throws {
        let id = try #require(ProcessIdentity.of(ProcessInfo.processInfo.processIdentifier))
        var config = SessionConfig()
        config.captureMode = .app
        config.targetApp = String(id.pid)
        let session = ClientSession(config: config)
        let replacement = ProcessIdentity(pid: id.pid, startSec: id.startSec + 1, startUsec: id.startUsec)
        #expect(session.configCapture().accepts(id))
        #expect(!session.configCapture().accepts(replacement))
    }

    @Test func aStaleLauncherSelectionCannotBindToTheCurrentProcess() throws {
        let current = try #require(ProcessIdentity.of(ProcessInfo.processInfo.processIdentifier))
        var options = CaptureOptions()
        let previous = ProcessIdentity(pid: current.pid, startSec: current.startSec - 1, startUsec: current.startUsec)
        let accepted = options.select(previous)
        #expect(!accepted)
        #expect(!options.accepts(current))
    }

    @Test func inputOnlyFollowsTheInstanceThatCaptureBound() {
        var config = SessionConfig()
        config.captureMode = .app
        config.targetApp = "FixtureApp"
        let session = ClientSession(config: config)
        let source = session.newCapturer()
        session.capturer = source
        let first = ProcessIdentity(pid: 42, startSec: 100, startUsec: 0)
        session.executor.targetAlive = { $0 == first }
        #expect(session.executor.targetPID(at: nil) == nil)
        source.bound = first
        #expect(session.executor.targetPID(at: .zero) == nil)
        source.captureStarted()
        #expect(session.executor.targetPID(at: nil) == 42)
        #expect(session.executor.targetPID(at: .zero) == 42)
        source.stop()
        #expect(session.executor.targetPID(at: nil) == nil)
    }

    @Test func anInterruptedStreamCannotAuthorizeInputDuringRestart() {
        var config = SessionConfig()
        config.captureMode = .app
        config.targetApp = "FixtureApp"
        let session = ClientSession(config: config)
        let source = session.newCapturer()
        session.capturer = source
        source.bound = ProcessIdentity(pid: 42, startSec: 1, startUsec: 0)
        source.captureStarted()
        #expect(session.sharedProcess == source.bound)
        source.streamStopped(NSError(domain: "Test", code: 1))
        source.captureStarted() // A late start completion must not restore access.
        #expect(session.sharedProcess == nil)
        #expect(session.restartsCapture(source))
    }

    @Test func anInterruptedPrivateStreamDropsQueuedInputAndOldMappings() {
        var config = SessionConfig()
        config.captureMode = .app
        config.targetApp = "FixtureApp"
        let session = ClientSession(config: config)
        let source = session.newCapturer()
        session.capturer = source
        session.queue = [WireCommand(cmdID: "later", line: "press return", mode: "background")]
        let table = session.tables.add([])
        session.captureStopped(source)
        defer { session.cancelCaptureRestart() }
        #expect(session.queue.isEmpty)
        #expect(session.tables.latest == nil)
        let next = session.tables.add([])
        #expect(next != table)
    }

    @Test func queuedFramesCannotOutliveTheStreamThatProducedThem() {
        let session = ClientSession(config: SessionConfig())
        let original = session.newCapturer()
        session.capturer = original
        #expect(!session.acceptsFrame(from: original))
        original.captureStarted()
        #expect(session.acceptsFrame(from: original))
        let replacement = session.newCapturer()
        replacement.captureStarted()
        session.capturer = replacement
        #expect(!session.acceptsFrame(from: original))
        replacement.streamStopped(NSError(domain: "Test", code: 1))
        #expect(!session.acceptsFrame(from: replacement))
    }

    @Test func reportsOneActionableErrorPerFailureAndAllowsRetry() {
        var config = SessionConfig()
        config.captureMode = .app
        config.targetApp = "PrivateTestTarget"
        let session = ClientSession(config: config)
        let source = ScreenCapturer(options: session.configCapture(), clock: session.clock) { _ in }
        session.capturer = source
        session.capturing = true
        var errors: [ErrorEvent] = []
        var logs: [String] = []
        session.events.error = { errors.append($0) }
        session.events.log = { logs.append($0) }
        let refused = NSError(domain: "Freefall", code: 2, userInfo: [NSLocalizedDescriptionKey: "PrivateTestTarget"])
        session.captureStartFailed(source, error: refused, permitted: false)
        session.captureStartFailed(source, error: refused, permitted: false)
        #expect(!session.capturing)
        #expect(errors == [ErrorEvent(code: "capture_start", message: "Check Screen Recording permission")])
        session.captureStartFailed(source, error: refused, permitted: true)
        #expect(errors.last?.message == "Show the shared app's window")
        #expect(!logs.joined().contains("PrivateTestTarget"))
        #expect(session.configCapture().mode == .app)
        #expect(session.configCapture().targetApp == config.targetApp)
    }

    @Test func distinguishesMissingSelectionFromOtherCaptureFailures() {
        var config = SessionConfig()
        config.captureMode = .app
        let session = ClientSession(config: config)
        let source = ScreenCapturer(options: session.configCapture(), clock: session.clock) { _ in }
        session.capturer = source
        var errors: [String] = []
        session.events.error = { errors.append($0.message) }
        session.captureStartFailed(source, error: NSError(domain: "Freefall", code: 2), permitted: true)
        session.captureStartFailed(source, error: NSError(domain: "Different", code: 2), permitted: true)
        #expect(errors == ["Choose an app to share", "Screen capture failed. Try reconnecting."])
        #expect(session.configCapture().mode == .app && session.configCapture().targetApp == nil)
    }

    @Test func ignoresLateFailureAfterReplacementOrClose() {
        let session = ClientSession(config: SessionConfig())
        let old = ScreenCapturer(options: CaptureOptions(), clock: session.clock) { _ in }
        let current = ScreenCapturer(options: CaptureOptions(), clock: session.clock) { _ in }
        session.capturer = current
        session.capturing = true
        var errors: [ErrorEvent] = []
        session.events.error = { errors.append($0) }
        let failure = NSError(domain: "Test", code: 1)
        session.captureStartFailed(old, error: failure, permitted: false)
        #expect(session.capturing && errors.isEmpty)
        session.close()
        session.captureStartFailed(current, error: failure, permitted: true)
        #expect(session.capturing && errors.isEmpty)
    }
}
