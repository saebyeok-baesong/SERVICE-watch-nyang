import Foundation
import FoundationModels

struct Input: Decodable {
    let instructions: String
    let sample: String
}

func draftSchema() throws -> GenerationSchema {
    let paragraph = DynamicGenerationSchema(name: "Paragraph", properties: [
        .init(name: "text", description: "로그에서 관측된 사실을 정리한 한국어 문단.", schema: .init(type: String.self)),
        .init(
            name: "ref_ids",
            description: "입력에 있는 이 문단의 근거 로그 코드. 예시 L01.",
            schema: .init(arrayOf: .init(type: String.self), minimumElements: 1, maximumElements: 3)
        ),
    ])
    let paragraphs = DynamicGenerationSchema(arrayOf: .init(referenceTo: "Paragraph"), maximumElements: 2)
    let draft = DynamicGenerationSchema(name: "Draft", properties: [
        .init(name: "summary", description: "하루 또는 사건의 요약.", schema: paragraphs),
        .init(name: "findings", description: "주요 이슈와 관측된 영향.", schema: paragraphs),
        .init(name: "actions", description: "로그에 기록된 조치와 복구 결과.", schema: paragraphs),
        .init(name: "review", description: "담당자가 확인할 사항.", schema: paragraphs),
    ])
    return try GenerationSchema(root: draft, dependencies: [paragraph])
}

let model = SystemLanguageModel.default
guard model.isAvailable else {
    print("APPLE_MODEL_UNAVAILABLE")
    exit(1)
}

do {
    let input = try JSONDecoder().decode(Input.self, from: FileHandle.standardInput.readDataToEndOfFile())
    let session = LanguageModelSession(model: model, instructions: input.instructions)
    let response = try await session.respond(
        to: input.sample, schema: draftSchema(), options: GenerationOptions(temperature: 0)
    )
    FileHandle.standardOutput.write(Data(response.content.jsonString.utf8))
} catch {
    print("APPLE_MODEL_ERROR")
    exit(1)
}
