---
type: guide
title: "Irodori v5の本文内タグ制御"
description: "頻出の話し方・イベントタグと7種類の範囲タグの使い分け。"
status: active
---

# Irodori v5の本文内タグ制御

**v5では絵文字が制御トークンにならない。** v4/v4.1には [絵文字対応表](emoji-controls.md) を使う。v5は公式Python版の `audition --text` / `--texts` や公式サーバーの `input` にタグを書き、通常の表示文には入れない。GGUF名でv5を識別できても、speech.cpp側のタグ処理に対応した証拠にはならない。

タグなしだと、Style captionで感情を指定しても平坦な読みになりやすい。表現が欲しいときは**文頭にトーンタグを1つ**置く。ニュートラルな読みなら無タグでもよい。話し方が変わる場所や音が必要な場所にだけタグを足し、詰め込みすぎない。

## 自由形式タグ: 話し方と、その場の音

`[calm, matter-of-fact]` のように、英小文字で短い説明を書く。複数の説明は1組の角括弧内でカンマ区切りにする。話し方のタグは後に続く台詞に効く。`[pause]` や `[soft breathy giggle]` は、その音や間が生じる位置 (文中・文末も可) に置く。次は公式の頻度tier 1〜2からの選択例で、固定語彙ではない。

| 用途 | 頻出の説明 |
| --- | --- |
| 話し方・声の出し方 | `matter-of-fact`, `conversational`, `breathy`, `breathless`, `hesitant`, `hushed`, `strained`, `trembling`, `firm`, `clear`, `quiet` |
| 感情・態度 | `calm`, `warm`, `reassuring`, `cheerful`, `upbeat`, `playful`, `teasing`, `amused`, `shy`, `flustered`, `alarmed`, `tense`, `angry`, `annoyed`, `sad`, `weary`, `serious`, `solemn`, `sarcastic`, `gentle`, `reflective` |
| ナレーション | `calm narrative tone`, `measured narration`, `reflective narration` |
| テンポ | `deliberate`, `measured`, `drawn-out`, `slow`, `fast`, `rapid`, `rushed`, `urgent` |
| 息・息をのむ音・ため息 | `audible breath`, `sharp inhale`, `soft breath`, `soft exhale`, `soft inhalation`, `gasp`, `sharp gasp`, `breathy sigh`, `soft breathy sigh`, `soft sigh` |
| 笑い・泣き声 | `breathy chuckle`, `laughing`, `soft breathy chuckle`, `soft breathy giggle`, `sobbing` |
| 間 | `brief pause`, `short pause`, `pause`, `long pause` |

## 範囲タグ: どの言葉に効かせるか

| タグ | 使い分け |
| --- | --- |
| `<whisper>…</whisper>` | フレーズや一文をささやく |
| `<emphasis>…</emphasis>` | 一語や短いフレーズを際立たせるためのタグ。試聴では聞き取れる変化がないことが多く、頼らない |
| `<soft>…</soft>` | 一文や発話全体を静かに優しく話す。ささやきとは別 |
| `<fast>…</fast>` | 節や一文を速く読む |
| `<slow>…</slow>` | 発話をゆっくり読む、短い語句を引き伸ばす |
| `<stress>…</stress>` | 一語に強くアクセントを置く。学習例が少なく不安定 |
| `<forceful>…</forceful>` | 節や一文の声を大きくする。力強さより音量が上がるだけなので、叫ぶ・呼びかける場面に限る |

**開いたタグは必ず閉じる。** 入れ子は内側から閉じる。閉じ忘れると残りの本文にも効く。`fast` / `slow` は自動長さ予測にも効く。自由形式タグと併用する場合も、必要なものだけを足す。

```text
[calm, matter-of-fact]手続きは以上です。[brief pause]ご不明な点は、いつでも聞いてください。
[playful, teasing]実はね、<whisper>まだ誰にも言ってない</whisper>んだ。[soft breathy giggle]
[serious]大切なのは、順番です。
```

Style captionは発話全体の話し方、Voice captionは参照なしで話者を作る指定。タグは本文内の局所指示に使う。RFモデルは `cfg_scale_tag` でタグの強さを調整できる。MeanFlowは推論時CFGを使わない。試聴・設定は [workflow.md](workflow.md) を参照。

一次資料: [公式推論ガイド (2cb61fb)](https://github.com/Aratako/Irodori-TTS/blob/2cb61fb/docs/inference.md)、[頻出タグCSV (2cb61fb)](https://github.com/Aratako/Irodori-TTS/blob/2cb61fb/docs/tags.csv)、[v5-Smallモデルカード](https://huggingface.co/Aratako/Irodori-TTS-v5-Small)。
