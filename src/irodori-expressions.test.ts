import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  buildIrodoriExpressionPrompt, isIrodoriModel, IRODORI_ANNOTATIONS,
  IRODORI_EXPRESSIONS, IRODORI_UNDOCUMENTED_ANNOTATIONS, IRODORI_V5_TAGS, IRODORI_V5_SCOPES,
  readIrodoriV5TagStyle,
  type IrodoriExpressionContext,
} from "./irodori-expressions.js";

const context: IrodoriExpressionContext = {
  provider: "irodori", auto: "always", allowText: true, maxLength: 400, speechEligible: true,
};

describe("Irodori expression catalog", () => {
  it("keeps all 45 documented and 11 undocumented Unicode annotations distinct", () => {
    expect(IRODORI_EXPRESSIONS).toHaveLength(45);
    expect(IRODORI_UNDOCUMENTED_ANNOTATIONS).toHaveLength(11);
    expect(new Set(IRODORI_ANNOTATIONS).size).toBe(56);
    expect(IRODORI_ANNOTATIONS).toContain("😮\u200d💨");
    expect(IRODORI_ANNOTATIONS).toContain("⏸\ufe0f");
    const reference = readFileSync(new URL("../skills/irodori-production/references/emoji-controls.md", import.meta.url), "utf8");
    const rows = [...reference.matchAll(/^\| ([^|]+) \| ([^|]+) \|$/gm)]
      .filter((m) => /\p{Extended_Pictographic}/u.test(m[1]) && !m[1].includes("`")).map((m) => m[1].trim());
    expect(new Set(rows)).toEqual(new Set(IRODORI_ANNOTATIONS));
  });

  it("gives the model every documented choice without inventing the other meanings", () => {
    const prompt = buildIrodoriExpressionPrompt(context)!;
    for (const [emoji, meaning] of IRODORI_EXPRESSIONS) expect(prompt).toContain(`${emoji}: ${meaning}`);
    for (const emoji of IRODORI_UNDOCUMENTED_ANNOTATIONS) expect(prompt).not.toContain(`${emoji}:`);
    expect(prompt).toContain("within 400 characters");
    expect(prompt).toContain("[[tts:text]]");
    expect(prompt).toContain("Preserve the spoken wording");
  });

  it.each(["irodori-tts", "irodori-tts-mf", "irodori-tts-large", "irodori-tts:q8_0",
    "Aratako/Irodori-TTS-v4.1-Small", "Irodori-TTS-v4.1-Small-MF", "Irodori-TTS-v4-Large",
    "Irodori-TTS-859M-v4.1-F16.gguf", "Irodori-TTS-866M-MF-v4.1-Q8_0.gguf"])("recognizes %s", (model) => {
    expect(isIrodoriModel(model)).toBe(true);
    expect(buildIrodoriExpressionPrompt({ ...context, provider: "speech-cpp", model })).toBeDefined();
  });

  it.each([
    "Aratako/Irodori-TTS-v5-Small", "Aratako/Irodori-TTS-v5-Small-MF",
    "Aratako/Irodori-TTS-v5-Small-Quantized",
    ...["int8-weight-only", "int8-dynamic", "int4-weight-only", "float8-weight-only", "float8-dynamic"]
      .map((subdir) => `Aratako/Irodori-TTS-v5-Small-Quantized/${subdir}`),
    "irodori-tts-v5-small", " irodori-tts-v5-small-mf ",
    "sakasegawa/Irodori-TTS-v5-Small-GGUF", "p1atdev/Irodori-TTS-v5-Small-Sref-GGUF",
    "Irodori-TTS-1.3B-v5-F16.gguf", "Irodori-TTS-1.3B-v5-F32.gguf",
    "Irodori-TTS-1.3B-v5-Q8_0.gguf", "Irodori-TTS-1.3B-v5-Q6_K.gguf",
    "Irodori-TTS-1.3B-v5-Q5_K.gguf", "Irodori-TTS-1.3B-v5-Q4_K.gguf",
    "irodori-tts-v5-small-q8_0.gguf", "Irodori-TTS-v5-Small-MF-BF16.gguf",
    "irodori-tts-v5", "irodori-tts-v5-mf", "irodori-tts-v5-pdd4", "irodori-tts-v5-pdd2", "irodori-tts-v5-pdd4:f16",
    "dena-ai/Irodori-TTS-v5-Small-PDD-4step", "dena-ai/Irodori-TTS-v5-Small-PDD-2step",
    "sakasegawa/Irodori-TTS-v5-Small-PDD-4step-GGUF", "Irodori-TTS-1.3B-PDD-4step-v5-Q8_0.gguf",
  ])("recognizes v5 model %s without enabling v4 emoji on it", (model) => {
    expect(isIrodoriModel(model)).toBe(true);
    expect(buildIrodoriExpressionPrompt({ ...context, model, expressionVersion: 5 })).toContain("[calm, matter-of-fact]");
    expect(buildIrodoriExpressionPrompt({ ...context, model })).toBeUndefined();
    expect(buildIrodoriExpressionPrompt({ ...context, model, provider: "speech-cpp" })).toBeUndefined();
    expect(buildIrodoriExpressionPrompt({ ...context, model, provider: "speech-cpp", expressionVersion: 5 })).toContain("<whisper>");
  });

  it.each([undefined, "", "qwen3-tts-1.7b", "qwen-irodori-tts", "other", "irodori-tts-unknown", "Irodori-TTS-v99-Small", "Aratako/Irodori-TTS-v5-Small-Quantized/garbage",
    "bad/irodori-tts-v5-small", "Irodori-TTS-1.3B-v5-F16.gguf.json", "Irodori-TTS-v5-Smallish",
    "irodori-tts-v5-pdd3", "dena-ai/Irodori-TTS-v4.1-Small-PDD-4step"])("fails closed for unknown speech.cpp model %s", (model) => {
    expect(isIrodoriModel(model)).toBe(false);
    expect(buildIrodoriExpressionPrompt({ ...context, provider: "speech-cpp", model })).toBeUndefined();
  });

  it.each([
    { provider: "style-bert-vits2" }, { provider: "qwen" }, { model: "qwen3-tts-1.7b" },
    { auto: "off" as const }, { speechEligible: false }, { allowText: false }, { maxLength: NaN },
  ])("does not grant speech authorization or cross model boundaries: %j", (patch) => {
    expect(buildIrodoriExpressionPrompt({ ...context, ...patch })).toBeUndefined();
  });

  it("uses v5 tags only when explicitly selected for the official server", () => {
    const prompt = buildIrodoriExpressionPrompt({ ...context, expressionVersion: 5 })!;
    expect(prompt).toContain("[calm, matter-of-fact]");
    const tags = Object.values(IRODORI_V5_TAGS).flat();
    expect(new Set(tags).size).toBeGreaterThanOrEqual(45);
    for (const tag of tags) expect(prompt).toContain(`[${tag}]`);
    expect(Object.keys(IRODORI_V5_SCOPES)).toHaveLength(7);
    for (const tag of Object.keys(IRODORI_V5_SCOPES)) expect(prompt).toContain(`<${tag}>...</${tag}>`);
    expect(prompt).toContain("always close every tag");
    expect(prompt).toContain("Untagged text tends to sound flat");
    expect(prompt).toContain("emoji are not control tokens");
    expect(buildIrodoriExpressionPrompt({ ...context, model: "Aratako/Irodori-TTS-v4.1-Small", expressionVersion: 5 })).toBeUndefined();
    expect(prompt).not.toContain("👂:");
    expect(buildIrodoriExpressionPrompt({ ...context, provider: "speech-cpp", model: "irodori-tts", expressionVersion: 5 })).toBeUndefined();
  });

  it("layers acting and scope guidance only when a v5 tag style is chosen", () => {
    const v5 = { ...context, expressionVersion: 5 as const };
    const basic = buildIrodoriExpressionPrompt(v5)!;
    expect(buildIrodoriExpressionPrompt({ ...v5, v5TagStyle: "basic" })).toBe(basic);
    expect(basic).not.toContain("bare emotion tag");
    const acting = buildIrodoriExpressionPrompt({ ...v5, v5TagStyle: "acting" })!;
    expect(acting).toContain("[sad, trembling, hesitant]");
    expect(acting).not.toContain("Then wrap");
    expect(buildIrodoriExpressionPrompt({ ...v5, v5TagStyle: "scoped" })).toContain("[soft breathy sigh]<soft>");
    expect(buildIrodoriExpressionPrompt({ ...v5, v5TagStyle: "wrapped" })).toContain("<soft>[sad, trembling, hesitant]");
    // v4 keeps the emoji guide whatever the v5 style says.
    expect(buildIrodoriExpressionPrompt({ ...context, v5TagStyle: "scoped" })).not.toContain("bare emotion tag");
    expect(readIrodoriV5TagStyle("wrapped")).toBe("wrapped");
    expect(readIrodoriV5TagStyle("loud")).toBe("basic");
    expect(readIrodoriV5TagStyle(undefined)).toBe("basic");
  });

  it("keeps tagged-mode selection explicit rather than triggering every reply", () => {
    expect(buildIrodoriExpressionPrompt({ ...context, auto: "tagged" })).toContain("never merely because this guide is present");
  });

  it("uses structured voiceText where the host requires it", () => {
    const prompt = buildIrodoriExpressionPrompt({ ...context, structuredDelivery: true })!;
    expect(prompt).toContain("voiceText");
    expect(prompt).not.toContain("[[tts:text]]");
  });
});
