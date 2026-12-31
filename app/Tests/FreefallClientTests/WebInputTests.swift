import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Background input into web pages: a click that lands or fails, focus that
/// has really moved, and a field that ends up with the text it was given.
/// Only fake AX attributes and a recording poster. No app is opened.
@Suite struct WebInputTests {
    final class Field {
        var value: String
        var range = NSRange(location: 0, length: 0)
        var takes: Set<String>
        var writes = 0

        init(_ value: String, takes: Set<String> = [kAXValueAttribute, kAXSelectedTextAttribute]) {
            self.value = value
            self.takes = takes
            range = NSRange(location: value.utf16.count, length: 0)
        }

        var field: Executor.AXTextField {
            var f = Executor.AXTextField(readValue: { self.value }, isSettable: { _ in true }, set: { attribute, text in
                self.writes += 1
                guard self.takes.contains(attribute) else { return true }  // says yes, does nothing
                self.value = attribute == kAXValueAttribute ? text
                    : (self.value as NSString).replacingCharacters(in: self.range, with: text)
                return true
            })
            f.readRange = { self.range }
            f.setRange = { self.range = $0; return true }
            return f
        }
    }

    func executor() -> (Executor, RecordingPoster) {
        let poster = RecordingPoster()
        let ex = Executor(mode: .background, poster: poster)
        ex.axTypeSettleTimeout = 0
        ex.axTypeSleep = { _ in }
        return (ex, poster)
    }

    @Test func aScrollCountsOnlyWhenTheContentMoved() {
        let still = CGPoint(x: 10, y: 80), down = CGSize(width: 0, height: 500), before = [still, CGPoint(x: 10, y: 300), nil]
        func marks(_ now: [CGPoint?]) -> [() -> CGPoint?] { now.map { p in { p } } }
        #expect(Executor.moved(marks([still, CGPoint(x: 10, y: 120), nil]), from: before, by: down))  // a header that stays is no "no"
        #expect(!Executor.moved(marks(before), from: before, by: down))
        #expect(!Executor.moved(marks([still, CGPoint(x: 10, y: 400), nil]), from: before, by: down))  // the other way
        #expect(!Executor.moved(marks([nil, nil, still]), from: before, by: down))  // unreadable is no proof
    }

    @Test func aPageScrollIsOneTryAndSendsAKeyOnlyToThePageItself() {
        for (dy, focused, expected) in [(CGFloat(800), true, "pagedown"), (-800, true, "pageup"), (800, false, "show 800"),
                                        (490, true, "pagedown"), (200, true, "show 200")] {
            for lands in [true, false] {
                let (ex, poster) = executor()
                ex.scrollSettleTimeout = 0
                var did: [String] = [], y: CGFloat = 0
                let page = Executor.WebPage(height: 1000, focused: { focused },
                                            key: { did.append($0); if lands { y -= dy }; return true },
                                            show: { did.append("show \(Int($0))"); if lands { y -= dy }; return true })
                let out = ex.scrollPage(page, by: CGSize(width: 0, height: dy), marks: [{ CGPoint(x: 0, y: y) }])
                #expect(did == [expected] && out.ok && poster.log.isEmpty)
                #expect(out.observed["unverified"] == (lands ? nil : "true"))
            }
        }
    }

    final class Part {
        var name: String, frame: CGRect, children: [Part], shows: Bool
        weak var parent: Part?
        init(_ name: String, _ y: CGFloat, _ height: CGFloat, shows: Bool = true, _ children: [Part] = []) {
            self.name = name
            self.shows = shows
            self.children = children
            frame = CGRect(x: 0, y: y, width: 100, height: height)
            for c in children { c.parent = self }
        }
    }

    let view = CGRect(x: 0, y: 100, width: 100, height: 900)

    func beyond(_ down: Bool, from start: Part, in page: Part) -> String? {
        let tree = Executor.PageTree<Part>(children: { $0.children }, parent: { $0.parent }, same: { $0 === $1 }, frame: { $0.frame }, shows: { $0.shows })
        return Executor.beyond(view, down: down, from: start, in: page, tree)?.name
    }

    /// As Chrome reports a scrolled page: all that is out of view sits at the
    /// edge with no height, and the container is one point high at the top.
    @Test func theNextPartOutOfViewIsFoundInPageOrder() {
        let start = Part("start", 400, 20), contents = Part("contents", 120, 20)
        let page = Part("page", 100, 900, [
            Part("everything", 100, 1, [
                Part("title", 100, 0), contents,
                Part("main", 100, 1, [
                    Part("intro", 100, 0), Part("just above", 100, 0),
                    Part("lead", 130, 100), start, Part("low", 900, 40),
                    Part("next", 1000, 0, [Part("just below", 1000, 0)]), Part("far", 1000, 0),
                ]),
                Part("page end", 1000, 0),
            ]),
        ])
        #expect(beyond(true, from: start, in: page) == "just below")
        #expect(beyond(false, from: start, in: page) == "just above")
    }

    @Test func aJumpInPageOrderIsNotFollowed() {
        // Nothing in view reaches the top edge, so what comes before may be anywhere above.
        let start = Part("start", 700, 20)
        let page = Part("page", 100, 900, [Part("top of the page", 100, 0), start, Part("last", 960, 20)])
        #expect(beyond(false, from: start, in: page) == nil)
        #expect(beyond(true, from: start, in: page) == nil)  // the end of the page is in view
    }

    @Test func aScrollStartsFromTextInTheMiddleColumn() {
        let p = CGPoint(x: 5, y: 500), text = CGRect(x: 40, y: 565, width: 20, height: 20)
        func pick(_ hit: (CGPoint) -> (String, Bool, CGRect?)?) -> String? { Executor.textInView(view, near: p, hit: hit) }
        #expect(pick { q in text.contains(q) ? ("text", true, text) : ("page", false, view) } == nil)  // no point falls on it
        let line = CGRect(x: 40, y: 590, width: 20, height: 40)
        #expect(pick { q in line.contains(q) ? ("text", true, line) : ("page", false, view) } == "text")
        #expect(pick { _ in ("old", true, CGRect(x: 40, y: 0, width: 20, height: 5)) } == nil)  // a frame from before the last scroll
    }

    @Test func aPageThatCannotScrollIsAFailureAndUnreadableIsNotSuccess() {
        let (ex, _) = executor()
        ex.scrollSettleTimeout = 0
        var keys = 0
        var page = Executor.WebPage(height: 1000, focused: { false }, key: { _ in keys += 1; return true }, show: { _ in false })
        #expect(ex.scrollPage(page, by: CGSize(width: 0, height: 800), marks: []).error == "background_scroll")
        #expect(ex.scrollPage(page, by: CGSize(width: 800, height: 0), marks: []).error == "background_scroll")
        #expect(keys == 0)
        page.show = { _ in true }
        #expect(ex.scrollPage(page, by: CGSize(width: 0, height: 800), marks: [{ nil }]).observed["unverified"] == "true")
    }

    @Test func fillingAOneLineFieldReplacesWhatItHeld() {
        let (ex, _) = executor()
        for start in ["1", "2", "", "12 old words"] {
            let seats = Field(start)
            for _ in 0..<2 { #expect(ex.axFill("2", field: seats.field, singleLine: true)?.ok == true) }
            #expect(seats.value == "2")  // not "12", "22" or "222", however often it is filled
        }
        // A field that takes no whole value: its text is selected and replaced.
        let picky = Field("old", takes: [kAXSelectedTextAttribute])
        #expect(ex.axFill("new", field: picky.field, singleLine: true)?.via == "ax-insert" && picky.value == "new")
    }

    @Test func aLineBreakInAOneLineFieldPressesReturn() {
        #expect(Executor.lineThenReturn("lamps\n", role: "AXTextField") == "lamps")
        #expect(Executor.lineThenReturn("lamps", role: "AXTextField") == nil)
        #expect(Executor.lineThenReturn("Dear Ada\n", role: "AXTextArea") == nil)  // there it is a new line
        #expect(Executor.lineThenReturn("a\nb\n", role: "AXTextField") == nil)
        let (ex, _) = executor()
        let address = Field("old address")
        var returns = 0
        let fill = { ex.axFill($0, field: address.field, singleLine: true) }
        #expect(ex.enter("lamps", fill: fill, pressReturn: { returns += 1; return true })?.ok == true)
        #expect(address.value == "lamps" && returns == 1)
        // The text did not get there: Return would submit something else.
        let stuck = Field("old", takes: [])
        #expect(ex.enter("lamps", fill: { ex.axFill($0, field: stuck.field, singleLine: true) }, pressReturn: { returns += 1; return true })?.ok == false)
        #expect(returns == 1)
    }

    @Test func aTextAreaKeepsWhatItHeld() {
        let (ex, _) = executor()
        let notes = Field("Dear Ada, ")
        #expect(ex.axFill("hello", field: notes.field, singleLine: false)?.ok == true)
        #expect(notes.value == "Dear Ada, hello")
    }

    @Test func aFieldThatIgnoresTheTextIsAFailureNotAnAppend() {
        let (ex, poster) = executor()
        let stuck = Field("old", takes: [])
        let out = ex.axFill("new", field: stuck.field, singleLine: true)
        #expect(out?.ok == false && out?.error == "replacement_unverified")
        #expect(stuck.value == "old" && poster.log.isEmpty)
    }

    @Test func aPressInAPageCountsOnlyOnceItShows() {
        let (ex, _) = executor()
        ex.toggleSettleTimeout = 0
        var value = "0", presses = 0, keys: [String] = []
        func control(_ role: String, presses takesPress: Bool, space takesSpace: Bool, focus: Bool = true) -> Executor.PageControl {
            let set = { value = role == "AXRadioButton" ? "1" : value == "1" ? "0" : "1" }
            return .init(role: role, value: { value }, focus: { focus },
                         press: { presses += 1; if takesPress { set() }; return true },  // a browser says yes either way
                         key: { keys.append($0); if takesSpace { set() }; return true })
        }
        #expect(ex.pressInPage(control("AXCheckBox", presses: true, space: true))?.via == "ax-press" && value == "1")
        #expect(keys.isEmpty)  // never toggled back
        #expect(ex.pressInPage(control("AXCheckBox", presses: false, space: true))?.via == "pid-events" && value == "0")
        #expect(ex.pressInPage(control("AXRadioButton", presses: false, space: false)) == nil)  // dropped: a failure
        value = "1"
        presses = 0
        #expect(ex.pressInPage(control("AXRadioButton", presses: true, space: true))?.ok == true && presses == 0)  // already chosen
        // A button shows no state, so a press the page may drop is not enough:
        // it gets the key, once it has keyboard focus.
        keys = []
        for role in ["AXButton", "AXLink"] {
            #expect(ex.pressInPage(control(role, presses: true, space: true))?.observed["unverified"] == nil)
        }
        #expect(keys == ["space", "return"] && presses == 0)
        #expect(ex.pressInPage(control("AXButton", presses: true, space: true, focus: false))?.observed["unverified"] == "true")
        // A browser that leaves the state blank: pressed once, and marked.
        value = ""
        keys = []
        #expect(ex.pressInPage(control("AXCheckBox", presses: true, space: false))?.observed["unverified"] == "true")
        #expect(keys == ["space"] && presses == 1)
    }

    @Test func aTabPressCountsOnlyOnceTheTabIsSelected() {
        let (ex, _) = executor()
        ex.tabSettleTimeout = 0
        var value: String? = "0", presses = 0, keys = 0
        func tab(selects: Bool, accepts: Bool = true) -> Executor.PageControl {
            .init(role: "AXRadioButton", value: { value }, focus: { true },
                  press: { presses += 1; if selects { value = "1" }; return accepts }, key: { _ in keys += 1; return true })
        }
        let dropped = ex.pressTab(tab(selects: false))  // Chrome said yes and nothing changed
        #expect(!dropped.ok && dropped.error == "background_click" && presses == 1)
        #expect(!ex.pressTab(tab(selects: false, accepts: false)).ok)
        let taken = ex.pressTab(tab(selects: true))
        #expect(taken.ok && taken.via == "ax-press" && taken.observed["unverified"] == nil && presses == 3)
        #expect(ex.pressTab(tab(selects: true)).ok && presses == 3)  // already selected
        value = nil
        #expect(ex.pressTab(tab(selects: false)).observed["unverified"] == "true")
        #expect(keys == 0)
    }

    /// Chrome answers "success" to a press on a plain card's text, which lists no press action.
    @Test func onlyAnElementThatListsAPressTakesOne() {
        #expect(!Executor.takesPress(["AXShowMenu", "AXScrollToVisible"]))
        #expect(Executor.takesPress(["AXPress", "AXShowMenu"]))
    }

    @Test func focusCountsOnlyOnceTheAppReportsIt() {
        let (ex, _) = executor()
        var asked = 0
        #expect(ex.waitFocused { asked += 1; return asked == 4 })  // a browser moves it a moment later
        #expect(asked == 4)
        ex.focusSettleTimeout = 0
        #expect(!ex.waitFocused { false })
    }

    @Test func aBackgroundClickAWebPageDropsIsNotReportedAsDone() {
        let (ex, poster) = executor()
        ex.resolveOpen = { _ in .app(path: "/tmp/FixtureApp.app") }
        ex.performOpen = { _, _ in nil }
        ex.runningPID = { _ in 42 }
        _ = ex.execute(.open(target: "FixtureApp"), mapping: nil)
        ex.preferAX = false  // nothing there takes an accessibility press
        // Far off every screen, so no window is under the point.
        let far = Mapping(shotW: 100, shotH: 100, display: DisplayGeometry(id: 1, x: -90_000, y: -90_000, widthPt: 100, heightPt: 100, scale: 1))
        ex.overWebPage = { _, _ in true }
        let out = ex.execute(.click(x: 5, y: 5, button: .left, count: 1), mapping: far)
        #expect(!out.ok && out.error == Executor.webClickRefused && poster.log.isEmpty)
        ex.overWebPage = { _, _ in false }  // a native app takes it
        #expect(ex.execute(.click(x: 5, y: 5, button: .left, count: 1), mapping: far).ok && !poster.log.isEmpty)
    }

    @Test func aWholeScreenTableListsOnlyWhatTheScreenshotShows() {
        let front = CGRect(x: 0, y: 0, width: 100, height: 100), wide = CGRect(x: 0, y: 0, width: 400, height: 400)
        let shown = ElementReader.Shown(pid: 7, windows: [
            (pid: 9, layer: 25, frame: wide),  // an overlay or the Dock covers nothing
            (pid: 7, layer: 101, frame: CGRect(x: 50, y: 50, width: 20, height: 20)),  // the app's own open menu
            (pid: 8, layer: 0, frame: front),
            (pid: 7, layer: 0, frame: wide),
        ], hidden: [CGRect(x: 300, y: 300, width: 50, height: 50)])
        #expect(shown.shows(CGPoint(x: 200, y: 200)))
        #expect(!shown.shows(CGPoint(x: 10, y: 10)))  // behind another app's window
        #expect(shown.shows(CGPoint(x: 60, y: 60)))
        #expect(!shown.shows(CGPoint(x: 310, y: 310)))  // blacked out as a password manager
        #expect(!shown.shows(CGPoint(x: 900, y: 900)))
    }

    @Test func aNewTaskLeavesTheLastAppOnlyWhenTheUserChangedApps() {
        let (ex, _) = executor()
        ex.runningPID = { _ in 4242 }
        ex.performOpen = { _, _ in nil }
        ex.resolveOpen = { .app(path: "/Applications/\($0).app") }
        ex.frontmostPID = { 11 }
        #expect(ex.open("Calculator").ok && ex.worksBehind)
        ex.startTask()
        #expect(ex.actingPID == 4242)  // "now add two": still there, behind the same window
        ex.frontmostPID = { 12 }
        ex.startTask()
        #expect(ex.lastPID == nil && !ex.worksBehind)
    }
}
