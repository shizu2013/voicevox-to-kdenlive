# Kdenlive × VOICEVOX 字幕・音声メーカー

Kdenliveで使う字幕（SRT）とVOICEVOXナレーション（WAV）を、入力した文章からまとめて作るデスクトップツールです。VOICEVOX EngineのローカルHTTP APIを使います。

## できること

- 文章を改行ごとに分け、1行につき字幕を1つ作成
- 字幕ごとに読み方を補正（字幕表示を保ったまま、音声にだけ別の読みを指定）
- 字幕ごとに話者・スタイルを選択
- VOICEVOX Engineから話者・スタイル一覧を取得
- 話速、音高、字幕間の無音時間を指定
- 発話ごとの実際の音声長に合わせてSRTの表示時刻を設定
- 全行を間隔分の無音を挟んで `narration.wav` に連結
- `subtitles.srt`、入力文章の `transcript.txt`、クレジット表記例を出力

## 必要なもの

- Python 3.10以降
- Tkinter（PythonのGUI機能。Linuxでは `python3-tk` パッケージが別途必要な場合があります）
- VOICEVOXまたはVOICEVOX Engineを起動していること

追加のPythonパッケージは使っていません。

## 起動方法

1. VOICEVOXを起動します。
2. `kdenlive_voicevox_captions.py` をPython 3で起動します。

   ```bash
   python3 kdenlive_voicevox_captions.py
   ```

3. 「音声一覧を取得」を押し、「新しい行の既定話者」を選びます。
4. テキスト欄に文章を入力し、「各行を字幕リストに追加」を押します。字幕を切り替えたい場所で改行してください。
5. 下の字幕リストで、必要な行の「読み補正」と「話者 / スタイル」を編集します。読み補正は音声にだけ使い、SRTには字幕欄の文章を出力します。読みをひらがな・カタカナで入れると発音を指定しやすくなります。既定話者は新しく追加する行に適用されます。
6. 話速・音高・字幕間の無音・保存先を設定して、「SRT字幕と音声を生成」を押します。

VOICEVOX EngineのURLを変更している場合は、画面上部のURL欄も合わせて変更してください。既定値は `http://127.0.0.1:50021` です。

## Kdenliveへの読み込み

1. Kdenliveでプロジェクトを開き、生成された `narration.wav` をプロジェクトビンに読み込みます。
2. `narration.wav` を音声トラックの開始位置（通常は00:00:00）に置きます。
3. **Sequence > Subtitles > Import Subtitle File** から `subtitles.srt` を読み込みます。必要なら新しい字幕トラックを作成します。

WAVとSRTは同じ先頭位置を基準に作っています。動画上の別の位置から始めたい場合は、WAVと字幕の両方を同じ時間だけ移動してください。

## 出力先

選択したフォルダー内に、毎回新しい `VOICEVOX_日時` フォルダーを作成します。既存の出力を上書きしません。`transcript.txt` は字幕文、`reading_overrides.txt` は各行の読み補正を保存します。

## 利用上の確認

VOICEVOXのソフトウェア規約に加えて、使用した音声ライブラリやキャラクターごとの利用規約も確認してください。公開時のクレジット表記ルールも確認し、必要なクレジットを動画や概要欄に記載してください。出力フォルダー内の `VOICEVOX_credit.txt` は表記例です。

## 連携方式について

Kdenliveには一般の第三者製プラグインを読み込む仕組みがないため、このツールはKdenliveの横で動く補助アプリとして作っています。Kdenliveが読み込めるSRT字幕とWAV音声を出力します。

文章は画面に設定したVOICEVOX EngineのURLへ送信されます。初期設定ではローカルの `127.0.0.1` に接続します。

## ライセンス

MIT-Licenseです。

## 参考資料

- [Kdenlive: 字幕の読み込み・書き出し](https://docs.kdenlive.org/en/effects_and_filters/subtitles.html)
- [Kdenlive FAQ: サードパーティ製エフェクトのプラグインについて](https://docs.kdenlive.org/en/troubleshooting/faq.html)
- [VOICEVOX Engine: APIと音声合成](https://github.com/VOICEVOX/voicevox_engine)
- [VOICEVOX Q&A: クレジット表記](https://voicevox.hiroshiba.jp/qa/)
