# Changelog

## Unreleased

### Added

- `sbv2-bridge irodori tag-compare` reads the same lines with v5 tags layered step by step (no tags, a bare emotion tag, emotion + acting in one bracket with its sound, then the words in a scope tag, or the scope around everything) through a running speech API such as `scripts/irodori-cpu-server.py`, with the voice and seed fixed, and can join each scene's takes into one WAV. Scenes and hand-tagged lines can be supplied.
- Plugin setting `irodoriV5TagStyle` (`basic` by default, `acting`, `scoped`, `wrapped`) makes the v5 expression guide ask for emotion with its acting and, if chosen, a scope tag, instead of a single tone tag.

## 0.7.0 - 2026-12-17

### Added

- Recognize irodori-cpu's model names (`irodori-tts-v5`, `irodori-tts-v5-mf`, `irodori-tts-v5-pdd4`, `irodori-tts-v5-pdd2`) and DeNA's PDD distillations of v5-Small (`dena-ai/Irodori-TTS-v5-Small-PDD-4step`/`-2step`, their GGUF repositories and files) as Irodori v5, so the v5 expression guidance applies to them (#114).
- `scripts/irodori-cpu-server.py --codec-decoder NAME` sets the codec decoder for requests that do not give one, and requests may pass `codec_decoder` (irodori-cpu 0.2.0, whose PDD files also hold DeNA's distilled `w768-48k` and `w384-48k` decoders) (#114).

### Changed

- Show the plugin as "Local Voice Bridge" and describe it as a bridge for Irodori-TTS and Style-Bert-VITS2. The plugin id, package name, repository and `sbv2-bridge` CLI keep their names, so existing configuration is unchanged (#112).
- Rename the bundled `voice` skill to `sbv2-voice` (the `name` in its SKILL.md). Its folder stays `skills/voice`, so the manifest's skill paths and the accepted plugin capabilities do not change. Plugin skills have the lowest precedence, so any same-named skill in a workspace, `~/.agents/skills` or the managed skills folder (for example an unrelated `voice` skill installed from ClawHub) silently replaced it (#111, #113).

## 0.6.0 - 2026-12-13

### Added

- `scripts/irodori-cpu-server.py`: an HTTP front for the CPU-only [irodori-cpu](https://github.com/nyosegawa/irodori-cpu) runtime. It keeps one `irodori-cpu worker` resident and serves `GET /health`, `GET /v1/models` and `POST /v1/audio/speech` (WAV) on loopback, so the `speech-cpp` provider can speak without a GPU. Long input is split into chunks of about 120 characters without cutting `[tags]` or `<scope>` tags, and returned as one WAV. Unknown voices are rejected, never replaced (#107).

### Changed

- With `irodoriExpressionVersion: 5`, `speech-cpp` now offers v5 tag guidance when its model is an explicit Irodori v5 ID (for example `Irodori-TTS-v5-Small-MF`). Aliases and v4 models keep the v4 emoji guidance (#107).
- v5 tag guidance no longer recommends `<emphasis>`, which often had no audible effect in listening tests, and describes `<forceful>` as louder rather than more intense (#108).

### Fixed

- Tests now run in their own temporary directory that is removed afterwards. Leftover trees with deliberately broken symlinks could make plugin loading fail when `TMPDIR` was inside the plugin checkout. The CLI tests' fake `uv` stays CommonJS even under a `"type": "module"` package (#109).

## 0.5.2 - 2026-11-19

### Fixed

- Skip registration during `cli-metadata` and `setup-only` loads. With `irodoriExpressiveText` enabled, the expressive-text hook read `api.runtime.tts` during CLI metadata collection, where the host intentionally withholds runtime, and plugin registration failed. The plugin declares no CLI commands, so nothing is registered in those modes.

## 0.5.1 - 2026-11-14

### Fixed

- Remove personal model names from the distributed SBV2 default voice profile, plugin UI placeholders, runtime healthcheck script, bundled voice skill, ADR, and documentation. When `defaultModelName` / `defaultModelId` is not configured, resolve the default SBV2 voice profile (`voiceId: "default"`, `language: "JP"`) from the first model returned by `/models/info`, preferring `Neutral`, `00_Neutral`, or the model's first available style (#101).

## 0.5.0 - 2026-11-14

### Added

- Pronunciation replacements (`pronunciationReplacements` / `pronunciationReplacementsPath`) now apply to the Irodori and speech.cpp providers as well as SBV2. Each provider reads its own configuration on every synthesis and replaces only the text sent to the engine; settings are not inherited between providers, and an invalid dictionary fails before the speech server is contacted (#98).
- Document sharing one dictionary across providers by pointing each provider's `pronunciationReplacementsPath` at the same file, and how to merge existing dictionaries safely (#99).

### Changed

- Read the current session with `api.runtime.agent.session.getSessionEntryAsync` in the Irodori expressive-text hook. OpenClaw deprecates the synchronous `getSessionEntry` (final compatibility day 2026-12-31, removal in the first January 2027 stable release). A rejected read skips the guidance with the existing sanitized warning; there is no synchronous fallback (#96).
- Type the speech configuration hooks from `isConfiguredAsync`. The synchronous `isConfigured` is still supplied because the SDK type requires it until the removal release.

### Compatibility

- Raise the compatibility floor (`peerDependencies.openclaw`, `openclaw.compat.pluginApi`, `openclaw.compat.minGatewayVersion`) to the latest published OpenClaw, 2026.11.1, and pin it as the development SDK. Older hosts are not supported. The optional `prepareSpeechPromptContext` host patch is still required for expressive text.

## 0.4.0 - 2026-10-17

### Added

- Opt-in Irodori-only expressive speech guidance for the same response LLM. Uses separate audio text, offers all 45 documented annotations, and preserves 11 additional explicit annotations. Qwen instructions and existing TTS settings are unchanged.
- A separately reviewed OpenClaw host patch for a sanitized, canonical speech-selection context. Published SDK 2026.10.4 lacks this capability; older hosts skip the guidance with a warning and retain normal synthesis. This feature is not deployed by installing docs alone.
- Per-command Irodori workflow progress observations and checkpoint evidence, plus optional `--stall-timeout` (default 0, disabled). Retains failed-job receipts and saved artifacts without adopting incomplete models. This is diagnostic mitigation, not a claimed fix for the unexplained GPU stall (#94).

- Document the verified pull-request, merge, tag, and package-release completion procedure.

### Fixed

- Make SBV2 pronunciation dictionaries discoverable from the README, configuration hints, and bundled voice skill; document strict JSON, precedence, path resolution, and the distinction from upstream accent dictionaries (#93).

## 0.3.1 - 2026-10-16

### Fixed

- Type-check production code and tests against the real published OpenClaw 2026.10.4 SDK instead of plugin-owned ambient stubs. Use its typed `plugin-entry` facade and a typed registration API.
- Remove unsupported speech `capabilities` / `resolveCapabilities` fields. Preserve the SBV2 OpenAPI-based input guard immediately before synthesis; the current host does not consume provider-specific input-limit advertisements.
- Return `{ handled: false }` for unknown or policy-blocked directives.
- Honor the SDK's direct voice-list URL/key overrides and resolved request timeout.
- Resolve Irodori/speech.cpp configuration from the host's whole TTS envelope instead of treating that envelope as one provider's settings.
- Use current top-level `tts.providers` configuration in examples and `OPENCLAW_CONFIG_PATH` in runtime diagnostics.
- Provide the current-main async configuration hook alongside the synchronous hook still required by the published SDK.

### Compatibility

- Use 2026.9.9 as the modern speech-contract compatibility floor and 2026.10.4 as the pinned development SDK, not an exhaustively tested historical cutoff. Existing names and provider IDs are unchanged.
- Pin the real SDK as a development dependency; it is not bundled into the release archive. Production code and fixture contexts derive their types from that SDK.

## 0.3.0 - 2026-10-16

### Added

- Irodori-TTS and speech.cpp speech providers using their OpenAI-compatible WAV APIs.
- `sbv2-bridge irodori` commands for local audio ingestion, versioned delivery adjustments, audition, Speaker Inversion and LoRA training, listening notes, and provider configuration export.
- Bundled `irodori-production` skill, retaining the distinction between reference profiles, speaker embeddings, LoRA adapters, and base-model weights.
- Optional emotion-state-to-SBV2-profile selection with explicit per-request overrides taking precedence.

### Fixed

- Preserve Hugging Face snapshot paths when selecting local checkpoints, retaining the `.safetensors` suffix and adjacent tokenizer discovery rather than resolving to extensionless cache blobs.
- Resolve Talk configuration from the nested SBV2 provider configuration.
- Keep production sources immutable, retain failed-job receipts, and reject incomplete preparation or missing training artifacts.

### Distribution and verification

- Include compiled providers, the Python workflow, bundled skills, and architecture documentation. Exclude Python caches, local voice assets, profiles, and training output.
- Declare peer-install behavior in `pnpm-workspace.yaml` so current pnpm can install the committed lockfile with `--frozen-lockfile`.
- Speaker Inversion and LoRA were each exercised on an RTX 3080 10 GiB with batch size 1, BF16 computation, FP32 weights, and gradient checkpointing: three-step short-clip runs plus ten-step runs with a 27.8-second clip. Both short-run artifacts were reloaded for successful WAV synthesis.
- These are pipeline smoke tests, not evidence of completed voice-quality training. Full-model training, automatic production voice switching, streaming playback, and conversion between Python embeddings/LoRA and speech.cpp `voice.gguf` are not implemented by this workflow.

Existing SBV2 provider IDs, configuration, and production commands remain available. Release publication does not change a running Gateway or its selected voice.
