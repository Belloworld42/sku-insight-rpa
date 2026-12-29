import Foundation
import AppKit
import CoreGraphics
import Vision
import ApplicationServices

// DURpaCore: native macOS RPA primitives for driving the target marketplace desktop (iOS-wrapper) app.
// All coordinates use global display points with top-left origin (matching CGDisplayBounds / screencapture).

func jsonOut(_ obj: Any) {
    let data = try! JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys])
    print(String(data: data, encoding: .utf8)!)
}

func fail(_ msg: String) -> Never {
    jsonOut(["ok": false, "error": msg])
    exit(1)
}

func displayScale() -> CGFloat {
    NSScreen.main?.backingScaleFactor ?? 2.0
}

// Uses /usr/sbin/screencapture (ScreenCaptureKit-backed on modern macOS).
@discardableResult
func captureScreen(windowId: CGWindowID? = nil, rect: CGRect? = nil, to path: String) -> Bool {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    var a = ["-x"]
    if let wid = windowId { a += ["-l", String(wid)] }
    if let r = rect { a += ["-R", "\(Int(r.origin.x)),\(Int(r.origin.y)),\(Int(r.width)),\(Int(r.height))"] }
    a.append(path)
    p.arguments = a
    do { try p.run(); p.waitUntilExit(); return p.terminationStatus == 0 } catch { return false }
}

func imageSize(_ path: String) -> (Int, Int)? {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return nil }
    return (cg.width, cg.height)
}

func postMouse(_ type: CGEventType, _ x: Double, _ y: Double, button: CGMouseButton = .left, clicks: Int64 = 1) {
    let point = CGPoint(x: x, y: y)
    let ev = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: button)!
    if clicks > 1 { ev.setIntegerValueField(.mouseEventClickState, value: clicks) }
    ev.post(tap: .cghidEventTap)
    usleep(30000)
}

func postScroll(_ x: Double, _ y: Double, _ dy: Int64) {
    CGEvent(mouseEventSource: nil, mouseType: .scrollWheel, mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left)!.also { ev in
        ev.setIntegerValueField(.scrollWheelEventDeltaAxis1, value: dy)
        ev.setIntegerValueField(.scrollWheelEventPointDeltaAxis1, value: dy * 10)
        ev.setIntegerValueField(.scrollWheelEventInstantMouser, value: 1)
        ev.post(tap: .cghidEventTap)
    }
}

extension CGEvent {
    func also(_ f: (CGEvent) -> Void) -> CGEvent { f(self); return self }
}

func keyCode(for name: String) -> CGKeyCode? {
    let map: [String: CGKeyCode] = [
        "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
        "esc": 53, "escape": 53, "up": 126, "down": 125, "left": 123, "right": 124,
        "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "cmd": 55, "shift": 56,
        "ctrl": 59, "alt": 58, "f5": 96, "f6": 97,
        "a": 0, "b": 11, "c": 8, "d": 2, "e": 14, "f": 3, "g": 5, "h": 4, "i": 34,
        "j": 38, "k": 40, "l": 37, "m": 46, "n": 45, "o": 31, "p": 35, "q": 12,
        "r": 15, "s": 1, "t": 17, "u": 32, "v": 9, "w": 13, "x": 7, "y": 16, "z": 6
    ]
    return map[name.lowercased()]
}

func postKey(_ code: CGKeyCode, down: Bool, flags: CGEventFlags = []) {
    let ev = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down)!
    ev.flags = flags
    ev.post(tap: .cghidEventTap)
}

func typeText(_ text: String) {
    for ch in text.unicodeScalars {
        let s = String(ch)
        let src = CGEventSource(stateID: .hidSystemState)
        // Use keyboard layout-independent Unicode event for CJK and punctuation
        let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true)!
        let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false)!
        var utf16 = Array(s.utf16)
        down.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
        up.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
        down.post(tap: .cghidEventTap)
        up.post(tap: .cghidEventTap)
        usleep(12000)
    }
}

func runOCR(_ path: String, languages: [String]) -> [[String: Any]] {
    guard let image = NSImage(contentsOfFile: path),
          let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else { fail("cannot load image: \(path)") }
    let w = cg.width, h = cg.height
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = languages
    req.usesLanguageCorrection = true
    req.minimumTextHeight = 0.008
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try! handler.perform([req])
    var out: [[String: Any]] = []
    for obs in req.results ?? [] {
        guard let cand = obs.topCandidates(1).first else { continue }
        let bb = obs.boundingBox // normalized, bottom-left origin
        out.append([
            "text": cand.string,
            "conf": Double(cand.confidence),
            "x": Double(bb.minX * CGFloat(w)),
            "y": Double((1 - bb.maxY) * CGFloat(h)),
            "w": Double(bb.width * CGFloat(w)),
            "h": Double(bb.height * CGFloat(h))
        ])
    }
    return out
}

let args = Array(CommandLine.arguments.dropFirst())
let cmd = args.first ?? "help"

switch cmd {
case "status":
    jsonOut([
        "ok": true,
        "accessibility": AXIsProcessTrusted(),
        "screen": ["width": Double(NSScreen.main?.frame.width ?? 0), "height": Double(NSScreen.main?.frame.height ?? 0), "scale": Double(displayScale())]
    ])

case "prompt":
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    let trusted = AXIsProcessTrustedWithOptions(opts)
    jsonOut(["ok": true, "accessibility": trusted])

case "activate":
    let bundle = args.count >= 2 ? args[1] : "com.siwuai.duapp"
    let app = NSWorkspace.shared.runningApplications.first { $0.bundleIdentifier == bundle }
    let ok = app?.activate(options: [.activateAllWindows]) ?? false
    usleep(250000)
    jsonOut(["ok": ok, "bundle": bundle])

case "windows":
    let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    var out: [[String: Any]] = []
    for w in list {
        guard let layer = w[kCGWindowLayer as String] as? Int, layer == 0,
              let bounds = w[kCGWindowBounds as String] as? [String: Any],
              let owner = w[kCGWindowOwnerName as String] as? String else { continue }
        let name = w[kCGWindowName as String] as? String ?? ""
        out.append([
            "id": w[kCGWindowNumber as String] as? Int ?? 0,
            "owner": owner,
            "name": name,
            "x": bounds["X"] as? Double ?? 0,
            "y": bounds["Y"] as? Double ?? 0,
            "w": bounds["Width"] as? Double ?? 0,
            "h": bounds["Height"] as? Double ?? 0
        ])
    }
    jsonOut(["ok": true, "windows": out])

case "capture":
    var outPath = "/tmp/du_capture.png"
    var wid: CGWindowID? = nil
    var rect: CGRect? = nil
    var i = 1
    while i < args.count {
        switch args[i] {
        case "--out": i += 1; outPath = args[i]
        case "--window": i += 1; wid = CGWindowID(Int(args[i]) ?? 0)
        case "--rect":
            i += 1
            let parts = args[i].split(separator: ",").compactMap { Double($0) }
            if parts.count == 4 { rect = CGRect(x: parts[0], y: parts[1], width: parts[2], height: parts[3]) }
        default: break
        }
        i += 1
    }
    guard captureScreen(windowId: wid, rect: rect, to: outPath),
          let (w, h) = imageSize(outPath) else { fail("capture failed (Screen Recording permission?)") }
    jsonOut(["ok": true, "path": outPath, "width": w, "height": h])

case "ocr":
    guard args.count >= 2 else { fail("usage: ocr <image> [--en]") }
    let langs = args.contains("--en") ? ["en-US", "zh-Hans"] : ["zh-Hans", "en-US"]
    let items = runOCR(args[1], languages: langs)
    jsonOut(["ok": true, "items": items])

case "click":
    guard args.count >= 3, let x = Double(args[1]), let y = Double(args[2]) else { fail("usage: click <x> <y> [clicks]") }
    let clicks = args.count >= 4 ? Int64(args[3]) ?? 1 : 1
    postMouse(.leftMouseDown, x, y, clicks: clicks)
    postMouse(.leftMouseUp, x, y, clicks: clicks)
    jsonOut(["ok": true, "clicked": [x, y, clicks]])

case "move":
    guard args.count >= 3, let x = Double(args[1]), let y = Double(args[2]) else { fail("usage: move <x> <y>") }
    postMouse(.mouseMoved, x, y)
    jsonOut(["ok": true])

case "drag":
    guard args.count >= 5, let x1 = Double(args[1]), let y1 = Double(args[2]), let x2 = Double(args[3]), let y2 = Double(args[4]) else { fail("usage: drag x1 y1 x2 y2 [steps]") }
    let steps = args.count >= 6 ? Int(args[5]) ?? 20 : 20
    postMouse(.leftMouseDown, x1, y1)
    for s in 1...steps {
        let t = Double(s) / Double(steps)
        postMouse(.leftMouseDragged, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
        usleep(12000)
    }
    postMouse(.leftMouseUp, x2, y2)
    jsonOut(["ok": true])

case "scroll":
    guard args.count >= 4, let x = Double(args[1]), let y = Double(args[2]), let dy = Int64(args[3]) else { fail("usage: scroll x y deltaY") }
    postScroll(x, y, dy)
    jsonOut(["ok": true])

case "key":
    guard args.count >= 2, let code = keyCode(for: args[1]) else { fail("usage: key <name>") }
    var flags: CGEventFlags = []
    if args.contains("--cmd") { flags.insert(.maskCommand) }
    if args.contains("--shift") { flags.insert(.maskShift) }
    if args.contains("--alt") { flags.insert(.maskAlternate) }
    postKey(code, down: true, flags: flags)
    usleep(20000)
    postKey(code, down: false, flags: flags)
    jsonOut(["ok": true, "key": args[1]])

case "type":
    guard args.count >= 2 else { fail("usage: type <text>") }
    typeText(args[1])
    jsonOut(["ok": true, "typed": args[1]])

case "paste":
    guard args.count >= 2 else { fail("usage: paste <text>") }
    let pb = NSPasteboard.general
    pb.clearContents()
    pb.setString(args[1], forType: .string)
    postKey(9, down: true, flags: .maskCommand) // 'v'
    usleep(30000)
    postKey(9, down: false, flags: .maskCommand)
    usleep(120000)
    jsonOut(["ok": true, "pasted": args[1]])

case "hotkey":
    // hotkey <key> --cmd [--shift]
    guard args.count >= 2, let code = keyCode(for: args[1]) else { fail("usage: hotkey <key> --cmd") }
    var flags: CGEventFlags = []
    if args.contains("--cmd") { flags.insert(.maskCommand) }
    if args.contains("--shift") { flags.insert(.maskShift) }
    if args.contains("--alt") { flags.insert(.maskAlternate) }
    if args.contains("--ctrl") { flags.insert(.maskControl) }
    postKey(55, down: true, flags: flags)
    postKey(code, down: true, flags: flags)
    usleep(20000)
    postKey(code, down: false, flags: flags)
    postKey(55, down: false, flags: flags)
    jsonOut(["ok": true])

default:
    jsonOut(["ok": true, "commands": ["status", "windows", "capture", "ocr", "click", "move", "drag", "scroll", "key", "type", "hotkey"]])
}
