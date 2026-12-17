#!/usr/bin/env python3
"""HTTP front for one resident `irodori-cpu worker` (https://github.com/nyosegawa/irodori-cpu).

Serves the part of the speech.cpp API that the bridge's `speech-cpp` provider uses:
GET /health, GET /v1/models, POST /v1/audio/speech (WAV). Loopback only.
Only registered voices are served; an unknown voice is an error, never replaced.

    irodori-cpu-server.py --voice NAME=/path/to/name.voice.gguf [--port 8767]
"""
import argparse, base64, io, json, os, re, subprocess, sys, threading, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHUNK_CHARS = 120          # keeps each worker request well under its 60 s / 256 token limits
CHUNK_TIMEOUT_S = 90
MAX_BODY_BYTES = 1 << 20
OPTIONS = ('seed', 'language', 'instructions', 'speed', 'steps', 'seconds', 'duration_scale', 'codec_decoder')
SCOPE = re.compile(r'<(/?)[a-z]+>')
TOKEN = re.compile(r'\[[^\]\n]*\]|.', re.DOTALL)   # a [tag] or one character


def split_clauses(sentence, limit):
    """Cut at commas, then by length, never inside a [tag]."""
    clauses, current = [], ''
    for token in TOKEN.findall(sentence):
        if current and len(current) + len(token) > limit:
            clauses.append(current)
            current = ''
        current += token
        if token in ('、', ','):
            clauses.append(current)
            current = ''
    return clauses + [current] if current else clauses


def split_text(text, limit=CHUNK_CHARS):
    """Join sentences into chunks of at most `limit` characters.

    A `<tag>...</tag>` scope is never cut, even when it makes a chunk longer.
    """
    sentences, depth = [], 0
    for sentence in re.findall(r'[^。！？!?\n]*[。！？!?\n]+(?:</[a-z]+>)*|[^。！？!?\n]+$', text):
        if depth > 0:
            sentences[-1] += sentence
        else:
            sentences.append(sentence)
        depth = max(0, depth + sum(-1 if m.group(1) else 1 for m in SCOPE.finditer(sentence)))
    parts = []
    for sentence in sentences:
        if len(sentence) > limit and not SCOPE.search(sentence):
            parts += split_clauses(sentence, limit)
        else:
            parts.append(sentence)
    chunks = []
    for part in parts:
        if chunks and len(chunks[-1]) + len(part) <= limit:
            chunks[-1] += part
        else:
            chunks.append(part)
    return [c.strip() for c in chunks if c.strip()]


class Worker:
    """One `irodori-cpu worker`; requests are serialized."""

    def __init__(self, command):
        self.lock = threading.Lock()
        self.count = 0
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding='utf-8')
        ready = json.loads(self.proc.stdout.readline() or '{}')
        if ready.get('type') != 'ready':
            raise RuntimeError(f'irodori-cpu worker did not start: {ready.get("error", ready)}')
        self.model = ready['model']['name']
        self.rate = ready['model']['sample_rate']

    def synthesize(self, text, voice, options):
        with self.lock:
            self.count += 1
            timer = threading.Timer(CHUNK_TIMEOUT_S, self.proc.kill)
            timer.start()
            try:
                request = {**options, 'type': 'synthesize', 'id': str(self.count), 'text': text, 'voice': voice}
                self.proc.stdin.write(json.dumps(request) + '\n')
                self.proc.stdin.flush()
                pcm = b''
                while True:
                    line = self.proc.stdout.readline()
                    if not line:
                        raise ConnectionError('irodori-cpu worker exited')
                    message = json.loads(line)
                    if message.get('type') == 'chunk':
                        pcm += base64.b64decode(message['pcm'])
                    elif message.get('type') == 'end':
                        return pcm
                    elif message.get('type') == 'error':
                        raise ValueError(message['error']['message'])
            finally:
                timer.cancel()


def build_server(worker, voices, port, seed=None, codec_decoder=None):
    defaults = {} if seed is None else {'seed': seed}
    if codec_decoder:
        defaults['codec_decoder'] = codec_decoder

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, kind='application/json'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def fail(self, status, message):
            self.reply(status, {'error': {'message': message}})

        def do_GET(self):
            if self.path == '/health':
                self.reply(200, {'status': 'ok'})
            elif self.path == '/v1/models':
                self.reply(200, {'object': 'list', 'data': [{
                    'id': worker.model, 'object': 'model',
                    'speech': {'voices': [{'name': name} for name in voices]}}]})
            else:
                self.fail(404, 'not found')

        def do_POST(self):
            if self.path != '/v1/audio/speech':
                return self.fail(404, 'not found')
            # Requiring JSON keeps web pages from posting here without a preflight.
            if not self.headers.get('Content-Type', '').startswith('application/json'):
                return self.fail(415, 'application/json required')
            try:
                length = int(self.headers['Content-Length'])
                if not 0 < length <= MAX_BODY_BYTES:
                    raise ValueError('request body size is out of range')
                body = json.loads(self.rfile.read(length))
                chunks = split_text(body['input'])
                voice = body.get('voice')
                if not chunks:
                    raise ValueError('input is empty')
                if voice not in voices:
                    raise ValueError(f'unknown voice; registered: {", ".join(voices)}')
                if body.get('response_format', 'wav') != 'wav':
                    raise ValueError('only wav is served')
                options = {**defaults, **{k: body[k] for k in OPTIONS if k in body}}
                started = time.monotonic()
                pcm = b''.join(worker.synthesize(chunk, voice, options) for chunk in chunks)
                elapsed = time.monotonic() - started
                seconds = len(pcm) / 2 / worker.rate
                print(f'synthesized {len(body["input"])} chars in {len(chunks)} chunks: {seconds:.2f} s of audio '
                      f'in {elapsed:.2f} s ({seconds / elapsed if elapsed else 0:.1f}x real time)', flush=True)
            except ConnectionError as error:
                self.fail(500, str(error))
                print(f'{error}; stopping so the service manager restarts it', file=sys.stderr, flush=True)
                os._exit(1)
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                return self.fail(400, str(error))
            out = io.BytesIO()
            with wave.open(out, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(worker.rate)
                wav.writeframes(pcm)
            self.reply(200, out.getvalue(), 'audio/wav')

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--voice', action='append', required=True, metavar='NAME=FILE',
                        help='registered voice file; repeatable, the first one warms the worker up')
    parser.add_argument('--model', default='irodori-tts-v5-mf', help='irodori-cpu model name or .gguf path')
    parser.add_argument('--precision', choices=['f32', 'bf16', 'int8'], default='f32')
    parser.add_argument('--threads', type=int, help='default: irodori-cpu chooses')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--seed', type=int, help='seed for requests that do not give one')
    parser.add_argument('--codec-decoder', help='codec decoder for requests that do not give one; '
                        'the PDD models also hold w768-48k and w384-48k')
    parser.add_argument('--binary', default=os.path.expanduser('~/.local/bin/irodori-cpu'))
    args = parser.parse_args(argv)
    voices = {}
    for item in args.voice:
        name, separator, path = item.partition('=')
        path = os.path.expanduser(path)
        if not separator or not name or not os.path.isfile(path):
            parser.error(f'--voice needs NAME=FILE with an existing file: {item}')
        voices[name] = path
    args.voice = voices
    return args


def worker_command(args):
    command = [args.binary, 'worker', args.model, '--precision', args.precision]
    if args.threads:
        command += ['--threads', str(args.threads)]
    for name, path in args.voice.items():
        command += ['--add-voice', f'{name}={path}']
    return command


def main(argv=None):
    args = parse_args(argv)
    worker = Worker(worker_command(args))
    names = list(args.voice)
    worker.synthesize('起動しました。', names[0], {'codec_decoder': args.codec_decoder} if args.codec_decoder else {})  # warm up before accepting requests
    server = build_server(worker, names, args.port, args.seed, args.codec_decoder)
    print(f'listening on 127.0.0.1:{args.port} ({worker.model}, voices {", ".join(names)}, '
          f'{args.precision})', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
