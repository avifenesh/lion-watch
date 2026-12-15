import AppKit

let file = URL(fileURLWithPath: CommandLine.arguments[1])
let destination = URL(fileURLWithPath: CommandLine.arguments[2])
guard let atlas = NSImage(contentsOf: file)?.cgImage(forProposedRect: nil, context: nil, hints: nil),
    let sprite = atlas.cropping(to: CGRect(x: 17, y: 0, width: 603, height: 607))
else { fatalError("Missing companion artwork") }
for edge in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let width = edge * scale
        let name = "icon_\(edge)x\(edge)" + (scale == 2 ? "@2x.png" : ".png")
        let rep = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: width,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
            isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        let gc = NSGraphicsContext(bitmapImageRep: rep)!
        NSGraphicsContext.current = gc
        let ctx = gc.cgContext
        let factor = CGFloat(width) / 1024
        ctx.scaleBy(x: factor, y: factor)
        let path = NSBezierPath(
            roundedRect: NSRect(x: 72, y: 72, width: 880, height: 880),
            xRadius: 212, yRadius: 212)
        NSGradient(
            starting: NSColor(srgbRed: 0.06, green: 0.19, blue: 0.23, alpha: 1),
            ending: NSColor(srgbRed: 0.18, green: 0.42, blue: 0.42, alpha: 1))?.draw(in: path, angle: 90)
        ctx.interpolationQuality = .high
        ctx.setShadow(offset: CGSize(width: 0, height: -6), blur: 12)
        ctx.draw(sprite, in: CGRect(x: 128, y: 127, width: 768, height: 773))
        NSGraphicsContext.restoreGraphicsState()
        try rep.representation(using: .png, properties: [:])!.write(to: destination.appendingPathComponent(name))
    }
}
