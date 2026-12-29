import AppKit
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Asked for its role, like Chrome's application object is.
private final class AskedApplication: NSApplication {
    nonisolated(unsafe) static var asked: [String] = []
    override func accessibilityAttributeValue(_ attribute: NSAccessibility.Attribute) -> Any? {
        Self.asked.append(attribute.rawValue)
        return super.accessibilityAttributeValue(attribute)
    }
}

@Suite(.serialized) struct WakeTests {
    /// Chrome lists nothing inside its pages until something asks the app for its role, so that comes before its windows.
    @MainActor @Test func aReadAsksTheAppItselfForItsRole() {
        let app = NSApplication.shared
        app.finishLaunching()
        let was: AnyClass = type(of: app)
        object_setClass(app, AskedApplication.self)
        defer { object_setClass(app, was) }
        AskedApplication.asked = []
        let m = Mapping(shotW: 1280, shotH: 831, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1512, heightPt: 982, scale: 2))
        nonisolated(unsafe) var done = false
        DispatchQueue.global().async {
            _ = AXSearch.collect(of: .current, mapping: m, limit: 10, maxNodes: 10)
            done = true
        }
        let end = Date().addingTimeInterval(5)
        while !done, Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
        #expect(done && AskedApplication.asked.first == "AXRole")
    }
}
