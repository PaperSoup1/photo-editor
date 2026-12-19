// Opens a page in Safari's engine without showing a window. tests/run.py stops it when the page reports back.
import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let size = NSRect(x: 0, y: 0, width: 1440, height: 900)
let window = NSWindow(contentRect: size.offsetBy(dx: -3000, dy: -3000), styleMask: [.borderless], backing: .buffered, defer: false)
let view = WKWebView(frame: size)
window.contentView = view
window.orderBack(nil)
view.load(URLRequest(url: URL(string: CommandLine.arguments[1])!))
app.run()
