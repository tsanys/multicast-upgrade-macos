// Generates the 1024x1024 master icon PNG for the macOS app bundle.
// Usage: swift packaging/make_icon.swift /path/to/icon_1024.png
import AppKit
import Foundation

let outputPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon_1024.png"
let canvas: CGFloat = 1024
let image = NSImage(size: NSSize(width: canvas, height: canvas))

image.lockFocus()
NSGraphicsContext.current?.imageInterpolation = .high

let inset: CGFloat = 100
let rect = NSRect(x: inset, y: inset, width: canvas - inset * 2, height: canvas - inset * 2)
let radius = rect.width * 0.2237
let body = NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)

let top = NSColor(srgbRed: 0.24, green: 0.60, blue: 1.0, alpha: 1.0)
let bottom = NSColor(srgbRed: 0.0, green: 0.29, blue: 0.80, alpha: 1.0)
if let gradient = NSGradient(starting: top, ending: bottom) {
    gradient.draw(in: body, angle: -90)
}

// Soft inner rim highlight.
NSColor(white: 1.0, alpha: 0.22).setStroke()
let rim = NSBezierPath(
    roundedRect: rect.insetBy(dx: 5, dy: 5),
    xRadius: radius - 5,
    yRadius: radius - 5
)
rim.lineWidth = 7
rim.stroke()

// White up/down transfer glyph.
if let symbol = NSImage(systemSymbolName: "arrow.up.arrow.down", accessibilityDescription: nil) {
    let config = NSImage.SymbolConfiguration(pointSize: 360, weight: .semibold)
    if let configured = symbol.withSymbolConfiguration(config) {
        let glyphSize = configured.size
        let tinted = NSImage(size: glyphSize)
        tinted.lockFocus()
        configured.draw(at: .zero, from: .zero, operation: .sourceOver, fraction: 1.0)
        NSColor.white.set()
        NSRect(origin: .zero, size: glyphSize).fill(using: .sourceAtop)
        tinted.unlockFocus()
        let target = NSRect(
            x: (canvas - glyphSize.width) / 2,
            y: (canvas - glyphSize.height) / 2,
            width: glyphSize.width,
            height: glyphSize.height
        )
        tinted.draw(in: target, from: .zero, operation: .sourceOver, fraction: 1.0)
    }
}

image.unlockFocus()

guard
    let tiff = image.tiffRepresentation,
    let rep = NSBitmapImageRep(data: tiff),
    let png = rep.representation(using: .png, properties: [:])
else {
    fputs("Failed to render icon\n", stderr)
    exit(1)
}
try png.write(to: URL(fileURLWithPath: outputPath))
