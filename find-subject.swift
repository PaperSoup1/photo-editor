// Cuts out whoever (or whatever) is at one spot in a photo (macOS Vision, all on this Mac).
// Build: swiftc -O -o find-subject find-subject.swift
// Use:   ./find-subject photo.jpg out.png 0.42 0.55     the subject at that spot, as fractions from the top left
// Writes a grey picture, white where the subject is. Exit code 3 means nothing was found there.
import CoreImage
import Foundation
import ImageIO
import Vision

let args = CommandLine.arguments
let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                kCGImageSourceCreateThumbnailWithTransform: true,
                                kCGImageSourceThumbnailMaxPixelSize: 3000]
guard args.count >= 5, let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: args[1]) as CFURL, nil),
      let photo = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { exit(1) }
let W = photo.width, H = photo.height
let context = CIContext()

func finish(_ mask: CGImage, in area: CGRect) -> Never {
    let canvas = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0,
                           space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)!
    canvas.setFillColor(gray: 0, alpha: 1)
    canvas.fill(CGRect(x: 0, y: 0, width: W, height: H))
    canvas.draw(mask, in: CGRect(x: area.minX, y: CGFloat(H) - area.maxY, width: area.width, height: area.height))
    let out = CGImageDestinationCreateWithURL(URL(fileURLWithPath: args[2]) as CFURL, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(out, canvas.makeImage()!, nil)
    exit(CGImageDestinationFinalize(out) ? 0 : 1)
}
func grey(_ buffer: CVPixelBuffer) -> CGImage? {
    let picture = CIImage(cvPixelBuffer: buffer)
    return context.createCGImage(picture, from: picture.extent, format: .L8, colorSpace: CGColorSpaceCreateDeviceGray())
}
/// Which numbered subject is at (or within a few steps of) a spot, 0 for none.
func number(_ map: CVPixelBuffer, _ x: Double, _ y: Double) -> Int {
    CVPixelBufferLockBaseAddress(map, .readOnly); defer { CVPixelBufferUnlockBaseAddress(map, .readOnly) }
    let w = CVPixelBufferGetWidth(map), h = CVPixelBufferGetHeight(map), row = CVPixelBufferGetBytesPerRow(map)
    let p = CVPixelBufferGetBaseAddress(map)!.assumingMemoryBound(to: UInt8.self)
    for reach in 0...max(2, w / 150) {
        for dy in -reach...reach { for dx in -reach...reach where max(abs(dx), abs(dy)) == reach {
            let u = Int(x * Double(w)) + dx, v = Int(y * Double(h)) + dy
            if u >= 0, v >= 0, u < w, v < h, p[v * row + u] > 0 { return Int(p[v * row + u]) }
        } }
    }
    return 0
}
func cut(_ image: CGImage, _ area: CGRect, _ x: Double, _ y: Double, person: Bool) {
    let handler = VNImageRequestHandler(cgImage: image)
    let request: VNImageBasedRequest = person ? VNGeneratePersonInstanceMaskRequest() : VNGenerateForegroundInstanceMaskRequest()
    try? handler.perform([request])
    guard let found = request.results?.first as? VNInstanceMaskObservation else { return }
    let n = number(found.instanceMask, x, y)
    if n > 0, let mask = try? found.generateScaledMaskForImage(forInstances: IndexSet(integer: n), from: handler), let picture = grey(mask) { finish(picture, in: area) }
}

guard let x = Double(args[3]), let y = Double(args[4]) else { exit(1) }
let whole = CGRect(x: 0, y: 0, width: W, height: H)
// The person cutter tells at most four people apart, so in a bigger group look only at the part around the nearest face.
let faces = VNDetectFaceRectanglesRequest()
try? VNImageRequestHandler(cgImage: photo).perform([faces])
let boxes = (faces.results ?? []).map { CGRect(x: $0.boundingBox.minX * CGFloat(W), y: (1 - $0.boundingBox.maxY) * CGFloat(H), width: $0.boundingBox.width * CGFloat(W), height: $0.boundingBox.height * CGFloat(H)) }
if boxes.count > 4 {
    let px = CGFloat(x) * CGFloat(W), py = CGFloat(y) * CGFloat(H)
    // people hang down from their faces: sideways distance counts more, and a face above the spot is a better guess than one below
    func far(_ b: CGRect) -> CGFloat { let dx = abs(px - b.midX) / b.width, dy = (py - b.midY) / b.height; return dx * 1.6 + (dy < -0.8 ? -dy * 3 : max(0, dy) * 0.45) }
    if let face = boxes.min(by: { far($0) < far($1) }), far(face) < 6 {
        for reach in [1.7, 1.1] as [CGFloat] {
            let area = CGRect(x: face.midX - face.width * reach, y: face.minY - face.height * 0.9, width: face.width * reach * 2, height: face.height * 13).union(CGRect(x: px - 4, y: py - 4, width: 8, height: 8)).intersection(whole).integral
            if let part = photo.cropping(to: area) { cut(part, area, Double((px - area.minX) / area.width), Double((py - area.minY) / area.height), person: true) }
        }
    }
}
cut(photo, whole, x, y, person: true)
cut(photo, whole, x, y, person: false)
exit(3)
