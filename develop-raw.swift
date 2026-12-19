// Develops a camera RAW file without any of the usual contrast or brightening, so dark parts keep all their detail.
// Build: swiftc -O -o develop-raw develop-raw.swift      Use: ./develop-raw photo.CR2 out.f16
// Writes linear light as 16-bit floats (red, green, blue, unused) and prints the size as JSON.
import CoreImage
import Foundation

guard CommandLine.arguments.count == 3, let raw = CIRAWFilter(imageURL: URL(fileURLWithPath: CommandLine.arguments[1])) else { exit(1) }
raw.boostAmount = 0
raw.boostShadowAmount = 0
raw.isGamutMappingEnabled = false
raw.baselineExposure = 0
raw.luminanceNoiseReductionAmount = 0.55
raw.colorNoiseReductionAmount = 1
raw.sharpnessAmount = 0
raw.contrastAmount = 0
raw.localToneMapAmount = 0
guard let image = raw.outputImage else { exit(1) }
let w = Int(image.extent.width), h = Int(image.extent.height), space = CGColorSpace(name: CGColorSpace.extendedLinearSRGB)!
let context = CIContext(options: [.workingFormat: CIFormat.RGBAh, .workingColorSpace: space])
var data = Data(count: w * h * 8)
data.withUnsafeMutableBytes { context.render(image, toBitmap: $0.baseAddress!, rowBytes: w * 8, bounds: image.extent, format: .RGBAh, colorSpace: space) }
try data.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
print("{\"w\": \(w), \"h\": \(h)}")
