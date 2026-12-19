// Prints where the eyes are in one photo, as fractions of its width and height (macOS Vision, all on this Mac).
// Build: swiftc -O -o find-eyes find-eyes.swift      Use: ./find-eyes photo.jpg
import Foundation
import Vision

let url = URL(fileURLWithPath: CommandLine.arguments[1])
let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                kCGImageSourceCreateThumbnailWithTransform: true,
                                kCGImageSourceThumbnailMaxPixelSize: 4000]
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { exit(1) }
let request = VNDetectFaceLandmarksRequest()
try VNImageRequestHandler(cgImage: image).perform([request])
var eyes: [[String: Double]] = []
for face in request.results ?? [] {
    guard let marks = face.landmarks else { continue }
    for (eye, pupil) in [(marks.leftEye, marks.leftPupil), (marks.rightEye, marks.rightPupil)] {
        guard let points = eye?.pointsInImage(imageSize: CGSize(width: 1, height: 1)), points.count > 3 else { continue }
        let xs = points.map { Double($0.x) }, ys = points.map { 1 - Double($0.y) }
        let dot = pupil?.pointsInImage(imageSize: CGSize(width: 1, height: 1)).first
        eyes.append(["x": dot.map { Double($0.x) } ?? (xs.min()! + xs.max()!) / 2,
                     "y": dot.map { 1 - Double($0.y) } ?? (ys.min()! + ys.max()!) / 2,
                     "w": xs.max()! - xs.min()!])
    }
}
print(String(data: try JSONSerialization.data(withJSONObject: eyes), encoding: .utf8)!)
