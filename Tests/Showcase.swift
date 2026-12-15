import AppKit
import SwiftUI

/// A small offscreen desktop for the gallery. Both controls are the production views.
struct Showcase: View {
    @ObservedObject var watch: Watch
    var body: some View {
        ZStack {
            LakeBackdrop()
            HStack(spacing: 5) {
                WidgetView(watch: watch)
                QuestionBanner(watch: watch)
                    .shadow(color: Color(0x07243C, opacity: 0.24), radius: 16, y: 8)
                    .shadow(color: Color(0x082634, opacity: 0.15), radius: 3, y: 1)
            }
        }.frame(width: 840, height: 388)
    }
}

/// Original alpine wallpaper. Drawing this in the QA window keeps personal desktops out of captures.
private struct LakeBackdrop: View {
    var body: some View {
        Canvas { context, size in
            let rect = CGRect(origin: .zero, size: size)
            func gradient(_ colors: [UInt32], _ start: CGPoint, _ end: CGPoint) -> GraphicsContext.Shading {
                .linearGradient(Gradient(colors: colors.map { Color($0) }), startPoint: start, endPoint: end)
            }
            func field(_ stops: [UInt32], _ y: CGFloat, _ end: CGFloat) {
                context.fill(
                    Path(CGRect(x: 0, y: y, width: rect.width, height: end - y)),
                    with: gradient(stops, CGPoint(x: 0, y: y), CGPoint(x: 0, y: end)))
            }
            field([0x6D9AB6, 0xAECACE, 0xFEE6BD, 0xF4B485], 0, 252)
            let sun = CGPoint(x: 618, y: 56)
            context.fill(
                Path(rect),
                with: .radialGradient(
                    Gradient(colors: [Color(0xFFEDBA), Color(0xFEE2BC, opacity: 0.46), Color(0xFFD7AF, opacity: 0)]),
                    center: sun, startRadius: 18, endRadius: 328))
            context.fill(
                Path(ellipseIn: CGRect(x: sun.x - 24, y: sun.y - 24, width: 48, height: 48)),
                with: .color(Color(0xFFF3C7)))
            var seed = UInt64(8572)
            func unit() -> CGFloat {
                seed = seed &* 6_364_136_223_846_793_005 &+ 1
                return CGFloat(seed >> 32) / CGFloat(UInt32.max)
            }
            func silhouette(
                _ points: [(CGFloat, CGFloat)], _ high: UInt32, _ low: UInt32,
                end: CGFloat, trees: CGFloat = 0, roughness: CGFloat = 1
            ) {
                var shape = Path()
                shape.move(to: CGPoint(x: points[0].0, y: end))
                var forest = Path()
                var spacing: CGFloat = 0
                func pine(_ x: CGFloat, _ y: CGFloat, _ height: CGFloat) {
                    let w = height * (0.10 + 0.13 * unit())
                    let top = y - height
                    forest.move(to: CGPoint(x: x, y: top))
                    func point(_ dx: CGFloat, _ level: CGFloat) {
                        forest.addLine(to: CGPoint(x: x + dx * w, y: top + level * height))
                    }
                    for i in 1...8 {
                        let t = CGFloat(i) / 8.0
                        let b = t * (0.7 + 0.36 * unit())
                        point(-0.3 * b, t - 0.07)
                        point(-b, t + 0.07 * unit())
                        point(-0.57 * b, t - 0.018)
                        point(-0.7 * b, t + 0.025)
                    }
                    point(0, 1.08)
                    for i in (1...8).reversed() {
                        let t = CGFloat(i) / 8.0
                        let b = t * (0.68 + 0.38 * unit())
                        point(0.6 * b, t + 0.02)
                        point(b, t + 0.065 * unit())
                        point(0.32 * b, t - 0.06)
                    }
                    forest.closeSubpath()
                }
                for (start, finish) in zip(points, points.dropFirst()) {
                    let steps = Int((finish.0 - start.0) / 1.5) + 1
                    for i in 0..<steps {
                        let amount = CGFloat(i) / CGFloat(steps)
                        let x = start.0 + amount * (finish.0 - start.0)
                        let y = start.1 + amount * (finish.1 - start.1) + roughness * (unit() - 0.5)
                        shape.addLine(to: CGPoint(x: x, y: y))
                        if trees > 0, x >= spacing {
                            let height = trees * (0.3 + 0.8 * pow(unit(), 2))
                            pine(x, y + 1, height)
                            spacing = x + max(1.4, height * (0.09 + 0.08 * unit()))
                        }
                    }
                }
                shape.addLine(to: CGPoint(x: points.last!.0, y: end))
                shape.closeSubpath()
                let fill = gradient([high, low], CGPoint(x: 0, y: points.map(\.1).min()! - 14), CGPoint(x: 0, y: end))
                context.fill(shape, with: fill)
                context.fill(forest, with: fill)
            }
            silhouette(
                [
                    (0, 128), (58, 126), (98, 101), (123, 119), (151, 109), (255, 151), (377, 173),
                    (462, 161), (541, 122), (575, 131), (603, 112), (666, 145), (731, 106), (747, 110),
                    (791, 74), (815, 90), (842, 69),
                ], 0xAC95A6, 0xF7BE95, end: 251, roughness: 2.4)
            silhouette(
                [
                    (0, 61), (32, 81), (49, 101), (74, 107), (93, 129), (130, 137), (186, 168),
                    (319, 209), (467, 209), (542, 186), (638, 173), (690, 142), (734, 137),
                    (765, 148), (810, 105), (843, 114),
                ], 0x566E8C, 0xD9ACA3, end: 252, roughness: 2)
            silhouette(
                [
                    (0, 127), (64, 163), (104, 175), (161, 202), (230, 210), (344, 236),
                    (477, 242), (583, 214), (643, 214), (761, 156), (800, 153), (842, 123),
                ],
                0x395974, 0x91A1AD, end: 253, trees: 4)
            field([0xF8D096, 0xE8BD9D, 0x8CABB1, 0x467E91], 252, 388)
            for _ in 0..<290 {
                let x = unit() * rect.width
                let y = unit() * 136
                let length = (unit() * 0.09 + 0.06) * y + 1
                context.fill(
                    Path(
                        roundedRect: CGRect(x: x, y: y + 252, width: length, height: 0.7 + 0.7 * unit()),
                        cornerRadius: 0.5),
                    with: .color(Color(0xFFF0CC, opacity: 0.13 + unit() * 0.33)))
            }
            silhouette(
                [(0, 176), (41, 190), (92, 217), (153, 226), (224, 255), (284, 262)],
                0x19495C, 0x407485, end: 265, trees: 11)
            silhouette(
                [(534, 263), (615, 254), (677, 238), (702, 228), (779, 209), (843, 171)],
                0x24485B, 0x416D7A, end: 265, trees: 13)
            silhouette(
                [(0, 209), (82, 251), (122, 269), (171, 284), (302, 315)],
                0x123F50, 0x175668, end: 317, trees: 23)
            silhouette(
                [(543, 304), (605, 294), (687, 273), (732, 270), (793, 241), (842, 235)],
                0x103749, 0x255D67, end: 306, trees: 21)
            silhouette(
                [(-5, 291), (82, 329), (156, 347), (269, 375), (374, 406), (434, 413)],
                0x102E3F, 0x113D4D, end: 418, trees: 47)
            silhouette(
                [(344, 407), (495, 387), (575, 363), (649, 359), (766, 318), (843, 265)],
                0x123246, 0x0F3847, end: 415, trees: 50)
            for (x, y, w) in [(110.0, 60.0, 8.0), (141, 48, 5), (151, 72, 4), (182, 63, 3)] {
                var bird = Path()
                bird.move(to: CGPoint(x: x - w, y: y - 1))
                bird.addQuadCurve(to: CGPoint(x: x, y: y + 2), control: CGPoint(x: x - 2, y: y - 2))
                bird.addQuadCurve(to: CGPoint(x: x + w, y: y - 3), control: CGPoint(x: x + 2, y: y - 2))
                context.stroke(bird, with: .color(Color(0x294658, opacity: 0.8)), lineWidth: 1.2)
            }
        }
    }
}
