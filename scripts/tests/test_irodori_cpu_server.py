import importlib.util, io, json, sys, tempfile, threading, unittest, urllib.error, urllib.request, wave
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'irodori_cpu_server', Path(__file__).parents[1] / 'irodori-cpu-server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

FAKE_WORKER = '''
import base64, json, sys
print(json.dumps({"type": "ready", "model": {"name": "Irodori-TTS-v5-Small-MF", "sample_rate": 48000}}), flush=True)
for line in sys.stdin:
    r = json.loads(line)
    if r["text"] == "boom":
        print(json.dumps({"type": "error", "id": r["id"], "error": {"message": "refused"}}), flush=True)
        continue
    if r.get("codec_decoder"):
        print(json.dumps({"type": "error", "id": r["id"], "error": {"message": "decoder " + r["codec_decoder"]}}), flush=True)
        continue
    print(json.dumps({"type": "chunk", "id": r["id"], "pcm": base64.b64encode(b"\\x01\\x00" * len(r["text"])).decode()}), flush=True)
    print(json.dumps({"type": "end", "id": r["id"]}), flush=True)
'''


class SplitTextTest(unittest.TestCase):
    def test_joins_sentences_up_to_the_limit(self):
        self.assertEqual(server.split_text('あい。うえ。おか。', 6), ['あい。うえ。', 'おか。'])

    def test_splits_a_long_sentence_at_commas_then_by_length(self):
        self.assertEqual(server.split_text('ああ、いいいいい', 4), ['ああ、', 'いいいい', 'い'])

    def test_never_cuts_a_square_bracket_tag(self):
        tag = '[calm, matter-of-fact]'
        chunks = server.split_text('あ' * 10 + tag + 'い' * 30, 24)
        self.assertEqual(sum(tag in chunk for chunk in chunks), 1)
        self.assertEqual(''.join(chunks), 'あ' * 10 + tag + 'い' * 30)

    def test_keeps_a_scope_whole(self):
        text = '<whisper>ひみつ。ないしょ。</whisper>おわり。'
        self.assertEqual(server.split_text(text, 8), ['<whisper>ひみつ。ないしょ。</whisper>', 'おわり。'])

    def test_blank_text_has_no_chunks(self):
        self.assertEqual(server.split_text(' \n '), [])


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = server.Worker([sys.executable, '-c', FAKE_WORKER])
        cls.http = server.build_server(cls.worker, ['B'], 0)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.http.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.worker.proc.stdin.close()
        cls.worker.proc.wait(5)
        cls.worker.proc.stdout.close()

    def post(self, body, kind='application/json'):
        request = urllib.request.Request(self.url + '/v1/audio/speech', json.dumps(body).encode(),
                                         {'Content-Type': kind})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def test_returns_one_wav_for_all_chunks(self):
        text = 'あ' * 100 + '。' + 'い' * 100 + '。'
        status, data = self.post({'input': text, 'voice': 'B', 'response_format': 'wav'})
        self.assertEqual(status, 200)
        with wave.open(io.BytesIO(data)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnframes()), (48000, len(text)))

    def test_rejects_bad_requests_and_stays_up(self):
        self.assertEqual(self.post({'input': 'あ', 'voice': 'X'})[0], 400)
        self.assertEqual(self.post({'input': '', 'voice': 'B'})[0], 400)
        self.assertEqual(self.post({'input': 'boom', 'voice': 'B'})[0], 400)
        self.assertEqual(self.post({'input': 'あ', 'voice': 'B'}, 'text/plain')[0], 415)
        self.assertEqual(self.post({'input': 'あ', 'voice': 'B'})[0], 200)

    def test_lists_registered_voices(self):
        with urllib.request.urlopen(self.url + '/v1/models', timeout=10) as response:
            model = json.load(response)['data'][0]
        self.assertEqual(model['id'], 'Irodori-TTS-v5-Small-MF')
        self.assertEqual(model['speech']['voices'], [{'name': 'B'}])


class ArgumentsTest(unittest.TestCase):
    def test_builds_the_worker_command(self):
        with tempfile.NamedTemporaryFile() as voice:
            args = server.parse_args(['--voice', f'B={voice.name}', '--precision', 'int8', '--threads', '16'])
            command = server.worker_command(args)
        self.assertEqual(command[1:3], ['worker', 'irodori-tts-v5-mf'])
        self.assertIn(f'B={voice.name}', command)
        self.assertEqual(command[command.index('--threads') + 1], '16')


class DefaultsTest(unittest.TestCase):
    def test_passes_codec_decoder_from_flag_and_request(self):
        worker = server.Worker([sys.executable, '-c', FAKE_WORKER])
        http = server.build_server(worker, ['B'], 0, codec_decoder='w768-48k')
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            url = f'http://127.0.0.1:{http.server_address[1]}/v1/audio/speech'
            for body, expected in (({}, 'w768-48k'), ({'codec_decoder': 'w384-48k'}, 'w384-48k')):
                request = urllib.request.Request(url, json.dumps({'input': 'あ', 'voice': 'B', **body}).encode(),
                                                 {'Content-Type': 'application/json'})
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request, timeout=10)
                with caught.exception as error:
                    self.assertIn(f'decoder {expected}', error.read().decode())
        finally:
            http.shutdown()
            http.server_close()
            worker.proc.stdin.close()
            worker.proc.wait(5)
            worker.proc.stdout.close()


if __name__ == '__main__':
    unittest.main()
