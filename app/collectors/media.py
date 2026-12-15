"""Processamento local de mídias enviadas (vídeos e imagens).

Vídeo: duração (ffprobe) + frames-chave (ffmpeg), com ênfase nos 3 primeiros
segundos (gancho). Áudio: transcrição local se `faster-whisper` estiver instalado;
caso contrário o sistema avisa que o áudio NÃO foi analisado e pede a transcrição.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def probe_duration(path: Path) -> float | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60)
        return float(json.loads(out.stdout)["format"]["duration"])
    except Exception:
        return None


def extract_frames(path: Path, out_dir: Path, max_frames: int = 10) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = probe_duration(path) or 0
    marks = [0.2, 1.0, 2.0, 3.0]
    if dur > 4:
        rest = max_frames - len(marks)
        marks += [round(4 + (dur - 4.5) * i / max(rest - 1, 1), 1) for i in range(rest)]
    marks = sorted({m for m in marks if m < max(dur, 0.3)})
    frames = []
    for i, t in enumerate(marks):
        f = out_dir / f"frame_{i:02d}_{t:.1f}s.jpg"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                            "-vf", "scale='min(768,iw)':-2", "-q:v", "4", str(f)], capture_output=True, timeout=120)
        if r.returncode == 0 and f.exists():
            frames.append({"t": t, "path": str(f)})
    return frames


def transcribe(path: Path) -> tuple[str | None, str]:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception:
        return None, ("Áudio não analisado: transcrição automática indisponível "
                      "(instale `faster-whisper` para ativar) — cole a transcrição manualmente se quiser incluí-la.")
    try:
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segs, _ = model.transcribe(str(path), language="pt")
        return " ".join(f"[{s.start:.0f}s] {s.text.strip()}" for s in segs), "Transcrição local (faster-whisper)."
    except Exception as e:  # pragma: no cover
        return None, f"Falha na transcrição: {e}"


def process_video(path: Path, out_dir: Path) -> dict:
    if not ffmpeg_available():
        return {"error": "ffmpeg não instalado: não foi possível extrair frames do vídeo."}
    dur = probe_duration(path)
    frames = extract_frames(path, out_dir)
    transcript, t_note = transcribe(path)
    return {"duration_s": dur, "frames": frames, "transcript": transcript, "transcript_note": t_note}
