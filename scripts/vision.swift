// Apple Vision, all on this Mac. vision scan <list.txt>  ->  path, width, height, score, is_utility, faces, feature print
//                                vision matte <in dir> <out dir>  ->  one silhouette PNG per frame
import CoreImage
import Foundation
import ImageIO
import Vision

let args = CommandLine.arguments
let lock = NSLock()

func scan(_ list: [String]) {
    let workers = 6
    DispatchQueue.concurrentPerform(iterations: workers) { w in
        var i = w
        while i < list.count {
            autoreleasepool {
                let opts = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 1280, kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary
                guard let s = CGImageSourceCreateWithURL(URL(fileURLWithPath: list[i]) as CFURL, nil), let c = CGImageSourceCreateThumbnailAtIndex(s, 0, opts) else { return }
                let faces = VNDetectFaceRectanglesRequest(), print_ = VNGenerateImageFeaturePrintRequest()
                print_.imageCropAndScaleOption = .scaleFit
                var score: Float = 0, utility = false
                try? VNImageRequestHandler(cgImage: c, options: [:]).perform([faces, print_])
                if #available(macOS 15.0, *) {
                    let a = VNCalculateImageAestheticsScoresRequest()
                    try? VNImageRequestHandler(cgImage: c, options: [:]).perform([a])
                    if let r = a.results?.first { score = r.overallScore; utility = r.isUtility }
                }
                let f = (faces.results ?? []).map { o -> String in
                    let b = o.boundingBox
                    return String(format: "%.4f %.4f %.4f %.4f", b.minX, 1 - b.maxY, b.maxX, 1 - b.minY)
                }.joined(separator: ";")
                var v = ""
                if let o = print_.results?.first as? VNFeaturePrintObservation {
                    v = o.data.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }.map { String(format: "%.4f", $0) }.joined(separator: ",")
                }
                lock.lock()
                print("\(list[i])\t\(c.width)\t\(c.height)\t\(score)\t\(utility ? 1 : 0)\t\(f)\t\(v)")
                lock.unlock()
            }
            i += workers
        }
    }
}

func matte(_ input: String, _ output: String) throws {
    let ctx = CIContext(), r = VNGeneratePersonSegmentationRequest()
    r.qualityLevel = .accurate
    r.outputPixelFormat = kCVPixelFormatType_OneComponent8
    for f in try FileManager.default.contentsOfDirectory(atPath: input).filter({ $0.hasSuffix(".png") || $0.hasSuffix(".jpg") }).sorted() {
        try autoreleasepool {
            try VNImageRequestHandler(url: URL(fileURLWithPath: input + "/" + f)).perform([r])
            guard let b = r.results?.first?.pixelBuffer else { return }
            let out = URL(fileURLWithPath: output + "/" + (f as NSString).deletingPathExtension + ".png")
            try ctx.writePNGRepresentation(of: CIImage(cvPixelBuffer: b), to: out, format: .L8, colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)
        }
    }
}

switch args.count > 2 ? args[1] : "" {
case "scan": scan(try String(contentsOfFile: args[2], encoding: .utf8).split(separator: "\n").map(String.init))
case "matte" where args.count > 3: try matte(args[2], args[3])
default: print("usage: vision scan <list.txt> | vision matte <in> <out>"); exit(2)
}
