#!/usr/bin/env python3
"""Local, non-destructive Irodori voice production. No third-party wrapper dependencies."""
from __future__ import annotations

import argparse
import codecs
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
import wave


DEFAULT_STORE = Path.home() / ".openclaw/state/style-bert-vits2-bridge/irodori"
AUDIO_EXTENSIONS = {".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac"}
TEST_TEXTS = [
    "おかえり。今日の作業は、ここまで進んだよ。",
    "設定を確認した。接続先を変えて、もう一度試してみるね。",
    "明日の午後三時十五分に、もう一度知らせるよ。",
]
TONES = {
    "bright": "声の個性は保ち、明るく親しみやすい自然な話し方。",
    "calm": "声の個性は保ち、落ち着いた自然な話し方。抑揚を消さず、暗く沈みすぎない。",
    "neutral": "声の個性は保ち、自然な会話調。感情を誇張せず、聞き取りやすく話す。",
}

ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
STEP_RATIO = re.compile(r"(?<![/\w.])(\d+)\s*/\s*(\d+)(?![/\w.])")
STEP_VALUE = re.compile(r"\b(?:step|iteration|iter)[ _:=#-]*(\d+)\b", re.IGNORECASE)
CHECKPOINT_STEP = re.compile(r"(?:checkpoint|ckpt|step)[_.-]?(\d+)", re.IGNORECASE)
CHECKPOINT_HINT = re.compile(r"(?:checkpoint|ckpt|step)[_.-]?\d+|checkpoint_final|(?:speaker|adapter).*\.safetensors$", re.IGNORECASE)


def load_json(file: Path) -> dict:
    with file.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {file}")
    return value


def save_new(file: Path, data: dict) -> None:
    with file.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def write_json(file: Path, data: dict) -> None:
    """Atomically update a live observation file without replacing a receipt."""
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(f".{file.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, file)
    finally:
        temporary.unlink(missing_ok=True)


def digest(file: Path) -> str:
    h = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def checkpoint_path(value: str) -> Path:
    # HF snapshots link model.safetensors to an extensionless blob. Upstream uses
    # the suffix and adjacent tokenizer files, so retain the snapshot path.
    return Path(os.path.abspath(str(Path(value).expanduser())))


def wav_seconds(file: Path) -> float:
    with wave.open(str(file), "rb") as audio:
        if audio.getnchannels() < 1 or audio.getframerate() <= 0 or audio.getnframes() <= 0:
            raise ValueError(f"Empty or invalid WAV: {file}")
        return audio.getnframes() / audio.getframerate()


def safe_name(value: str) -> str:
    if not value or value in {".", ".."} or any(c in value for c in '/\\\0:'):
        raise ValueError("Name must be one directory component, without /, \\, or :")
    return value


def runtime(args) -> tuple[Path, str]:
    root = Path(args.irodori_root).expanduser().resolve()
    python = args.python or str(root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"))
    for script in ("infer.py", "prepare_manifest.py", "train.py"):
        if not (root / script).is_file():
            raise ValueError(f"Irodori source missing {script}: {root}")
    if not Path(python).is_file() and shutil.which(python) is None:
        raise ValueError(f"Irodori Python not found: {python}")
    return root, python


V5_CAPTIONS = ("voice_caption", "style_caption")
V5_CFG = ("cfg_scale_tag", "cfg_scale_voice", "cfg_scale_style")
V5_CONTINUATION = ("original_text", "continuation_wav", "continuation_latent")
DEFAULT_MODELS = {4: "Aratako/Irodori-TTS-v4.1-Small", 5: "Aratako/Irodori-TTS-v5-Small"}


def cli_flag(field: str) -> str:
    return "--" + field.replace("_", "-")


def profile_version(profile: dict, requested: int | None) -> int:
    stored = profile.get("irodoriVersion")
    if stored is not None and (type(stored) is not int or stored not in DEFAULT_MODELS):
        raise ValueError("Invalid irodoriVersion in profile")
    if stored is not None and requested is not None and stored != requested:
        raise ValueError(f"Profile is for Irodori v{stored}, not v{requested}")
    # Pre-v5 profiles have no version field; honor an explicit v5 selection as
    # before, but never silently send new v5 profiles through the v4 interface.
    return requested or stored or 4


def validate_v5_controls(options: dict, *, has_reference: bool) -> None:
    for field in V5_CAPTIONS:
        if field in options and not isinstance(options[field], str):
            raise ValueError(f"Invalid {field}: expected a string")
    if has_reference and options.get("voice_caption", "").strip():
        raise ValueError("voice_caption cannot be combined with reference audio or a speaker embedding")
    for field in V5_CFG:
        if field in options:
            value = options[field]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{field} must be finite and nonnegative")


def supplied_v5_controls(args) -> dict:
    return {field: value for field in V5_CAPTIONS + V5_CFG
            if (value := getattr(args, field, None)) is not None}


def continuation_options(args, version: int) -> dict:
    options = {field: value for field in V5_CONTINUATION
               if (value := getattr(args, field, None)) is not None}
    if not options:
        return options
    if version != 5:
        raise ValueError("Continuation requires Irodori v5")
    audio = [field for field in V5_CONTINUATION[1:] if field in options]
    if len(audio) != 1 or not options.get("original_text", "").strip():
        raise ValueError("Continuation requires --original-text and exactly one of --continuation-wav or --continuation-latent")
    if not options[audio[0]].strip():
        raise ValueError(f"{cli_flag(audio[0])} must not be blank")
    file = checkpoint_path(options[audio[0]])
    if not file.is_file():
        raise ValueError(f"Continuation input is not a file: {file}")
    options[audio[0]] = str(file)
    return options


def read_profile(file: str | Path, *, verify: bool = True) -> dict:
    file = Path(file).expanduser().resolve()
    data = load_json(file)
    if data.get("schemaVersion") != 1 or data.get("engine") != "irodori":
        raise ValueError(f"Not an Irodori voice profile: {file}")
    if not isinstance(data.get("model"), dict) or data["model"].get("source") not in {"local", "hf"}:
        raise ValueError(f"Invalid base model: {file}")
    version = profile_version(data, None)
    if not isinstance(data.get("assets"), list):
        raise ValueError(f"Invalid source audio list: {file}")
    no_ref = data.get("no_ref", False)
    if not isinstance(no_ref, bool) or (no_ref and (data["assets"] or data.get("refEmbed"))):
        raise ValueError("no_ref cannot be combined with reference audio or a speaker embedding")
    if not no_ref and not data["assets"]:
        raise ValueError(f"Profile has no source audio: {file}")
    if version == 4 and (no_ref or any(field in data for field in V5_CAPTIONS + V5_CFG)):
        raise ValueError("Profile uses v5 controls without irodoriVersion: 5")
    validate_v5_controls(data, has_reference=not no_ref)
    if not isinstance(data.get("caption"), str):
        raise ValueError(f"Invalid caption: {file}")
    speed = data.get("speed")
    if not isinstance(speed, (float, int)) or not math.isfinite(speed) or not 0.25 <= speed <= 4:
        raise ValueError(f"Speed must be between 0.25 and 4: {file}")
    if verify:
        for asset in data["assets"]:
            if digest(Path(asset["path"])) != asset["sha256"]:
                raise ValueError(f"Source audio changed: {asset['path']}")
        model = data["model"]
        if model["source"] == "local" and digest(Path(model["value"])) != model["sha256"]:
            raise ValueError("Base checkpoint changed since profile creation")
        for field in ("refEmbed", "loraAdapter"):
            if data.get(field) and not Path(data[field]).exists():
                raise ValueError(f"Missing {field}: {data[field]}")
        if data.get("refEmbed") and digest(Path(data["refEmbed"])) != data.get("refEmbedSha256"):
            raise ValueError("Speaker embedding changed since training")
        if data.get("loraAdapter"):
            for name, sha in data.get("loraFiles", {}).items():
                if digest(Path(data["loraAdapter"]) / name) != sha:
                    raise ValueError(f"LoRA artifact changed: {name}")
    return data


def ingest(args) -> dict:
    sources: list[Path] = []
    version = args.version or 4
    controls = supplied_v5_controls(args)
    if version == 4 and (args.no_ref or controls):
        raise ValueError("--no-ref and v5 caption/CFG controls require --version 5")
    if args.no_ref and args.source:
        raise ValueError("--no-ref cannot be combined with --source")
    validate_v5_controls(controls, has_reference=not args.no_ref)
    if version == 5 and args.caption is not None:
        raise ValueError("Use --style-caption instead of --caption for v5")
    for raw in args.source or []:
        source = Path(raw).expanduser().resolve()
        if source.is_dir():
            sources.extend(sorted(p for p in source.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() in AUDIO_EXTENSIONS))
        elif source.is_file() and source.suffix.lower() in AUDIO_EXTENSIONS:
            sources.append(source)
        else:
            raise ValueError(f"Not a supported audio source: {source}")
    sources = list(dict.fromkeys(sources))
    if not sources and not args.no_ref:
        raise ValueError("No audio files found; supply --source or use v5 --no-ref")
    name = safe_name(args.name)
    dest = Path(args.store).expanduser().resolve() / "voices" / name
    # Resolve the source list before creating the output; never re-ingest our own copies.
    if any(dest == p or dest in p.parents for p in sources):
        raise ValueError("Output directory contains source files")
    model = {"source": "hf", "value": args.hf_checkpoint or DEFAULT_MODELS[version]}
    if args.checkpoint:
        checkpoint = checkpoint_path(args.checkpoint)
        model = {"source": "local", "value": str(checkpoint), "sha256": digest(checkpoint)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir()  # exclusive: even partial or failed prior output is retained
    assets = []
    for index, source in enumerate(sources, 1):
        output = dest / f"ref_{index:04d}.wav"
        source_sha = digest(source)
        try:
            seconds = wav_seconds(source)
            shutil.copyfile(source, output)
        except (wave.Error, EOFError):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-i", str(source), "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(output)], check=True, stdout=subprocess.DEVNULL)
            seconds = wav_seconds(output)
        sidecar = source.with_suffix(".txt")
        assets.append({"path": str(output), "source": str(source), "sourceSha256": source_sha, "sha256": digest(output), "seconds": seconds,
                       "text": sidecar.read_text(encoding="utf-8").strip() if sidecar.is_file() else None})
    profile = {"schemaVersion": 1, "engine": "irodori", "name": name, "kind": "no-reference" if args.no_ref else "reference",
               "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": model,
               "assets": assets, "caption": args.caption or "", "speed": 1.0,
               "totalSeconds": sum(item["seconds"] for item in assets)}
    if version == 5:
        profile.update(irodoriVersion=5, no_ref=args.no_ref, **controls)
    file = dest / "profile.json"
    save_new(file, profile)
    return {"profilePath": str(file), "profile": profile, "weightsTrained": False,
            "warnings": ["References exceed 120s: select fewer clips for cloning, or train a speaker embedding."] if profile["totalSeconds"] > 120 else []}


def tune(args) -> dict:
    profile = read_profile(args.profile)
    version = profile_version(profile, args.version)
    controls = supplied_v5_controls(args)
    if args.caption is None and not args.tone and args.speed is None and not controls:
        raise ValueError("Specify a caption, --tone, --speed, or v5 CFG control")
    name = safe_name(args.name)
    if version == 5:
        if args.caption is not None:
            raise ValueError("Use --style-caption instead of --caption for v5")
        if args.tone and "style_caption" not in controls:
            controls["style_caption"] = f"{style_caption(profile)} {TONES[args.tone]}".strip()
        profile.update(irodoriVersion=5, **controls)
        validate_v5_controls(profile, has_reference=not profile.get("no_ref"))
    elif controls:
        raise ValueError("v5 caption/CFG controls require --version 5 or a v5 profile")
    elif args.caption is not None:
        profile["caption"] = args.caption
    elif args.tone:
        # Retain any existing identity description; delivery follows it.
        profile["caption"] = f"{profile['caption']} {TONES[args.tone]}".strip()
    if args.speed is not None:
        if not math.isfinite(args.speed) or not 0.25 <= args.speed <= 4:
            raise ValueError("Speed must be between 0.25 and 4")
        profile["speed"] = args.speed
    profile.update(name=name, parentProfile=str(Path(args.profile).expanduser().resolve()),
                   createdAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    dest = Path(args.store).expanduser().resolve() / "voices" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir()
    file = dest / "profile.json"
    save_new(file, profile)
    return {"profilePath": str(file), "profile": profile, "weightsTrained": False, "listeningDecision": "pending"}


def style_caption(profile: dict) -> str:
    # Legacy profiles had one caption; treat it only as delivery on v5.
    return profile.get("style_caption", profile["caption"])


def synthesis_options(profile: dict, version: int, overrides: dict) -> dict:
    no_ref = profile.get("no_ref", False)
    options = {}
    if profile.get("refEmbed"):
        options["ref_embed"] = profile["refEmbed"]
    elif not no_ref:
        if sum(asset["seconds"] for asset in profile["assets"]) > 120:
            raise ValueError("Reference audio exceeds 120s. Select clips explicitly or use a trained speaker embedding; no silent truncation.")
        options["ref_wavs"] = [asset["path"] for asset in profile["assets"]]
    if profile.get("loraAdapter"):
        options["lora_adapter"] = profile["loraAdapter"]
    if version == 4:
        if overrides or no_ref:
            raise ValueError("Caption/CFG overrides and no-reference synthesis require Irodori v5")
        options["caption"] = profile["caption"]
        return options
    controls = {field: profile[field] for field in ("voice_caption", *V5_CFG) if field in profile}
    controls.update(style_caption=style_caption(profile))
    controls.update(overrides)
    validate_v5_controls(controls, has_reference=not no_ref)
    options.update({k: v for k, v in controls.items() if not isinstance(v, str) or v.strip()})
    if no_ref:
        options["no_ref"] = True  # Server option; infer.py infers this from the absence of references.
    return options


def inference_command(root: Path, python: str, profile: dict, text: str, output: Path, seed: int, options: dict) -> list[str]:
    if not text.strip():
        raise ValueError("Synthesis text must not be empty")
    model = profile["model"]
    command = [python, str(root / "infer.py"), "--checkpoint" if model["source"] == "local" else "--hf-checkpoint", model["value"],
               "--text", text, "--output-wav", str(output), "--seed", str(seed),
               "--duration-scale", str(1.0 / profile["speed"])]
    for field, value in options.items():
        if field == "no_ref" or value == "":
            continue
        command.extend([cli_flag(field), *(value if isinstance(value, list) else [str(value)])])
    return command


class CommandStalled(RuntimeError):
    def __init__(self, message: str, progress: dict):
        super().__init__(message)
        self.progress = progress


def _timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write_progress(file: Path | None, progress: dict) -> None:
    if file is None:
        return
    # Progress is diagnostic and must not turn a real child result into a wrapper
    # failure if a filesystem becomes temporarily unavailable.
    try:
        write_json(file, progress)
    except OSError:
        pass


def validate_stall_timeout(value: float) -> float:
    if not math.isfinite(value) or value < 0:
        raise ValueError("Stall timeout must be zero (disabled) or a finite positive number of seconds")
    return value


def _checkpoint_evidence(paths: list[Path]) -> tuple[list[dict], list[int]]:
    evidence: list[dict] = []
    for root in paths:
        candidates = [root] if root.is_file() else root.rglob("*") if root.is_dir() else []
        for file in candidates:
            try:
                if not file.is_file() or not CHECKPOINT_HINT.search(file.name):
                    continue
                stat = file.stat()
            except OSError:
                continue
            # LoRA stores adapter_model.safetensors below checkpoint_<step>/.
            relative = file.name if root.is_file() else str(file.relative_to(root))
            match = CHECKPOINT_STEP.search(relative)
            evidence.append({
                "path": str(file),
                "step": int(match.group(1)) if match else None,
                "size": stat.st_size,
                "mtime": stat.st_mtime,
            })
    evidence.sort(key=lambda item: item["path"])
    steps = sorted({item["step"] for item in evidence if item["step"] is not None})
    return evidence, steps


def _terminate_owned_process(child: subprocess.Popen, grace_seconds: float = 10) -> None:
    """Stop only the child/group created by this wrapper, never other GPU jobs."""
    if os.name == "nt":
        if child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        return
    # A leader may exit on SIGTERM while a descendant ignores it. Reap the
    # leader, but keep ownership of its private group until it also disappears.
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        child.wait()
        return
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        child.poll()
        try:
            os.killpg(child.pid, 0)
        except ProcessLookupError:
            child.wait()
            return
        time.sleep(min(0.05, max(0, deadline - time.monotonic())))
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def run_command(
    command: list[str],
    root: Path,
    log: Path,
    *,
    progress_file: Path | None = None,
    evidence_paths: list[Path] | None = None,
    stall_timeout: float = 0.0,
) -> dict:
    validate_stall_timeout(stall_timeout)
    evidence_paths = evidence_paths or []
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    # Record only non-secret execution controls from the exact child snapshot.
    # Missing flags stay null; never serialize the full inherited environment.
    execution_environment = {
        key: env.get(key) for key in (
            "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE",
            "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
            "PYTHONUNBUFFERED",
        )
    }
    progress = {
        "state": "starting",
        "command": command,
        "startedAt": _timestamp(),
        "stallTimeout": stall_timeout,
        "executionEnvironment": execution_environment,
        "lastOutputAt": None,
        "lastActivityAt": None,
        "observedProgress": None,
        "savedSteps": [],
        "savedArtifacts": [],
    }
    _write_progress(progress_file, progress)
    stream = None
    reader = None
    child = None
    last_activity = time.monotonic()
    last_evidence_signature = None
    pending = ""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    last_persist = 0.0

    def persist(force: bool = False) -> None:
        nonlocal last_persist
        now = time.monotonic()
        if force or now - last_persist >= 0.5:
            _write_progress(progress_file, progress)
            last_persist = now

    def consume_output(final: bool = False) -> bool:
        nonlocal pending
        if reader is None:
            return False
        chunk = reader.read(65536)
        if not chunk and not final:
            return False
        now = _timestamp()
        if chunk:
            progress["lastOutputAt"] = now
            progress["lastActivityAt"] = now
        pending += decoder.decode(chunk, final=final)
        lines = pending.splitlines(keepends=True)
        pending = ""
        if lines and not final and not lines[-1].endswith(("\n", "\r")):
            pending = lines.pop()[-65536:]
        for raw_line in lines:
            line = ANSI_ESCAPE.sub("", raw_line).strip()
            ratios = STEP_RATIO.findall(line)
            values = STEP_VALUE.findall(line)
            if ratios:
                # tqdm includes epoch_step=1/7 after the actual 276/300.
                step, total = ratios[0]
                progress["observedProgress"] = {
                    "step": int(step),
                    "total": int(total),
                    "percent": (100.0 * int(step) / int(total)) if int(total) else None,
                    "line": line[-500:],
                    "observedAt": now,
                }
            elif values:
                progress["observedProgress"] = {
                    "step": int(values[-1]),
                    "total": None,
                    "percent": None,
                    "line": line[-500:],
                    "observedAt": now,
                }
        return bool(chunk)

    def drain_output() -> None:
        while consume_output():
            pass
        consume_output(final=True)

    def scan_evidence() -> bool:
        nonlocal last_evidence_signature
        artifacts, steps = _checkpoint_evidence(evidence_paths)
        signature = tuple((item["path"], item["size"], item["mtime"]) for item in artifacts)
        changed = signature != last_evidence_signature
        last_evidence_signature = signature
        progress["savedArtifacts"] = artifacts
        progress["savedSteps"] = steps
        if changed:
            progress["lastEvidenceAt"] = _timestamp()
            progress["lastActivityAt"] = progress["lastEvidenceAt"]
        return changed

    try:
        stream = log.open("a", encoding="utf-8")
        stream.write(json.dumps(command, ensure_ascii=False) + "\n")
        stream.flush()
        reader = log.open("rb")
        reader.seek(0, os.SEEK_END)
        popen_options = {
            "cwd": root,
            "stdout": stream,
            "stderr": subprocess.STDOUT,
            "env": env,
        }
        if os.name == "nt":
            popen_options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_options["start_new_session"] = True
        child = subprocess.Popen(command, **popen_options)
        progress.update(state="running", pid=child.pid, lastActivityAt=_timestamp())
        persist(force=True)
        last_activity = time.monotonic()
        while True:
            output_changed = consume_output()
            evidence_changed = scan_evidence()
            if output_changed or evidence_changed:
                last_activity = time.monotonic()
            persist()
            code = child.poll()
            if code is not None:
                break
            if stall_timeout and time.monotonic() - last_activity >= stall_timeout:
                progress.update(
                    state="stalled",
                    endedAt=_timestamp(),
                    stallReason=f"No child output or checkpoint evidence for {stall_timeout:g}s",
                )
                _terminate_owned_process(child)
                drain_output()
                scan_evidence()
                persist(force=True)
                raise CommandStalled(
                    f"Command stalled for {stall_timeout:g}s; see {log} and {progress_file or 'progress'}",
                    copy.deepcopy(progress),
                )
            time.sleep(0.25)
        # Drain bounded reads and parse a final unterminated progress line.
        drain_output()
        scan_evidence()
        progress.update(state="succeeded" if code == 0 else "failed", endedAt=_timestamp(), exitCode=code)
        persist(force=True)
        if code != 0:
            raise RuntimeError(f"Command exited {code}; see {log}")
        return copy.deepcopy(progress)
    except CommandStalled:
        raise
    except BaseException as error:
        if child is not None and child.poll() is None:
            _terminate_owned_process(child)
        if progress["state"] not in {"succeeded", "failed", "stalled", "interrupted"}:
            progress.update(
                state="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                endedAt=_timestamp(),
                error=str(error) or type(error).__name__,
            )
            persist(force=True)
        raise
    finally:
        if reader is not None:
            reader.close()
        if stream is not None:
            stream.close()


def job_dir(args, prefix: str) -> Path:
    return Path(args.output_dir).expanduser().resolve() if args.output_dir else Path(args.store).expanduser().resolve() / "jobs" / f"{prefix}-{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"


def audition(args) -> dict:
    root, python = runtime(args)
    validate_stall_timeout(args.stall_timeout)
    profiles = [("A", str(Path(args.profile).expanduser().resolve()), read_profile(args.profile))]
    version = profile_version(profiles[0][2], args.version)
    overrides = supplied_v5_controls(args)
    continuation = continuation_options(args, version)
    if args.candidate:
        candidate = read_profile(args.candidate)
        base = profiles[0][2]
        if (profile_version(candidate, args.version) != version
                or any(candidate.get(field) != base.get(field)
                       for field in ("model", "assets", "refEmbed", "loraAdapter"))
                or (candidate.get("voice_caption", "").strip() != base.get("voice_caption", "").strip())
                or (candidate.get("cfg_scale_voice") != base.get("cfg_scale_voice"))):
            raise ValueError("Tone comparison must keep the version, base model, and speaker conditioning fixed")
        profiles.append(("B", str(Path(args.candidate).expanduser().resolve()), candidate))
    texts = [args.text] if args.text is not None else TEST_TEXTS
    if args.texts:
        texts = [s.strip() for s in Path(args.texts).expanduser().read_text(encoding="utf-8").splitlines() if s.strip()]
    if not texts:
        raise ValueError("No test texts")
    dest = job_dir(args, "audition")
    commands, samples = [], []
    for index, text in enumerate(texts, 1):
        for label, file, profile in profiles:
            name = f"{label}_{index:02d}.wav"
            output = dest / name
            options = synthesis_options(profile, version, overrides) | continuation
            commands.append(inference_command(root, python, profile, text, output, args.seed, options))
            samples.append({"id": name[:-4], "profilePath": file, "text": text, "seed": args.seed, "path": str(output), "decision": "pending"})
    plan = {"operation": "audition", "outputDir": str(dest), "commands": commands, "samples": samples,
            "progressDir": str(dest / "progress"), "stallTimeout": args.stall_timeout}
    if args.plan:
        return plan
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir()
    receipt = {**plan, "state": "running"}
    save_new(dest / "plan.json", plan)
    try:
        for command, sample in zip(commands, samples):
            progress_file = dest / "progress" / f"{sample['id']}.json"
            sample["progressPath"] = str(progress_file)
            progress = run_command(command, root, dest / "job.log",
                                   progress_file=progress_file, evidence_paths=[dest],
                                   stall_timeout=args.stall_timeout)
            receipt.setdefault("commandProgress", []).append(progress)
            sample["seconds"] = wav_seconds(Path(sample["path"]))
            sample["sha256"] = digest(Path(sample["path"]))
        receipt["state"] = "succeeded"
    except BaseException as error:
        receipt.update(state="failed", firstError=str(error) or type(error).__name__)
        receipt["progressPath"] = str(dest / "progress")
        if isinstance(error, CommandStalled):
            receipt.update(lastProgress=error.progress.get("observedProgress"),
                           savedSteps=error.progress.get("savedSteps", []),
                           savedArtifacts=error.progress.get("savedArtifacts", []))
        raise
    finally:
        save_new(dest / "audition.json", receipt)
    return {"manifestPath": str(dest / "audition.json"), **receipt}


# v5 tag layering: the same line read with progressively richer tags, so the difference
# between a bare emotion tag and emotion + acting + a scope tag can be heard.
TAG_STYLES = ("plain", "emotion", "acting", "scoped", "wrapped")
V5_SCOPE_TAGS = ("whisper", "emphasis", "soft", "fast", "slow", "stress", "forceful")
TAG_SCENES = [
    {"name": "joy", "text": "ほんとに？やった、ずっと待ってたんだよ！", "emotion": "cheerful",
     "acting": ["upbeat", "breathless"], "after": "soft breathy giggle", "scope": "fast"},
    {"name": "sad", "text": "ごめんね。もう、会えないんだ。", "emotion": "sad",
     "acting": ["trembling", "hesitant"], "before": "soft breathy sigh", "scope": "soft"},
    {"name": "angry", "text": "何度言ったら分かるの。いい加減にして！", "emotion": "angry",
     "acting": ["firm", "strained"], "before": "sharp inhale", "scope": "forceful"},
    {"name": "shy", "text": "べ、別に、きみのためにやったわけじゃないから。", "emotion": "shy",
     "acting": ["flustered", "hesitant"], "after": "soft breathy chuckle", "scope": "fast"},
    {"name": "secret", "text": "ねえ、これ、まだ誰にも言ってないんだけど。", "emotion": "playful",
     "acting": ["teasing", "hushed"], "after": "soft breathy giggle", "scope": "whisper"},
    {"name": "weary", "text": "はあ。今日はもう、何もしたくない。", "emotion": "weary",
     "acting": ["breathy", "drawn-out"], "before": "breathy sigh", "scope": "slow"},
]
TAG_DESCRIPTION = re.compile(r"^[a-z][a-z -]*[a-z]$")


def _tag_words(value, field: str) -> str:
    if not isinstance(value, str) or not TAG_DESCRIPTION.match(value.strip()):
        raise ValueError(f"Scene {field} must be a short lowercase English description: {value!r}")
    return value.strip()


def read_tag_scene(raw, index: int) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"Scene {index} must be a JSON object")
    text = raw.get("text")
    if not isinstance(text, str) or not text.strip() or re.search(r"[\[\]<>]", text):
        raise ValueError(f"Scene {index} needs plain text without [tags] or <scopes>; the styles add them")
    acting = raw.get("acting", [])
    if isinstance(acting, str):
        acting = [part for part in acting.split(",") if part.strip()]
    if not isinstance(acting, list):
        raise ValueError(f"Scene {index} acting must be a list or comma-separated string")
    scope = raw.get("scope")
    if scope not in V5_SCOPE_TAGS:
        raise ValueError(f"Scene {index} scope must be one of {', '.join(V5_SCOPE_TAGS)}")
    scene = {"name": safe_name(str(raw.get("name") or f"scene{index}")), "text": text.strip(),
             "emotion": _tag_words(raw.get("emotion"), "emotion"),
             "acting": [_tag_words(item, "acting") for item in acting], "scope": scope}
    for field in ("before", "after"):
        if raw.get(field) is not None:
            scene[field] = _tag_words(raw[field], field)
    return scene


def read_tag_scenes(file: str) -> list[dict]:
    content = Path(file).expanduser().read_text(encoding="utf-8")
    stripped = content.lstrip()
    rows = json.loads(stripped) if stripped.startswith("[") else [json.loads(line) for line in content.splitlines() if line.strip()]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Scenes file needs a JSON array or JSONL rows")
    return [read_tag_scene(row, index) for index, row in enumerate(rows, 1)]


def tag_variant(scene: dict, style: str) -> str:
    """The scene's line with one layering style; `plain` and `emotion` are the baselines."""
    text = scene["text"]
    if style == "plain":
        return text
    if style == "emotion":
        return f"[{scene['emotion']}]{text}"
    lead = "[" + ", ".join([scene["emotion"], *scene["acting"]]) + "]"
    before = f"[{scene['before']}]" if scene.get("before") else ""
    after = f"[{scene['after']}]" if scene.get("after") else ""
    open_tag, close_tag = f"<{scene['scope']}>", f"</{scene['scope']}>"
    if style == "acting":
        return lead + before + text + after
    if style == "scoped":   # tags outside, the spoken words inside the scope
        return lead + before + open_tag + text + close_tag + after
    if style == "wrapped":  # the scope around the tags and the words
        return open_tag + lead + before + text + after + close_tag
    raise ValueError(f"Unknown tag style: {style}")


def speech_api_root(base_url: str) -> str:
    root = base_url.rstrip("/")
    return root[:-3] if root.endswith("/v1") else root


def _http_json(url: str, timeout: float, body: dict | None = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise ValueError(f"{url} answered {error.code}: {detail}") from None


def served_model(root: str, timeout: float) -> tuple[str | None, list[str]]:
    _, payload = _http_json(f"{root}/v1/models", timeout)
    models = json.loads(payload).get("data") or []
    if not models:
        return None, []
    voices = [voice.get("name") for voice in (models[0].get("speech") or {}).get("voices", []) if voice.get("name")]
    return models[0].get("id"), voices


def join_wavs(files: list[Path], dest: Path, gap_seconds: float = 0.7) -> None:
    params, frames = None, []
    for file in files:
        with wave.open(str(file), "rb") as audio:
            current = (audio.getnchannels(), audio.getsampwidth(), audio.getframerate())
            if params and current != params:
                raise ValueError(f"Cannot join WAVs with different formats: {file}")
            params = current
            frames.append(audio.readframes(audio.getnframes()))
    channels, width, rate = params
    silence = b"\0" * (int(rate * gap_seconds) * channels * width)
    with dest.open("xb") as stream, wave.open(stream, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(silence.join(frames))


def tag_compare(args) -> dict:
    """Synthesize each scene in several v5 tag styles through a running speech API."""
    styles = [style.strip() for style in args.styles.split(",") if style.strip()]
    if not styles or any(style not in TAG_STYLES for style in styles):
        raise ValueError(f"--styles takes a comma-separated subset of {','.join(TAG_STYLES)}")
    scenes = read_tag_scenes(args.scenes) if args.scenes else [read_tag_scene(s, i) for i, s in enumerate(TAG_SCENES, 1)]
    extra = json.loads(args.request_json) if args.request_json else {}
    if not isinstance(extra, dict) or {"input", "voice", "model"} & extra.keys():
        raise ValueError("--request-json must be an object without input, voice or model")
    root = speech_api_root(args.base_url)
    model, voice = args.model, args.voice
    dest = job_dir(args, "tag-compare")
    samples, joined = [], []
    for number, scene in enumerate(scenes, 1):
        for style in styles:
            sample_id = f"{number:02d}-{scene['name']}-{style}"
            samples.append({"id": sample_id, "scene": scene["name"], "style": style, "plainText": scene["text"],
                            "text": tag_variant(scene, style), "seed": args.seed,
                            "path": str(dest / f"{sample_id}.wav"), "decision": "pending"})
    for number, line in enumerate(args.line or [], 1):
        sample_id = f"custom-{number:02d}"
        samples.append({"id": sample_id, "scene": "custom", "style": "custom", "plainText": None, "text": line,
                        "seed": args.seed, "path": str(dest / f"{sample_id}.wav"), "decision": "pending"})
    plan = {"operation": "tag-compare", "outputDir": str(dest), "endpoint": f"{root}/v1/audio/speech",
            "model": model, "voice": voice, "styles": styles, "request": extra, "samples": samples,
            "listenOrder": "Within a scene the text, voice and seed are fixed; only the tags change."}
    if args.plan:
        return plan
    if not model or not voice:
        served, voices = served_model(root, args.timeout)
        model = model or served
        voice = voice or (voices[0] if voices else None)
        if not voice:
            raise ValueError("The server lists no voice; pass --voice")
    plan.update(model=model, voice=voice)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir()
    receipt = {**plan, "state": "running"}
    try:
        for sample in samples:
            body = {**extra, "input": sample["text"], "voice": voice, "response_format": "wav", "seed": args.seed}
            if model:
                body["model"] = model
            started = time.monotonic()
            kind, audio = _http_json(plan["endpoint"], args.timeout, body)
            if not audio.startswith(b"RIFF"):
                raise ValueError(f"{sample['id']}: expected WAV, got {kind or 'unknown content'}")
            output = Path(sample["path"])
            with output.open("xb") as stream:
                stream.write(audio)
            sample.update(seconds=round(wav_seconds(output), 3), synthesisSeconds=round(time.monotonic() - started, 2),
                          sha256=digest(output))
        if args.join:
            for scene in dict.fromkeys(sample["scene"] for sample in samples if sample["scene"] != "custom"):
                parts = [s for s in samples if s["scene"] == scene]
                file = dest / f"{parts[0]['id'].rsplit('-', 1)[0]}-all.wav"
                join_wavs([Path(s["path"]) for s in parts], file)
                joined.append({"scene": scene, "order": [s["style"] for s in parts], "path": str(file)})
            receipt["joined"] = joined
        receipt["state"] = "succeeded"
    except BaseException as error:
        receipt.update(state="failed", firstError=str(error) or type(error).__name__)
        raise
    finally:
        save_new(dest / "tag-compare.json", receipt)
    return {"manifestPath": str(dest / "tag-compare.json"), **receipt}


def transcript_map(file: str | None) -> dict[str, str]:
    result = {}
    if file:
        with Path(file).expanduser().open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                audio, text = row.get("audio"), row.get("text")
                if not isinstance(audio, str) or not isinstance(text, str) or not text.strip():
                    raise ValueError("Transcript JSONL rows require audio (path) and non-empty text")
                key = str(Path(audio).expanduser().resolve())
                if key in result:
                    raise ValueError(f"Duplicate transcript path: {key}")
                result[key] = text.strip()
    return result


def transcribe_local(file: Path, url: str) -> str:
    base = urllib.parse.urlsplit(url)
    if base.scheme != "http" or base.hostname not in {"127.0.0.1", "localhost", "::1"} or base.username or base.password:
        raise ValueError("Automatic ASR accepts only a loopback HTTP server; never uploads source audio to a cloud service")
    boundary = "irodori-" + uuid.uuid4().hex
    audio = file.read_bytes()
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + audio + f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n--{boundary}--\r\n'.encode())
    request = urllib.request.Request(url.rstrip("/") + "/v1/audio/transcriptions", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("ASR redirects are not followed")

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    with opener.open(request, timeout=300) as response:
        text = json.load(response).get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("ASR returned no transcript")
    return text.strip()


def training(args) -> dict:
    root, python = runtime(args)
    profile = read_profile(args.profile)
    version = profile_version(profile, args.version)
    if profile.get("no_ref"):
        raise ValueError("Training requires a reference profile with source audio")
    if args.steps < 1 or args.batch_size < 1:
        raise ValueError("Training steps and batch size must be positive")
    if profile.get("refEmbed") or profile.get("loraAdapter"):
        raise ValueError("Start a new training run from the reference profile; continuation of trained adapters is not implemented")
    checkpoint = checkpoint_path(args.checkpoint) if args.checkpoint else Path(profile["model"]["value"]) if profile["model"]["source"] == "local" else None
    if checkpoint is None or not checkpoint.is_file():
        raise ValueError("Training needs the local base checkpoint via --checkpoint (resolve the profile's Hugging Face base first)")
    if profile["model"]["source"] == "local" and digest(checkpoint) != profile["model"]["sha256"]:
        raise ValueError("Training checkpoint differs from the profile base model")
    config = root / "configs" / f"train_v{version}_small_{'speaker_inversion' if args.method == 'speaker-inversion' else 'lora'}.yaml"
    if not config.is_file():
        raise ValueError(f"Missing upstream training configuration: {config}")
    validate_stall_timeout(args.stall_timeout)
    transcripts = transcript_map(args.transcripts)
    rows = []
    captions = {"caption": profile["caption"]} if version == 4 else {"style_caption": style_caption(profile)}
    caption_args = [arg for field in captions for arg in (f"{cli_flag(field)}-column", field)]
    for asset in profile["assets"]:
        text = transcripts.get(asset["path"]) or transcripts.get(asset["source"]) or asset.get("text")
        rows.append({"audio": asset["path"], "text": text, "speaker": profile["name"], **captions})
    missing = [row["audio"] for row in rows if not row["text"]]
    # Short clips match upstream training limits; do not let prepare silently skip them.
    too_long = [asset["path"] for asset in profile["assets"] if asset["seconds"] > 30]
    dest = job_dir(args, "training")
    commands = [
        [python, str(root / "prepare_manifest.py"), "--dataset", "json", "--data-files", str(dest / "source.jsonl"), "--audio-column", "audio", "--text-column", "text", *caption_args, "--speaker-column", "speaker", "--speaker-id-prefix", profile["name"], "--output-manifest", str(dest / "train.jsonl"), "--latent-dir", str(dest / "latents"), "--device", args.device],
        [python, str(root / "train.py"), "--config", str(config), "--manifest", str(dest / "train.jsonl"), "--init-checkpoint", str(checkpoint), "--output-dir", str(dest / "checkpoints"), "--device", args.device, "--max-steps", str(args.steps), "--batch-size", str(args.batch_size), "--num-workers", "0", "--gradient-checkpointing", "--lr-scheduler", "none", "--valid-ratio", "0", "--no-wandb"],
    ]
    plan = {"operation": "training", "method": args.method, "baseCheckpoint": str(checkpoint), "baseSha256": digest(checkpoint),
            "outputDir": str(dest), "commands": commands, "missingTranscripts": missing, "clipsOver30Seconds": too_long,
            "ready": (not missing or bool(args.asr_url)) and not too_long, "autoAdopt": False,
            "progressDir": str(dest / "progress"), "stallTimeout": args.stall_timeout}
    if args.plan:
        return plan
    if too_long:
        raise ValueError("Split source clips over 30s before training; source audio is not modified automatically")
    if missing and not args.asr_url:
        raise ValueError("Missing transcripts: provide matching .txt sidecars, --transcripts JSONL, or --asr-url for local ASR")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir()
    receipt = {**plan, "state": "running"}
    save_new(dest / "plan.json", plan)
    progress_files = [dest / "progress" / "prepare.json", dest / "progress" / "train.json"]
    try:
        for row in rows:
            if not row["text"]:
                row["text"] = transcribe_local(Path(row["audio"]), args.asr_url)
        with (dest / "source.jsonl").open("x", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        prepared_progress = run_command(commands[0], root, dest / "job.log",
                                        progress_file=progress_files[0],
                                        evidence_paths=[dest / "latents"],
                                        stall_timeout=args.stall_timeout)
        receipt.setdefault("commandProgress", []).append(prepared_progress)
        with (dest / "train.jsonl").open(encoding="utf-8") as stream:
            prepared = [json.loads(line) for line in stream if line.strip()]
        if len(prepared) != len(rows) or not prepared:
            raise ValueError(f"Preparation retained {len(prepared)}/{len(rows)} clips; inspect job.log before training")
        for row in prepared:
            if not row.get("text") or not row.get("num_frames", 0) > 0 or not (dest / row["latent_path"]).is_file():
                raise ValueError("Upstream preparation returned an incomplete latent row")
        trained_progress = run_command(commands[1], root, dest / "job.log",
                                      progress_file=progress_files[1],
                                      evidence_paths=[dest / "checkpoints"],
                                      stall_timeout=args.stall_timeout)
        receipt.setdefault("commandProgress", []).append(trained_progress)
        trained = copy.deepcopy(profile)
        if version == 5:
            trained["irodoriVersion"] = 5
        trained.update(kind=args.method, parentProfile=str(Path(args.profile).expanduser().resolve()),
                       createdAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                       model={"source": "local", "value": str(checkpoint), "sha256": plan["baseSha256"]})
        if args.method == "speaker-inversion":
            artifact = dest / "checkpoints/checkpoint_final.speaker.safetensors"
            if not artifact.is_file() or artifact.stat().st_size == 0:
                raise ValueError("Training did not create the final speaker embedding")
            trained.update(refEmbed=str(artifact), refEmbedSha256=digest(artifact))
        else:
            artifact = dest / "checkpoints/checkpoint_final"
            required = ("adapter_config.json", "adapter_model.safetensors")
            if not all((artifact / name).is_file() and (artifact / name).stat().st_size for name in required):
                raise ValueError("Training did not create a complete final LoRA adapter")
            trained.update(loraAdapter=str(artifact), loraFiles={str(file.relative_to(artifact)): digest(file) for file in artifact.rglob("*") if file.is_file()})
        save_new(dest / "profile.json", trained)
        receipt.update(state="succeeded", profilePath=str(dest / "profile.json"), artifactPath=str(artifact))
    except BaseException as error:
        receipt.update(state="failed", firstError=str(error) or type(error).__name__)
        receipt["progressPath"] = str(dest / "progress")
        if isinstance(error, CommandStalled):
            receipt.update(lastProgress=error.progress.get("observedProgress"),
                           savedSteps=error.progress.get("savedSteps", []),
                           savedArtifacts=error.progress.get("savedArtifacts", []))
        raise
    finally:
        save_new(dest / "job.json", receipt)
    return receipt


def export_config(args) -> dict:
    profile = read_profile(args.profile)
    version = profile_version(profile, args.version)
    options = synthesis_options(profile, version, supplied_v5_controls(args)) | continuation_options(args, version)
    provider_config = {"baseUrl": args.base_url, "model": "irodori-tts", "voice": "none", "speed": profile["speed"], "irodori": options}
    if version == 5:
        provider_config["irodoriApiVersion"] = 5
    return {"provider": "irodori", "config": provider_config,
            "baseModel": profile["model"], "requiresSameBaseCheckpoint": True, "applied": False}


def note(args) -> dict:
    file = Path(args.manifest).expanduser().resolve()
    data = load_json(file)
    sample = next((item for item in data.get("samples", []) if item["id"] == args.sample), None)
    if sample is None:
        raise ValueError(f"Unknown audition sample: {args.sample}")
    sample.update(decision=args.decision, note=args.message)
    # Versioned annotation: never rewrite generation evidence or another listening note.
    dest = file.with_name(f"{file.stem}-note-{uuid.uuid4().hex[:8]}.json")
    data["parentManifest"] = str(file)
    save_new(dest, data)
    return {"manifestPath": str(dest), "sample": sample, "autoAdopt": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("status", "create", "tune", "inspect", "list", "audition", "tag-compare", "train", "export", "note"):
        sub = commands.add_parser(command)
        if command == "tag-compare":
            sub.description = ("Read each scene with v5 tags layered step by step (plain, emotion, acting, "
                               "scoped, wrapped) through a running speech API, with the voice and seed fixed.")
            sub.add_argument("--store", default=str(DEFAULT_STORE))
            sub.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
            sub.add_argument("--base-url", default="http://127.0.0.1:8767",
                             help="irodori-cpu-server.py, speech.cpp or Irodori server root or /v1 URL")
            sub.add_argument("--voice", help="registered voice (default: the first one the server lists)")
            sub.add_argument("--model", help="model id to send (default: the one the server lists)")
            sub.add_argument("--scenes", help="JSON array or JSONL: text, emotion, acting, scope, optional before/after/name")
            sub.add_argument("--line", action="append", help="extra hand-tagged line sent as is; repeatable")
            sub.add_argument("--styles", default=",".join(TAG_STYLES), help=f"subset of {','.join(TAG_STYLES)}")
            sub.add_argument("--request-json", help='extra request fields, e.g. {"instructions": "..."}')
            sub.add_argument("--seed", type=int, default=42)
            sub.add_argument("--timeout", type=float, default=300.0, help="seconds per request")
            sub.add_argument("--join", action="store_true", help="also write one WAV per scene with the styles in order")
            sub.add_argument("--output-dir")
            sub.add_argument("--plan", action="store_true", help="Show the tagged texts without synthesizing")
            continue
        sub.add_argument("--store", default=str(DEFAULT_STORE))
        sub.add_argument("--json", action="store_true", help="Output is always JSON; retained for CLI consistency")
        if command in {"status", "audition", "train"}:
            sub.add_argument("--irodori-root", default=os.environ.get("IRODORI_ROOT", str(Path.home() / "src/Irodori-TTS")))
            sub.add_argument("--python", help="Python from the Irodori environment; no dependency installation")
        if command in {"create", "tune", "audition", "train", "export"}:
            sub.add_argument("--version", type=int, choices=(4, 5), help="Irodori version (defaults to profile version, or v4)")
        if command in {"create", "tune", "audition", "export"}:
            for field in V5_CAPTIONS:
                sub.add_argument(cli_flag(field), help="v5 speaker description (no reference)" if field == "voice_caption" else "v5 delivery description")
            for field in V5_CFG:
                sub.add_argument(cli_flag(field), type=float, help="v5 Rectified Flow guidance scale")
        if command in {"audition", "export"}:
            sub.add_argument("--original-text", help="v5 transcript of the continuation audio")
            prefix = sub.add_mutually_exclusive_group()
            prefix.add_argument("--continuation-wav", help="v5 existing audio to continue")
            prefix.add_argument("--continuation-latent", help="v5 existing audio latent to continue")
        if command in {"tune", "inspect", "audition", "train", "export"}:
            sub.add_argument("--profile", required=True)
        if command in {"create", "tune"}:
            sub.add_argument("--name", required=True)
            sub.add_argument("--caption")
        if command == "create":
            sub.add_argument("--source", action="append")
            sub.add_argument("--no-ref", action="store_true", help="v5 profile without reference audio (supports voice design)")
            model = sub.add_mutually_exclusive_group()
            model.add_argument("--checkpoint")
            model.add_argument("--hf-checkpoint")
        if command == "tune":
            sub.add_argument("--tone", choices=TONES)
            sub.add_argument("--speed", type=float)
        if command in {"audition", "train"}:
            sub.add_argument("--output-dir")
            sub.add_argument("--plan", action="store_true", help="Read-only execution plan")
            sub.add_argument("--stall-timeout", type=float, default=0.0,
                             help="Abort after this many seconds without child output or checkpoint evidence (0 disables)")
        if command == "audition":
            sub.add_argument("--candidate", help="Compare delivery changes with identity held fixed")
            texts = sub.add_mutually_exclusive_group()
            texts.add_argument("--text")
            texts.add_argument("--texts", help="UTF-8, one sentence per line")
            sub.add_argument("--seed", type=int, default=42)
        if command == "train":
            sub.add_argument("--method", choices=("speaker-inversion", "lora"), default="speaker-inversion")
            sub.add_argument("--checkpoint", help="Local base checkpoint matching the profile")
            sub.add_argument("--transcripts", help="JSONL rows with absolute audio path and text")
            sub.add_argument("--asr-url", help="Local OpenAI-compatible transcription server; no cloud upload")
            sub.add_argument("--steps", type=int, default=300)
            sub.add_argument("--batch-size", type=int, default=1)
            sub.add_argument("--device", default="cuda")
        if command == "export":
            sub.add_argument("--base-url", default="http://127.0.0.1:8088")
        if command == "note":
            sub.add_argument("--manifest", required=True)
            sub.add_argument("--sample", required=True)
            sub.add_argument("--decision", required=True, choices=("adopt", "hold", "reject"))
            sub.add_argument("--message", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            root, python = runtime(args)
            result = {"irodoriRoot": str(root), "python": python, "sourceAvailable": True, "gpuTested": False,
                      "serverRequiredForProduction": False, "store": str(Path(args.store).expanduser())}
        elif args.command == "inspect":
            result = read_profile(args.profile)
        elif args.command == "list":
            result = {"profiles": [str(file) for file in sorted((Path(args.store).expanduser() / "voices").glob("*/profile.json"))]}
        else:
            result = {"create": ingest, "tune": tune, "audition": audition, "tag-compare": tag_compare,
                      "train": training, "export": export_config, "note": note}[args.command](args)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"ok": False, "error": str(error) or type(error).__name__}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    def interrupted(signum, frame):
        raise KeyboardInterrupt(f"Interrupted by signal {signum}")
    signal.signal(signal.SIGTERM, interrupted)
    raise SystemExit(main())
