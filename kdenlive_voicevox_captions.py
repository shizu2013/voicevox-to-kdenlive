#!/usr/bin/env python3
"""Generate timed SRT subtitles and a matching VOICEVOX narration WAV."""

from __future__ import annotations

import io
import json
import math
import threading
import urllib.error
import urllib.parse
import urllib.request
import wave
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = "Kdenlive × VOICEVOX 字幕・音声メーカー"
DEFAULT_API = "http://127.0.0.1:50021"


def http_json(url: str, method: str = "GET", payload: bytes | None = None, timeout: int = 30):
    request = urllib.request.Request(
        url,
        data=payload,
        method=method,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"VOICEVOX Engine エラー ({exc.code}): {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "VOICEVOX Engine に接続できません。VOICEVOXを起動し、API URLを確認してください。\n"
            f"詳細: {exc.reason}"
        ) from exc
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("VOICEVOX Engine からJSONを読み取れませんでした。") from exc


def api_get_voices(base_url: str):
    return http_json(f"{base_url.rstrip('/')}/speakers", timeout=20)


def api_synthesize(base_url: str, text: str, speaker_id: int, speed: float, pitch: float) -> bytes:
    query = urllib.parse.urlencode({"text": text, "speaker": speaker_id})
    audio_query = http_json(
        f"{base_url.rstrip('/')}/audio_query?{query}", method="POST", payload=b"{}", timeout=60
    )
    audio_query["speedScale"] = speed
    audio_query["pitchScale"] = pitch
    payload = json.dumps(audio_query, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/synthesis?speaker={speaker_id}",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"音声合成エラー ({exc.code}): {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"音声合成中に接続が切れました: {exc.reason}") from exc
    return result


def read_pcm_wav(data: bytes):
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            params = source.getparams()
            frames = source.readframes(source.getnframes())
    except (wave.Error, EOFError) as exc:
        raise RuntimeError("VOICEVOXからWAV形式の音声を取得できませんでした。") from exc
    if params.comptype != "NONE":
        raise RuntimeError("VOICEVOXの音声が非圧縮PCM WAVではありません。")
    if params.nframes == 0 or params.framerate <= 0:
        raise RuntimeError("VOICEVOXから空の音声が返されました。")
    return params, frames


def srt_timestamp(milliseconds: int) -> str:
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def create_outputs(
    lines: list[dict], base_url: str, speed: float, pitch: float,
    gap_seconds: float, parent_folder: Path,
):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_folder = parent_folder / f"VOICEVOX_{stamp}"
    suffix = 2
    while output_folder.exists():
        output_folder = parent_folder / f"VOICEVOX_{stamp}_{suffix}"
        suffix += 1

    segments: list[tuple[dict, object, bytes]] = []
    common_params = None
    for index, line in enumerate(lines, 1):
        speech_text = line["reading"].strip() or line["subtitle"].strip()
        wav_data = api_synthesize(base_url, speech_text, line["speaker_id"], speed, pitch)
        params, pcm = read_pcm_wav(wav_data)
        comparable = (params.nchannels, params.sampwidth, params.framerate, params.comptype)
        if common_params is None:
            common_params = params
        elif comparable != (common_params.nchannels, common_params.sampwidth,
                            common_params.framerate, common_params.comptype):
            raise RuntimeError("合成した音声の形式が途中で変わったため、1本に連結できません。")
        segments.append((line, params, pcm))
        app_status = f"音声を生成中… {index}/{len(lines)} 行"
        app_root.after(0, lambda status=app_status: app_status_var.set(status))

    if common_params is None:
        raise RuntimeError("読み上げる文章がありません。")

    frame_rate = common_params.framerate
    bytes_per_frame = common_params.nchannels * common_params.sampwidth
    gap_frames = int(round(gap_seconds * frame_rate))
    silence = b"\x00" * (gap_frames * bytes_per_frame)
    all_pcm = bytearray()
    entries = []
    current_frame = 0
    for index, (line, params, pcm) in enumerate(segments):
        start_frame = current_frame
        frame_count = len(pcm) // bytes_per_frame
        end_frame = start_frame + frame_count
        start_ms = int(round(start_frame * 1000 / frame_rate))
        end_ms = int(round(end_frame * 1000 / frame_rate))
        entries.append((index + 1, start_ms, end_ms, line["subtitle"]))
        all_pcm.extend(pcm)
        current_frame = end_frame
        if index != len(segments) - 1:
            all_pcm.extend(silence)
            current_frame += gap_frames

    output_folder.mkdir(parents=True, exist_ok=False)
    wav_path = output_folder / "narration.wav"
    with wave.open(str(wav_path), "wb") as target:
        target.setnchannels(common_params.nchannels)
        target.setsampwidth(common_params.sampwidth)
        target.setframerate(frame_rate)
        target.writeframes(all_pcm)

    srt_blocks = []
    for number, start_ms, end_ms, line in entries:
        srt_blocks.append(
            f"{number}\n{srt_timestamp(start_ms)} --> {srt_timestamp(end_ms)}\n{line}\n"
        )
    (output_folder / "subtitles.srt").write_text("\n".join(srt_blocks), encoding="utf-8-sig")
    (output_folder / "transcript.txt").write_text(
        "\n".join(line["subtitle"] for line in lines) + "\n", encoding="utf-8"
    )
    (output_folder / "reading_overrides.txt").write_text(
        "\n".join(line["reading"] for line in lines) + "\n", encoding="utf-8"
    )
    credit_lines = []
    for line in lines:
        label = line["speaker_label"]
        if label not in credit_lines:
            credit_lines.append(label)
    (output_folder / "VOICEVOX_credit.txt").write_text(
        "クレジット表記例:\n"
        + "\n".join(f"VOICEVOX: {label}" for label in credit_lines)
        + "\n"
        "公開前にVOICEVOX本体および使用した音声ライブラリ／キャラクターの利用規約を確認してください。\n",
        encoding="utf-8",
    )
    return output_folder


class CaptionMaker(tk.Tk):
    def __init__(self):
        global app_status_var
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1060x850")
        self.minsize(820, 650)
        self.voices: dict[str, int] = {}
        self.voice_by_id: dict[int, str] = {}
        self.line_rows = []
        app_status_var = tk.StringVar(master=self, value="VOICEVOX Engineを起動してから話者一覧を取得してください")
        self._build_ui()

    def _build_ui(self):
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(7, weight=1)

        ttk.Label(outer, text="Kdenlive × VOICEVOX 字幕・音声メーカー",
                  font=("TkDefaultFont", 16, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(outer, text="字幕ごとに読みと話者を調整し、タイミング付きSRTと連結WAVを作成します。"
                  ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 12))

        ttk.Label(outer, text="VOICEVOX Engine URL").grid(row=2, column=0, sticky="nw", padx=(0, 8))
        self.api_var = tk.StringVar(value=DEFAULT_API)
        ttk.Entry(outer, textvariable=self.api_var).grid(row=2, column=1, sticky="ew")
        ttk.Button(outer, text="音声一覧を取得", command=self.load_voices).grid(row=2, column=2, padx=(8, 0))

        voice_row = ttk.Frame(outer)
        voice_row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 4))
        ttk.Label(voice_row, text="新しい行の既定話者").pack(side="left")
        self.voice_var = tk.StringVar()
        self.voice_combo = ttk.Combobox(voice_row, textvariable=self.voice_var, state="readonly", width=38)
        self.voice_combo.pack(side="left", padx=(8, 10))
        self.voice_combo.bind("<<ComboboxSelected>>", self._voice_selected)
        ttk.Label(voice_row, text="話者ID").pack(side="left")
        self.speaker_id_var = tk.StringVar(value="1")
        ttk.Entry(voice_row, textvariable=self.speaker_id_var, width=8).pack(side="left", padx=(6, 0))

        paste_frame = ttk.LabelFrame(outer, text="字幕テキストをまとめて入力", padding=7)
        paste_frame.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(8, 5))
        paste_frame.columnconfigure(0, weight=1)
        self.text_box = tk.Text(paste_frame, wrap="word", height=4, undo=True)
        self.text_box.grid(row=0, column=0, sticky="ew")
        paste_buttons = ttk.Frame(paste_frame)
        paste_buttons.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        ttk.Button(paste_buttons, text="各行を字幕リストに追加", command=self.add_pasted_lines).pack(fill="x", pady=(0, 5))
        ttk.Button(paste_buttons, text="空の字幕行を追加", command=lambda: self.add_line()).pack(fill="x")
        ttk.Label(paste_frame, text="空行は無視されます。追加後、下の各行で読み補正と話者を設定できます。"
                  ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(outer, text="字幕ごとの設定（読み欄は空欄なら字幕と同じ文章を読みます）",
                  font=("TkDefaultFont", 10, "bold")).grid(row=5, column=0, columnspan=3, sticky="w", pady=(7, 3))
        header = ttk.Frame(outer)
        header.grid(row=6, column=0, columnspan=3, sticky="ew")
        header.columnconfigure(1, weight=3)
        header.columnconfigure(2, weight=2)
        header.columnconfigure(3, weight=2)
        ttk.Label(header, text="#", width=4).grid(row=0, column=0, sticky="w")
        ttk.Label(header, text="字幕（画面に表示）").grid(row=0, column=1, sticky="w", padx=(0, 6))
        ttk.Label(header, text="読み補正（音声のみ・かな推奨）").grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Label(header, text="話者 / スタイル（行ごとに変更）").grid(row=0, column=3, sticky="w", padx=(0, 6))
        ttk.Label(header, text="").grid(row=0, column=4, sticky="w")

        list_frame = ttk.Frame(outer)
        list_frame.grid(row=7, column=0, columnspan=3, sticky="nsew", pady=(2, 8))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.rows_canvas = tk.Canvas(list_frame, height=230, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.rows_canvas.yview)
        self.rows_canvas.configure(yscrollcommand=scrollbar.set)
        self.rows_canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.rows_inner = ttk.Frame(self.rows_canvas)
        self.rows_window = self.rows_canvas.create_window((0, 0), window=self.rows_inner, anchor="nw")
        self.rows_inner.columnconfigure(1, weight=3)
        self.rows_inner.columnconfigure(2, weight=2)
        self.rows_inner.columnconfigure(3, weight=2)
        self.rows_inner.bind("<Configure>", self._rows_changed)
        self.rows_canvas.bind("<Configure>", self._canvas_resized)

        options = ttk.LabelFrame(outer, text="音声と字幕の設定", padding=8)
        options.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(3, 8))
        for col in (1, 3, 5):
            options.columnconfigure(col, weight=1)
        ttk.Label(options, text="話速").grid(row=0, column=0, sticky="w")
        self.speed_var = tk.StringVar(value="1.0")
        ttk.Entry(options, textvariable=self.speed_var, width=10).grid(row=0, column=1, sticky="w", padx=(5, 14))
        ttk.Label(options, text="音高").grid(row=0, column=2, sticky="w")
        self.pitch_var = tk.StringVar(value="0.0")
        ttk.Entry(options, textvariable=self.pitch_var, width=10).grid(row=0, column=3, sticky="w", padx=(5, 14))
        ttk.Label(options, text="字幕間の無音 (秒)").grid(row=0, column=4, sticky="w")
        self.gap_var = tk.StringVar(value="0.25")
        ttk.Entry(options, textvariable=self.gap_var, width=10).grid(row=0, column=5, sticky="w", padx=(5, 0))

        folder_row = ttk.Frame(outer)
        folder_row.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(2, 8))
        ttk.Label(folder_row, text="保存先").pack(side="left")
        videos_folder = Path.home() / "Videos"
        default_folder = videos_folder if videos_folder.is_dir() else Path.home()
        self.folder_var = tk.StringVar(value=str(default_folder))
        ttk.Entry(folder_row, textvariable=self.folder_var).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(folder_row, text="選択…", command=self.choose_folder).pack(side="right")

        bottom = ttk.Frame(outer)
        bottom.grid(row=10, column=0, columnspan=3, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        ttk.Label(bottom, textvariable=app_status_var).grid(row=0, column=0, sticky="w")
        self.generate_button = ttk.Button(bottom, text="SRT字幕と音声を生成", command=self.generate)
        self.generate_button.grid(row=0, column=1, sticky="e")

    def _rows_changed(self, _event=None):
        self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all"))

    def _canvas_resized(self, event):
        self.rows_canvas.itemconfigure(self.rows_window, width=event.width)

    def _default_voice(self):
        try:
            speaker_id = int(self.speaker_id_var.get().strip())
        except ValueError:
            speaker_id = 1
        label = self.voice_by_id.get(speaker_id, str(speaker_id))
        return speaker_id, label

    def add_pasted_lines(self):
        lines = [line.strip() for line in self.text_box.get("1.0", "end-1c").splitlines() if line.strip()]
        if not lines:
            messagebox.showinfo(APP_TITLE, "字幕にする文章を入力してください。")
            return
        for line in lines:
            self.add_line(line)
        self.text_box.delete("1.0", "end")
        app_status_var.set(f"{len(lines)} 行を字幕リストに追加しました。各行の読みと話者を編集できます")

    def add_line(self, subtitle="", reading="", speaker_id=None, speaker_label=None):
        if speaker_id is None:
            speaker_id, default_label = self._default_voice()
            speaker_label = speaker_label or default_label
        elif speaker_label is None:
            speaker_label = self.voice_by_id.get(speaker_id, str(speaker_id))
        row_number = len(self.line_rows) + 1
        number_label = ttk.Label(self.rows_inner, text=str(row_number), width=4)
        subtitle_var = tk.StringVar(value=subtitle)
        reading_var = tk.StringVar(value=reading)
        voice_var = tk.StringVar(value=speaker_label)
        subtitle_entry = ttk.Entry(self.rows_inner, textvariable=subtitle_var)
        reading_entry = ttk.Entry(self.rows_inner, textvariable=reading_var)
        voice_combo = ttk.Combobox(
            self.rows_inner,
            textvariable=voice_var,
            values=list(self.voices) if self.voices else [str(speaker_id)],
            state="readonly" if self.voices else "normal",
        )
        remove_button = ttk.Button(self.rows_inner, text="削除")
        row = {
            "number": number_label,
            "subtitle_var": subtitle_var,
            "reading_var": reading_var,
            "voice_var": voice_var,
            "subtitle_entry": subtitle_entry,
            "reading_entry": reading_entry,
            "voice_combo": voice_combo,
            "remove_button": remove_button,
        }
        remove_button.configure(command=lambda target=row: self.remove_line(target))
        self.line_rows.append(row)
        self._grid_line(row, row_number - 1)
        self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all"))
        self.rows_canvas.yview_moveto(1.0)

    def _grid_line(self, row, grid_row):
        row["number"].configure(text=str(grid_row + 1))
        row["number"].grid(row=grid_row, column=0, sticky="w", pady=2)
        row["subtitle_entry"].grid(row=grid_row, column=1, sticky="ew", padx=(0, 6), pady=2)
        row["reading_entry"].grid(row=grid_row, column=2, sticky="ew", padx=(0, 6), pady=2)
        row["voice_combo"].grid(row=grid_row, column=3, sticky="ew", padx=(0, 6), pady=2)
        row["remove_button"].grid(row=grid_row, column=4, sticky="w", pady=2)

    def remove_line(self, target):
        self.line_rows.remove(target)
        for key in ("number", "subtitle_entry", "reading_entry", "voice_combo", "remove_button"):
            target[key].destroy()
        for index, row in enumerate(self.line_rows):
            self._grid_line(row, index)
        self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all"))

    def choose_folder(self):
        chosen = filedialog.askdirectory(initialdir=self.folder_var.get() or str(Path.home()))
        if chosen:
            self.folder_var.set(chosen)

    def load_voices(self):
        self._set_busy(True, "VOICEVOX Engine の話者一覧を取得中…")
        threading.Thread(target=self._load_voices_worker, daemon=True).start()

    def _load_voices_worker(self):
        try:
            voices = api_get_voices(self.api_var.get().strip())
            entries = []
            mapping = {}
            for character in voices:
                character_name = character.get("name", "話者")
                for style in character.get("styles", []):
                    label = f"{character_name} / {style.get('name', 'ノーマル')} (ID: {style['id']})"
                    entries.append(label)
                    mapping[label] = int(style["id"])
            self.after(0, lambda: self._voices_loaded(entries, mapping))
        except Exception as exc:  # Surface network/engine errors in the UI.
            self.after(0, lambda error=str(exc): self._show_error(error))

    def _voices_loaded(self, entries, mapping):
        self.voices = mapping
        self.voice_by_id = {speaker_id: label for label, speaker_id in mapping.items()}
        self.voice_combo["values"] = entries
        if entries:
            current_id = self.speaker_id_var.get().strip()
            current_label = self.voice_by_id.get(int(current_id)) if current_id.isdigit() else None
            if current_label:
                self.voice_var.set(current_label)
            else:
                self.voice_combo.current(0)
            self._voice_selected()
            for row in self.line_rows:
                current = row["voice_var"].get().strip()
                current_id = self.voices.get(current)
                if current_id is None and current.isdigit():
                    current_id = int(current)
                label = self.voice_by_id.get(current_id, current)
                row["voice_var"].set(label)
                if label in self.voices:
                    row["voice_combo"]["values"] = entries
                    row["voice_combo"].configure(state="readonly")
                else:
                    row["voice_combo"]["values"] = entries
                    row["voice_combo"].configure(state="normal")
            self._set_busy(False, f"話者 {len(entries)} 種を読み込みました")
        else:
            self._set_busy(False, "話者が見つかりませんでした")

    def _voice_selected(self, _event=None):
        label = self.voice_var.get()
        if label in self.voices:
            self.speaker_id_var.set(str(self.voices[label]))

    def generate(self):
        lines = []
        try:
            for row in self.line_rows:
                subtitle = row["subtitle_var"].get().strip()
                reading = row["reading_var"].get().strip()
                voice = row["voice_var"].get().strip()
                if not subtitle and not reading:
                    continue
                if not subtitle:
                    raise RuntimeError("読み補正だけが入力されている行があります。字幕文も入力してください。")
                speaker_id = self.voices.get(voice)
                if speaker_id is None:
                    speaker_id = int(voice)
                    if speaker_id < 0:
                        raise ValueError
                    speaker_label = f"話者ID {speaker_id}"
                else:
                    speaker_label = voice.split(" / ", 1)[0].split(" (ID:", 1)[0]
                lines.append({
                    "subtitle": subtitle,
                    "reading": reading,
                    "speaker_id": speaker_id,
                    "speaker_label": speaker_label,
                })
        except ValueError:
            messagebox.showerror(APP_TITLE, "話者欄に有効な話者を選ぶか、話者IDを数字で入力してください。")
            return
        except RuntimeError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        if not lines:
            messagebox.showerror(APP_TITLE, "字幕行を追加してください。")
            return
        try:
            speed = float(self.speed_var.get())
            pitch = float(self.pitch_var.get())
            gap = float(self.gap_var.get())
            if (not math.isfinite(speed) or speed <= 0
                    or not math.isfinite(pitch) or not math.isfinite(gap) or gap < 0):
                raise ValueError
            folder = Path(self.folder_var.get()).expanduser()
            if not folder.is_dir():
                raise RuntimeError("保存先フォルダーがありません。別の保存先を選んでください。")
        except ValueError:
            messagebox.showerror(APP_TITLE, "話速・音高・字幕間隔を数値で入力してください。話速は0より大きく、間隔は0以上にします。")
            return
        except RuntimeError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        self._set_busy(True, f"音声を生成中… 0/{len(lines)} 行")
        thread = threading.Thread(
            target=self._generate_worker,
            args=(lines, self.api_var.get().strip(), speed, pitch, gap, folder),
            daemon=True,
        )
        thread.start()

    def _generate_worker(self, *args):
        try:
            output_folder = create_outputs(*args)
            self.after(0, lambda: self._generation_done(output_folder))
        except Exception as exc:  # Show errors raised by the local engine or file system.
            self.after(0, lambda error=str(exc): self._show_error(error))

    def _generation_done(self, output_folder: Path):
        self._set_busy(False, f"生成完了: {output_folder}")
        messagebox.showinfo(
            APP_TITLE,
            "字幕と音声を生成しました。\n\n"
            f"保存先: {output_folder}\n\n"
            "Kdenliveで narration.wav をタイムラインの先頭に置き、"
            "Sequence > Subtitles > Import Subtitle File から subtitles.srt を読み込んでください。",
        )

    def _show_error(self, error: str):
        self._set_busy(False, "エラーが発生しました")
        messagebox.showerror(APP_TITLE, error)

    def _set_busy(self, busy: bool, status: str):
        app_status_var.set(status)
        self.generate_button.configure(state="disabled" if busy else "normal")


app_root = None
app_status_var = None


def main():
    global app_root, app_status_var
    app_root = CaptionMaker()
    app_root.mainloop()


if __name__ == "__main__":
    main()
