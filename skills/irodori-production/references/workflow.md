# Irodori制作コマンド

以下の `irodori` は `python3 <plugin-root>/scripts/irodori-workflow.py` または `sbv2-bridge irodori` の略。利用者向けの手操作手順ではなく、agentが実行する入口。

## 声素材の取り込み

```bash
irodori create --name sample --source /audio/selected --caption "自然で聞き取りやすい声" --json
```

`--source` は繰り返せる。ディレクトリは現存する音声を再帰取得する。原本に手を加えず、管理領域の `voices/<name>/ref_*.wav` へコピー/変換する。既定storeは `~/.openclaw/state/style-bert-vits2-bridge/irodori`、`--store` で変更可能。

基盤は既定 `Aratako/Irodori-TTS-v4.1-Small`。`--hf-checkpoint <id>` または `--checkpoint <local model.safetensors>` で明示できる。取り込み時にはダウンロードもGPU処理もしない。推論時は指定モデルが未取得なら公式runtimeがモデルを取得する。

出力の `profilePath` を後続へ渡す。原本の隣の同名 `.txt` があれば学習用台本として保存する。既存の選別manifestがある場合はファイルの現存/hashを確認し、含まれる正確な台本をtraining用JSONLへ転記する。

## 同じ声で話し方だけ調整

```bash
irodori tune --profile /state/voices/sample/profile.json --name sample-bright --tone bright
irodori audition --profile /state/voices/sample/profile.json --candidate /state/voices/sample-bright/profile.json --irodori-root /src/Irodori-TTS --plan
irodori audition --profile /state/voices/sample/profile.json --candidate /state/voices/sample-bright/profile.json --irodori-root /src/Irodori-TTS
```

`--caption <文章>` と `--speed <0.25..4>` も使える。caption明示とtoneを併用するとcaptionを優先する。元profileは変更されない。試聴は既定3短文、必要なら `--texts <UTF-8 file>` (1行1文) または `--text <1文>`。A/Bは同じseed (既定42)、参照/基盤/学習済み資産を固定する。既存ディレクトリへ上書きせず、新しいjob folderへ1文ずつ保存する。

`audition.json` に各ファイルの台本、profile、seed、seconds、SHA256がある。runtimeのstdout/stderrは `job.log`。CLIプロセスが成功でもWAVが無ければfailed。試聴判断は自動採用しない。

## 素材から話者を学習する

Speaker Inversionは基盤重みを固定し、声の同一性を表す小さいトークンを学習する。LoRAは基盤へ適用する差分を学習する。どちらも単独で動く新しい基盤モデルではない。

学習にはローカルの基盤checkpointが必要。profileがHF指定なら、同じモデルの取得済みsnapshotを調べて `--checkpoint` に指定する。別の基盤で学習したembedding/LoRAは使わない。任意のcheckpointへ自動的に置き換えない。

Hugging Faceキャッシュは `snapshots/<revision>/model.safetensors` を指定し、`resolve` / `realpath` で拡張子のない `blobs/<hash>` に置き換えない。公式runtimeは拡張子で形式を判別し、snapshot隣接のtokenizerも参照する。hash検証はリンク先の内容に対して行える。

台本の追加形式:

```jsonl
{"audio":"/absolute/original/clip01.wav","text":"音声で実際に話している内容。"}
{"audio":"/absolute/original/clip02.wav","text":"次の発話。"}
```

`audio` は原本または取り込み済みWAVの絶対パス。重複キーは拒否する。台本なしで学習へ進まない。`--asr-url http://127.0.0.1:<port>` を指定した場合だけ、欠けた台本をローカルの `/v1/audio/transcriptions` から作る。speech.cppならASRモデルがロード済みである必要がある。TTSだけのサーバーへ送ってもASRは動かない。

```bash
irodori train --profile /state/voices/sample/profile.json --checkpoint /models/model.safetensors --transcripts /audio/texts.jsonl --method speaker-inversion --irodori-root /src/Irodori-TTS --plan
irodori train --profile /state/voices/sample/profile.json --checkpoint /models/model.safetensors --transcripts /audio/texts.jsonl --method speaker-inversion --irodori-root /src/Irodori-TTS
```

`--method lora` でLoRA。`--steps` は既定300、`--batch-size` は1。小さな試験の開始値であり、品質が仕上がる学習回数を意味しない。短いrunに長い公式warmupを当てないようconstant schedulerを使い、validation splitとW&Bを無効化している。OOMならGPUを使う既存処理を調べる。他の音声サービスを勝手に止めない。

実行順:

1. 台本と元音声のhash、30s超clip、checkpoint、出力先を検証。
2. `source.jsonl` を作り、公式 `prepare_manifest.py --dataset json --data-files ...` によりローカル素材をlatent化。データの外部uploadはしない。
3. 準備行数とlatentの存在を全件確認。公式prepareがclipを黙ってskipした場合は学習せず停止。
4. 公式 `train.py` を実行し、最終embeddingまたはLoRAの存在を確認。
5. 新しい `profile.json` に基盤hashと成果物を保存し、`job.json` に終了状態を残す。

`job.json` は完了/失敗時のreceipt、実行中は `plan.json` と `job.log` を使う。wrapperの途中resume/cancel APIはない。失敗出力を消して同じ場所へ再実行せず、新しいjob folderを使う。学習済みprofileへの追加学習/optimizer resumeは未実装で、新規runは元のreference profileから始める。

### 進捗観測と安全な中断

`train` と `audition` は子プロセスのstdout/stderrを `job.log` に保存し、各コマンドの観測を `progress/prepare.json`、`progress/train.json`（試聴はサンプルごとのJSON）へ定期的に保存する。`observedProgress` はログに現れた `step/total` の観測値、`savedSteps` / `savedArtifacts` は出力先に実際に見つかったcheckpointファイル名・サイズの証拠であり、完成度や重みの有限性を保証しない。ログ停止後も保存済みcheckpointとreceiptを残す。`executionEnvironment` は実際の子プロセスへ渡す環境のうち、HFのoffline指定3項目、OMP/MKL/OpenBLASのスレッド数、`PYTHONUNBUFFERED`だけを記録する。未設定はnull。環境全体やAPI tokenは記録せず、offlineやスレッド数を勝手に変更する機能でもない。

GPU処理の停止原因は未確定で、観測を追加しただけで元の学習・推論停止が解消したとは扱わない。通常は遅いGPU処理を誤って殺さないよう、stall監視は無効（`--stall-timeout 0`）である。必要な診断時だけ秒数を指定する。子プロセスから出力もcheckpoint更新も指定時間なければwrapperがそのrunを失敗扱いにし、Linux/WSLではwrapperが起動した専用プロセスグループだけをSIGTERM（猶予後SIGKILL）で停止する。Windowsでは直接の子プロセスのみが停止対象で、子孫全体の停止は保証しない。出力が続くGPU停滞はこの無出力timeoutでは検出しない。中断後は同じ出力先を再利用せず、receiptの `savedSteps` と `progress/*.json` を確認してから新しいjob folderで再実行する。

学習後は返却された `profilePath` を `audition` に使う。話者埋め込みには `--ref-embed`、LoRAには `--lora-adapter` を自動的に渡す。

## 試聴メモとAPI設定案

```bash
irodori note --manifest /state/jobs/audition/audition.json --sample A_01 --decision hold --message "語尾が少し沈む"
irodori export --profile /state/jobs/training/profile.json --base-url http://127.0.0.1:8088
```

上のnoteの `--manifest` には実際の `audition.json` のパスを1引数で渡す。noteは原receiptを変更せず、`*-note-<id>.json` を返す。続けて記録する場合は返却された最新manifestを使う。`adopt` も試聴上の採用記録であり、本番TTS切替は行わない。

`export` が返す `config` は `tts.providers.irodori` 向け。`ref_wavs` / `ref_embed` / `lora_adapter` はAPIサーバー側のファイルパス。公式 [Irodori-TTS-Server](https://github.com/Aratako/Irodori-TTS-Server) を同じ基盤checkpointで起動する必要がある。Gradio本体をこのAPIサーバーと混同しない。

## v5-Smallで制作する

v5対応のソースとPython環境を別に用意し、`audition` / `train` の `--irodori-root` でそちらを指定する。v4の既存checkoutや本番サーバーを切り替える必要はない。

```bash
irodori create --version 5 --name clone --source /audio/selected --style-caption "明瞭で落ち着いた話し方"
irodori create --version 5 --name design --no-ref --voice-caption "落ち着いた低めの女性の声" --style-caption "親しみやすい話し方"
irodori tune --profile /state/voices/design/profile.json --name design-bright --tone bright
irodori audition --profile /state/voices/design/profile.json --candidate /state/voices/design-bright/profile.json --irodori-root /src/Irodori-TTS-v5 --text "[warm, conversational]おかえり。" --plan
```

`create --version 5` の基盤は既定 `Aratako/Irodori-TTS-v5-Small`。新しいv5 profileは版を保存するため、以後の `tune` / `audition` / `train` / `export` は `--version` を省略できる。従来profileは既定v4のまま。版未記録で基盤がv5の既存profileを明示的に `--version 5` で使うと、旧 `caption` をStyle captionとして扱う。基盤checkpointそのものは置き換えない。

- **話者 / Voice caption**: 誰が話すか。 `create --no-ref` で参照なしのprofileを作り、`--voice-caption` で話者を設計する。参照WAV・話者埋め込みとVoice captionは併用できない。`--no-ref` でVoice captionを省略すると話者を指定しない。
- **話し方 / Style caption**: どう話すか。参照の有無を問わない。`--tone` はv5ではStyle captionだけを編集する。`audition` / `export` のcaptionやCFG指定はその実行だけの上書きで、profileを変更しない。声を固定して比較するときはVoice captionとそのCFGを揃える。
- **タグ**: 話し方の変化や笑い・間は [v5タグ](v5-tag-controls.md) を台本へ入れる。
- **CFG**: `--cfg-scale-tag` / `--cfg-scale-voice` / `--cfg-scale-style` はRF版の各条件の効き。0以上の有限値を指定し、省略すればruntime既定。MeanFlow版は推論時CFGを無視する。

### 続きから生成する

```bash
irodori audition --profile /state/voices/design/profile.json --irodori-root /src/Irodori-TTS-v5 \
  --original-text "[calm]この前の話、覚えてる？" --continuation-wav /audio/prefix.wav \
  --text "[reflective]あれから、少し考えたんだ。" --plan
```

既存音声の正確な台本を `--original-text` に入れ、`--continuation-wav` または `--continuation-latent` (上流形式の `.pt`) の片方を指定する。新しい部分だけを `--text` に渡す。Continuationは話者参照とは別条件なので、WAV参照やVoice captionと併用できる。接続部に必要な句読点を台本に含める。v5-Smallでは前後で60秒の窓を共有し、収まらないと古い前置音声が切られる。出力は続きだけ。

`export` でも同じContinuationオプションを受け付ける。v5の設定案は `irodoriApiVersion: 5` と `irodori.voice_caption` / `style_caption` 等を出力する。参照・継続入力の絶対パスはサーバーでも読める必要がある。継続入力を含む設定は毎回同じprefixを使うので、固定のprefixが必要な用途に限る。サーバーはContinuationリクエストを分割しない。設定案は自動適用しない。

### v5の学習

`train --version 5 --method speaker-inversion|lora` は、公式 [v5学習ガイド (2cb61fb)](https://github.com/Aratako/Irodori-TTS/blob/2cb61fb/docs/training.md) の `train_v5_small_speaker_inversion.yaml` / `train_v5_small_lora.yaml` を使う。台本のある参照profileとローカルの **未量子化 v5-Small RF** 基盤checkpointを用意する。Voice Design profileは学習素材を持たないので使えない。Style captionがあればmanifestの話し方の列へ渡し、参照話者にVoice captionは付けない。

- 上流の `--init-checkpoint` はMeanFlow、量子化済み、v4.1を両レシピの基盤として受け付けない。Speaker Inversion / LoRAの起動時に上流がcheckpointの中身を検証する。wrapperの `--plan` は重みの互換性までは検査しない。
- Speaker Inversionは同一話者の素材だけを使い、`checkpoint_final.speaker.safetensors` を同じ基盤に `--ref-embed` で適用する。LoRAは `checkpoint_final/` のPEFT adapterを `--lora-adapter` で適用する。どちらも自動採用や継続学習はしない。
- CLI引数、manifest列と成果物の受け渡しはテスト済み。v5の実モデルでのGPU学習・試聴品質は未検証。

サーバー指定は [公式サーバーREADME (a469e35)](https://github.com/Aratako/Irodori-TTS-Server/blob/a469e35/README.md) を参照。
