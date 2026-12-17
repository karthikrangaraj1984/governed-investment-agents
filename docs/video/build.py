"""Build the demo video: ElevenLabs voice per scene, scenes fitted to the voice, subtitles.

    python docs/video/build.py              # voiceover (needs ELEVENLABS_API_KEY)
    python docs/video/build.py --preview    # silent cut, subtitles burned in, timed at 150 words a minute

Clips come from record.py (docs/video/clips). Voice audio is cached in docs/video/audio, keyed by
the text and voice, so a rebuild after a script edit only pays for the scenes that changed.
Needs ffmpeg on PATH, or `pip install imageio-ffmpeg`.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from scenes import SCENES  # noqa: E402

CLIPS = HERE / "clips"
AUDIO = HERE / "audio"
OUT = HERE / "out"
W, H, FPS = 1280, 720, 30
TAIL = 0.8            # seconds of picture after the voice ends
MAX_SPEEDUP = 1.5     # a clip longer than its voice plays faster, up to this, so its last action stays in
PREVIEW_WPM = 150
API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128"
DEFAULT_VOICE = "JBFqnCBsd6RMkjVDRZzb"   # "George", a premade ElevenLabs voice; change with --voice
DEFAULT_MODEL = "eleven_multilingual_v2"


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("ffmpeg not found: install it, or `pip install imageio-ffmpeg`")


def run(args, cwd=None):
    subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                   check=True, cwd=cwd)


def duration(path: Path) -> float:
    """Media length in seconds, read from ffmpeg's own report (no ffprobe needed)."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", p.stderr)
    if not m:
        raise RuntimeError(f"cannot read the length of {path}")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


# ---------- voice ----------

def tts(scene, i, voice, model, key):
    """Voice one scene. Returns (mp3 path, per-character timings or None). Cached on text + voice."""
    AUDIO.mkdir(exist_ok=True)
    text = scene["say"]
    tag = hashlib.sha1(f"{voice}|{model}|{text}".encode()).hexdigest()[:10]
    mp3, align = AUDIO / f"{scene['id']}-{tag}.mp3", AUDIO / f"{scene['id']}-{tag}.json"
    if mp3.exists() and align.exists():
        return mp3, json.loads(align.read_text())
    body = {
        "text": text,
        "model_id": model,
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True},
        # neighbouring lines keep the intonation continuous across scenes
        "previous_text": SCENES[i - 1]["say"] if i > 0 else None,
        "next_text": SCENES[i + 1]["say"] if i + 1 < len(SCENES) else None,
    }
    body = {k: v for k, v in body.items() if v is not None}
    req = urllib.request.Request(API.format(voice=voice), data=json.dumps(body).encode(), method="POST",
                                 headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"ElevenLabs refused scene {scene['id']}: HTTP {e.code} {e.read()[:400]!r}")
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    alignment = data.get("alignment") or data.get("normalized_alignment")
    align.write_text(json.dumps(alignment))
    print(f"  voiced {scene['id']} ({len(text.split())} words)")
    return mp3, alignment


# ---------- subtitles ----------

def chunks(text, max_words=10):
    """Subtitle lines: split at sentence ends, then at commas, then every max_words words."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        words = sent.split()
        while len(words) > max_words:
            cut = max_words
            for j in range(max_words, max_words // 2, -1):   # prefer a comma near the end
                if words[j - 1].endswith((",", ";", ":")):
                    cut = j
                    break
            out.append(" ".join(words[:cut]))
            words = words[cut:]
        if words:
            out.append(" ".join(words))
    return out


def cue_times(text, lines, speech_len, alignment):
    """Start and end of each line, from the voice's character timings when we have them."""
    if alignment and alignment.get("characters"):
        chars = "".join(alignment["characters"])
        starts, ends = alignment["character_start_times_seconds"], alignment["character_end_times_seconds"]
        times, pos = [], 0
        for line in lines:
            k = chars.find(line[:12], pos)
            if k < 0:
                times = None
                break
            e = min(k + len(line), len(ends)) - 1
            times.append((starts[k], ends[e]))
            pos = k + len(line)
        if times:
            return times
    total = sum(len(x) for x in lines)
    t, times = 0.0, []
    for line in lines:
        d = speech_len * len(line) / total
        times.append((t, t + d))
        t += d
    return times


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


# ---------- picture ----------

def segment(scene, dur, audio, work: Path, n):
    """One scene as a 1280x720 30 fps clip of exactly `dur` seconds, with its voice (or silence)."""
    out = work / f"{n:02}.mp4"
    png = CLIPS / f"{scene['id']}.png"
    vid = CLIPS / f"{scene['id']}.webm"
    scale = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:white,fps={FPS},format=yuv420p"
    if png.exists():
        vin, vf = ["-loop", "1", "-framerate", FPS, "-i", png], scale
    elif vid.exists():
        lead = float((CLIPS / f"{scene['id']}.lead").read_text()) if (CLIPS / f"{scene['id']}.lead").exists() else 0
        usable = duration(vid) - lead
        speed = min(MAX_SPEEDUP, max(1.0, usable / dur))
        vin = ["-ss", f"{lead:.2f}", "-i", vid]
        # play faster if the clip is long, then hold the last frame if it is short
        vf = f"setpts=PTS/{speed:.4f},{scale},tpad=stop_mode=clone:stop_duration={dur + 1:.2f}"
    else:
        sys.exit(f"no clip for {scene['id']}: run record.py first")
    ain = ["-i", audio] if audio else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    run([*vin, *ain, "-map", "0:v", "-map", "1:a", "-vf", vf, "-af", "apad", "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", FPS,
         "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", out])
    return out


def build(preview: bool, voice: str, model: str, burn: bool, only_audio: bool):
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not preview and not key:
        sys.exit("Set ELEVENLABS_API_KEY (or run with --preview for a silent cut).")
    OUT.mkdir(exist_ok=True)
    work = OUT / ("work-preview" if preview else "work")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()

    plan, t0 = [], 0.0
    for i, s in enumerate(SCENES):
        if preview:
            audio, alignment = None, None
            speech = len(s["say"].split()) * 60 / PREVIEW_WPM
        else:
            audio, alignment = tts(s, i, voice, model, key)
            speech = duration(audio)
        dur = speech + TAIL
        vid = CLIPS / f"{s['id']}.webm"
        if vid.exists():   # leave room for the clip's last action, played up to MAX_SPEEDUP
            lead = float((CLIPS / f"{s['id']}.lead").read_text()) if (CLIPS / f"{s['id']}.lead").exists() else 0
            dur = max(dur, (duration(vid) - lead) / MAX_SPEEDUP)
        lines = chunks(s["say"])
        cues = [(t0 + a + 0.15, t0 + b + 0.15) for a, b in cue_times(s["say"], lines, speech, alignment)]
        plan.append((s, audio, dur, lines, cues))
        t0 += dur
    if only_audio:
        print(f"voiced {len(plan)} scenes, {t0:.0f} s")
        return

    # subtitles for the whole video
    srt, k = [], 1
    for _, _, _, lines, cues in plan:
        for line, (a, b) in zip(lines, cues):
            srt.append(f"{k}\n{srt_time(a)} --> {srt_time(b)}\n{line}\n")
            k += 1
    name = "demo-preview" if preview else "demo"
    (OUT / f"{name}.srt").write_text("\n".join(srt), encoding="utf-8")
    (work / "subs.srt").write_text("\n".join(srt), encoding="utf-8")

    parts = []
    for n, (s, audio, dur, _, _) in enumerate(plan):
        print(f"  scene {s['id']}: {dur:.1f} s")
        parts.append(segment(s, dur, audio, work, n))
    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
    run(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "joined.mp4"], cwd=work)

    final = OUT / f"{name}.mp4"
    if burn or preview:
        style = ("FontName=DejaVu Sans,FontSize=12,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                 "BackColour=&H99000000,BorderStyle=4,Outline=0,Shadow=0,MarginV=22")
        run(["-i", "joined.mp4", "-vf", f"subtitles=subs.srt:force_style='{style}'",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "copy",
             "-movflags", "+faststart", final.name], cwd=work)
        shutil.move(work / final.name, final)
    else:
        run(["-i", "joined.mp4", "-c", "copy", "-movflags", "+faststart", final.name], cwd=work)
        shutil.move(work / final.name, final)
    print(f"wrote {final} ({duration(final):.0f} s) and {final.with_suffix('.srt').name}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preview", action="store_true", help="silent cut with burned subtitles, no ElevenLabs call")
    ap.add_argument("--voice", default=os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--burn-subs", action="store_true", help="burn the subtitles into the voiced video too")
    ap.add_argument("--audio-only", action="store_true", help="voice the scenes and stop (to check cost and sound)")
    a = ap.parse_args(argv)
    build(a.preview, a.voice, a.model, a.burn_subs, a.audio_only)


if __name__ == "__main__":
    main()
