// 第十课：通过标准输入接收一批中文文本，使用本机句向量模型一次完成编码。
import Foundation
import NaturalLanguage

struct Batch: Encodable {
    let revision: Int
    let dimension: Int
    let vectors: [[Double]]
}

let input = FileHandle.standardInput.readDataToEndOfFile()
guard let texts = try? JSONDecoder().decode([String].self, from: input),
      let model = NLEmbedding.sentenceEmbedding(for: .simplifiedChinese) else {
    exit(1)
}
var vectors: [[Double]] = []
for text in texts {
    guard let vector = model.vector(for: text) else { exit(2) }
    vectors.append(vector)
}
let batch = Batch(revision: model.revision, dimension: model.dimension, vectors: vectors)
FileHandle.standardOutput.write(try JSONEncoder().encode(batch))
