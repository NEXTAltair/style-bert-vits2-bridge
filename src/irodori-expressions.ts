/** Irodori v4/v4.1 annotations; not a generic emoji-to-emotion vocabulary. */
export const IRODORI_EXPRESSIONS = [
  ["👂", "囁き、耳元の音"],
  ["😮‍💨", "吐息、溜息、寝息"],
  ["⏸️", "間、沈黙"],
  ["🤭", "くすくす笑い、含み笑い"],
  ["🥵", "喘ぎ、うめき声、唸り声"],
  ["📢", "エコー、リバーブ"],
  ["😏", "からかうように、甘えるように"],
  ["🥺", "声を震わせながら、自信のなさげに"],
  ["🌬️", "息切れ、荒い息遣い、呼吸音"],
  ["😮", "息をのむ"],
  ["👅", "舐める音、咀嚼音、水音"],
  ["💋", "リップノイズ"],
  ["🫶", "優しく"],
  ["😭", "嗚咽、泣き声、悲しみ"],
  ["😱", "悲鳴、叫び、絶叫"],
  ["😪", "眠そうに、気だるげに"],
  ["😴", "寝言、いびき"],
  ["⏩", "早口、一気にまくしたてる、急いで"],
  ["📞", "電話越し、スピーカー越しのような音"],
  ["🐢", "ゆっくりと"],
  ["🥤", "唾を飲み込む音"],
  ["🤧", "咳き込み、鼻をすする、くしゃみ、咳払い"],
  ["😒", "舌打ち"],
  ["😰", "慌てて、動揺、緊張、どもり"],
  ["😆", "喜びながら"],
  ["💥", "勢いよく、勢いに任せて"],
  ["😠", "怒り、不満げに、拗ねながら"],
  ["😲", "驚き、感嘆"],
  ["🥱", "あくび"],
  ["😖", "苦しげに"],
  ["😟", "心配そうに"],
  ["🫣", "恥ずかしそうに、照れながら"],
  ["🙄", "呆れたように"],
  ["😊", "楽しげに、嬉しそうに"],
  ["😎", "得意げに、自信ありげに"],
  ["👌", "相槌、頷く音"],
  ["🙏", "懇願するように"],
  ["🥴", "酔っ払って"],
  ["🎵", "鼻歌"],
  ["🤐", "口を塞がれて"],
  ["😌", "安堵、満足げに"],
  ["🤔", "疑問の声"],
  ["💪", "力を込めて、力強く"],
  ["👃", "匂いを嗅ぐ音"],
  ["📖", "ナレーション、独白、モノローグ"],
] as const;

/** Accepted by upstream, but no documented meanings: preserve, never invent meanings. */
export const IRODORI_UNDOCUMENTED_ANNOTATIONS = [
  "⏱️", "🍭", "🎛️", "🎭", "🐱", "👏", "💦", "📄", "📣", "🤢", "🥹",
] as const;

export const IRODORI_ANNOTATIONS: readonly string[] = [
  ...IRODORI_EXPRESSIONS.map(([emoji]) => emoji),
  ...IRODORI_UNDOCUMENTED_ANNOTATIONS,
];

/** Frequent English descriptions (tiers 1–2), selected from Aratako/Irodori-TTS@2cb61fb docs/tags.csv. */
export const IRODORI_V5_TAGS = {
  "Delivery and voice quality": ["matter-of-fact", "conversational", "breathy", "breathless", "hesitant", "hushed", "strained", "trembling", "firm", "clear", "quiet"],
  "Emotion and attitude": ["calm", "warm", "reassuring", "cheerful", "upbeat", "playful", "teasing", "amused", "shy", "flustered", "alarmed", "tense", "angry", "annoyed", "sad", "weary", "serious", "solemn", "sarcastic", "gentle", "reflective"],
  "Narration": ["calm narrative tone", "measured narration", "reflective narration"],
  "Pace": ["deliberate", "measured", "drawn-out", "slow", "fast", "rapid", "rushed", "urgent"],
  "Breaths, gasps and sighs": ["audible breath", "sharp inhale", "soft breath", "soft exhale", "soft inhalation", "gasp", "sharp gasp", "breathy sigh", "soft breathy sigh", "soft sigh"],
  "Laughter and crying": ["breathy chuckle", "laughing", "soft breathy chuckle", "soft breathy giggle", "sobbing"],
  "Pauses": ["brief pause", "short pause", "pause", "long pause"],
} as const;

export const IRODORI_V5_SCOPES = {
  whisper: "whisper an utterance or a phrase",
  emphasis: "meant to highlight a word or short phrase, but often has no audible effect; do not rely on it",
  soft: "speak softly and gently, usually a sentence or utterance",
  fast: "speed up a clause or sentence",
  slow: "slow down an utterance or stretch a short span",
  stress: "give one word strong stress (unreliable)",
  forceful: "raise the volume of a clause or sentence (sounds louder, not more intense); use only for shouting or calling out",
} as const;

const IRODORI_ALIAS = /^irodori-tts(?:-mf|-large)?(?::(?:f16|q8_0|q6_k|q5_k|q4_k))?$/;
const IRODORI_V4_ID = /^(?:aratako\/)?irodori-tts-v(?:4\.1-small(?:-mf)?|4-small|4-large)(?:-quantized)?$/;
const IRODORI_V4_GGUF = /^irodori-tts-(?:859m-v4\.1|866m-mf-v4\.1|3\.4b-v4)-(?:f16|q8_0|q6_k|q5_k|q4_k)\.gguf$/;

export function isIrodoriV5Id(id: string): boolean {
  return /^(?:aratako\/)?irodori-tts-v5-small(?:-mf)?$/.test(id)
    || /^(?:aratako\/)?irodori-tts-v5-small(?:-mf)?-quantized(?:\/(?:int8-weight-only|int8-dynamic|int4-weight-only|float8-weight-only|float8-dynamic))?$/.test(id)
    || /^(?:[a-z0-9_-]+\/)?irodori-tts-v5-small(?:-mf|-sref)?-gguf$/.test(id)
    || /^irodori-tts-(?:1\.3b(?:-mf)?-v5|v5-small(?:-mf)?)-(?:f16|f32|bf16|q8_0|q6_k|q5_k|q4_k)\.gguf$/.test(id)
    // irodori-cpu's catalog names, and DeNA's PDD distillations of v5-Small
    || /^irodori-tts-v5(?:-mf|-pdd[24])?(?::(?:q8_0|f16))?$/.test(id)
    || /^(?:[a-z0-9_-]+\/)?irodori-tts-v5-small-pdd-[24]step(?:-gguf)?$/.test(id)
    || /^irodori-tts-1\.3b-pdd-[24]step-v5-(?:f16|f32|bf16|q8_0|q6_k|q5_k|q4_k)\.gguf$/.test(id);
}

/** Match model identifiers, not arbitrary names containing "irodori". */
export function isIrodoriModel(model: unknown): boolean {
  if (typeof model !== "string") return false;
  const id = model.trim().toLowerCase();
  return IRODORI_ALIAS.test(id) || IRODORI_V4_ID.test(id) || IRODORI_V4_GGUF.test(id) || isIrodoriV5Id(id);
}

/** How the v5 guide asks for emotion: a bare tone tag, tone + acting, or tone + acting in a scope. */
export const IRODORI_V5_TAG_STYLES = ["basic", "acting", "scoped", "wrapped"] as const;
export type IrodoriV5TagStyle = (typeof IRODORI_V5_TAG_STYLES)[number];

export function readIrodoriV5TagStyle(value: unknown): IrodoriV5TagStyle {
  return IRODORI_V5_TAG_STYLES.includes(value as IrodoriV5TagStyle) ? value as IrodoriV5TagStyle : "basic";
}

const V5_ACTING_GUIDE = [
  "For an emotional line, do not use a bare emotion tag such as [sad]: it tends to sound flat and robotic. Put the emotion together with the acting it implies in one bracket, e.g. [sad, trembling, hesitant], [cheerful, upbeat, breathless], [angry, firm, strained], [shy, flustered, hesitant], [weary, breathy, drawn-out], and add the sound that goes with it where it happens, e.g. [soft breathy sigh], [soft breathy giggle], [sharp inhale], [sobbing].",
];

const V5_SCOPE_GUIDE: Record<"scoped" | "wrapped", string> = {
  scoped: "Then wrap the emotional words in the scope tag that fits the acting: <soft> for gentle or sad, <whisper> for secrets, <slow> for weary or solemn, <fast> for excited or flustered, <forceful> only for shouting. Keep the bracket tags before the scope, e.g. [sad, trembling, hesitant][soft breathy sigh]<soft>ごめんね。もう、会えないんだ。</soft>",
  wrapped: "Then wrap the emotional span, bracket tags included, in the scope tag that fits the acting: <soft> for gentle or sad, <whisper> for secrets, <slow> for weary or solemn, <fast> for excited or flustered, <forceful> only for shouting, e.g. <soft>[sad, trembling, hesitant][soft breathy sigh]ごめんね。もう、会えないんだ。</soft>",
};

export type IrodoriExpressionContext = {
  provider: string;
  model?: string;
  auto: "off" | "always" | "inbound" | "tagged";
  allowText: boolean;
  maxLength: number;
  /** Guidance is applicable; actual speech authorization still belongs to delivery. */
  speechEligible: boolean;
  structuredDelivery?: boolean;
  expressionVersion?: 4 | 5;
  /** v5 only; "basic" keeps the single-tone-tag guidance. */
  v5TagStyle?: IrodoriV5TagStyle;
};

/** Pure prompt builder: host owns routing, preferences and delivery eligibility. */
export function buildIrodoriExpressionPrompt(context: IrodoriExpressionContext): string | undefined {
  if (!context.allowText || !context.speechEligible || context.auto === "off") return undefined;
  if (context.provider !== "irodori"
      && !(context.provider === "speech-cpp" && isIrodoriModel(context.model))) return undefined;
  if (context.provider === "irodori" && context.model && !isIrodoriModel(context.model)) return undefined;
  const id = context.model?.trim().toLowerCase() ?? "";
  // speech-cpp takes v5 tags only for an explicit v5 ID: an alias does not say which
  // model is served. A v5 name alone does not prove the server implements tags, so
  // the operator opts in, and the v4 emoji catalog never applies to a v5 ID.
  if (context.expressionVersion === 5 && context.provider === "speech-cpp" && !isIrodoriV5Id(id)) return undefined;
  if (isIrodoriV5Id(id) && context.expressionVersion !== 5) return undefined;
  if (context.expressionVersion === 5 && (IRODORI_V4_ID.test(id) || IRODORI_V4_GGUF.test(id))) return undefined;
  const limit = Math.max(1, Math.floor(context.maxLength));
  if (!Number.isFinite(limit)) return undefined;
  return [
    "Irodori expressive speech (audio only):",
    context.structuredDelivery
      ? "When sending an authorized voice reply, put its spoken version in the existing voiceText field; never put TTS tags into visible message text."
      : "Follow the host delivery route, never select or change it. If the host requires structured/message-tool delivery, put the spoken version in its existing voiceText field and never put TTS tags in message text. Only on an inline-reply route that supports TTS directives, generate one [[tts:text]]...[[/tts:text]] block alongside the visible reply. Never use both forms. If the route is unclear, omit audio-only text.",
    "Keep the displayed reply unchanged. Preserve the spoken wording, facts, numbers, names, negation and conditions; add expression annotations, not new claims or a different answer.",
    `Keep the complete spoken version, including annotations, within ${limit} characters. Do not silently drop important content to fit.`,
    ...(context.expressionVersion === 5 ? [
      "Use Irodori v5 tags, not emoji: emoji are not control tokens in v5. Untagged text tends to sound flat even with a Style caption; when expression is wanted, start with one suitable delivery tag such as [calm, matter-of-fact]. Plain text is fine for neutral reading.",
      "Use short lowercase English descriptions. A delivery tag colors the following words; put an event such as [soft breathy giggle] or [pause] exactly where it should occur. Use tags sparingly, never stuff them in or duplicate user-supplied tags.",
      ...(context.v5TagStyle && context.v5TagStyle !== "basic" ? [
        ...V5_ACTING_GUIDE,
        ...(context.v5TagStyle === "acting" ? [] : [V5_SCOPE_GUIDE[context.v5TagStyle]]),
        "Neutral, informational sentences stay untagged or take one calm delivery tag; save the layered acting for lines that carry feeling.",
      ] : []),
      "Frequent free-form tag examples (not a closed vocabulary):",
      ...Object.entries(IRODORI_V5_TAGS).map(([group, tags]) => `${group}: ${tags.map((tag) => `[${tag}]`).join(", ")}`),
      "Use scoped tags for exact spans; always close every tag and keep nesting balanced:",
      ...Object.entries(IRODORI_V5_SCOPES).map(([tag, use]) => `<${tag}>...</${tag}>: ${use}`),
    ] : [
    "Choose context-appropriate annotations from ALL 45 entries below, not a fixed handful. Include emotion, delivery, tempo, nonverbal sounds or effects when appropriate; do not force a cheerful tone. Plain passages may remain unannotated. No random selection, quotas or effect stuffing.",
    "Use single annotations on the same line as the spoken words. Keep emoji Unicode sequences intact. Avoid adjacent repeated emoji and emoji-only lines: host speech normalization may remove them.",
    "Honor an explicitly supplied spoken script and annotations without reinterpreting them or adding duplicates. The additional upstream annotations with undocumented meanings must be preserved if supplied, but not selected by guessing their meanings.",
    "Irodori annotation meanings:",
    ...IRODORI_EXPRESSIONS.map(([emoji, meaning]) => `${emoji}: ${meaning}`),
    ]),
    "Do not enable TTS, change its provider/model/voice, emit Qwen instructions, or apply these controls to non-Irodori models. If speech is not authorized, omit the audio-only text; these instructions do not grant speech permission.",
    context.auto === "tagged"
      ? "Tagged mode: adding the block itself triggers speech. Add it only when the conversation actually calls for a spoken reply, never merely because this guide is present."
      : "Follow the host voice-delivery conditions for this turn, including inbound-only mode.",
  ].join("\n");
}
