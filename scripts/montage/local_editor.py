"""Local edit planning and technical quality checks for Classico; no paid API."""
import json
import re
import subprocess


def _scene_times(path):
    cmd = ["ffmpeg", "-hide_banner", "-i", str(path), "-vf",
           "select='gt(scene,0.20)',showinfo", "-an", "-f", "null", "-"]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return [float(x) for x in re.findall(r"pts_time:([0-9.]+)", result.stderr)]


def _excerpt(clip):
    length = float(clip["duration"])
    shot_len = min(4.8, length)
    if shot_len < 2.0:
        raise RuntimeError("Clip trop court pour un extrait exploitable : " + clip["name"])
    try:
        cuts = _scene_times(clip["path"])
    except (OSError, subprocess.SubprocessError, ValueError):
        cuts = []
    valid = [t for t in cuts if 0.75 < t < length - 0.75]
    if valid:
        cut = valid[len(valid) // 2]
        start = min(max(0.0, cut - shot_len / 2), length - shot_len)
    else:
        start = max(0.0, (length - shot_len) / 2)
    return {"start": round(start, 3), "end": round(start + shot_len, 3)}


def build_edit_plans(clips, history):
    if len(clips) < 5:
        raise RuntimeError("Au moins cinq clips sont nécessaires pour trois montages distincts.")
    try:
        from create_one import select_sequences
    except ModuleNotFoundError:
        from scripts.montage.create_one import select_sequences
    sequences = select_sequences(clips, history, "")
    titles = [
        ("LOOK WHAT'S HERE", "STREAMING FINDS", "gold"),
        ("A WORLD TO EXPLORE", "ON SCREEN", "silver"),
        ("YOUR NEXT DISCOVERY", "STREAMING", "muted_red"),
    ]
    plans = []
    for index, sequence in enumerate(sequences):
        selected = [{"clip_id": clip["id"], **_excerpt(clip)} for clip in sequence]
        line1, line2, accent = titles[index]
        plans.append({"clips": selected, "line1": line1, "line2": line2, "accent": accent})
    signatures = [frozenset(x["clip_id"] for x in p["clips"]) for p in plans]
    if len(set(signatures)) != 3:
        raise RuntimeError("La rotation locale n'a pas produit trois montages distincts.")
    print("LOCAL EDITOR: trois sélections distinctes préparées avec détection de scènes FFmpeg.")
    return plans


def review_render(path, expected_overlay):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True
    )
    info = json.loads(probe.stdout)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    seconds = float(info.get("format", {}).get("duration", 0))
    if not video or not audio or seconds <= 0:
        raise RuntimeError("Contrôle local refusé : flux vidéo/audio absent ou durée invalide.")
    if (video.get("width"), video.get("height")) != (1080, 1920):
        raise RuntimeError("Contrôle local refusé : résolution différente de 1080x1920.")
    if video.get("codec_name") != "h264" or audio.get("codec_name") != "aac":
        raise RuntimeError("Contrôle local refusé : codecs vidéo/audio inattendus.")
    decode = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True, text=True
    )
    if decode.returncode != 0 or decode.stderr.strip():
        raise RuntimeError("Contrôle local refusé : erreur de décodage FFmpeg : " + decode.stderr[:500])
    freeze = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-vf",
         "freezedetect=n=-60dB:d=2.5", "-an", "-f", "null", "-"],
        capture_output=True, text=True
    )
    if "freeze_start" in freeze.stderr:
        raise RuntimeError("Contrôle local refusé : une image semble figée pendant au moins 2,5 secondes.")
    print("LOCAL QA: flux, codecs, résolution, décodage complet et détection de gel validés.")
    return {"pass": True, "duration": seconds}
