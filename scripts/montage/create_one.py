#!/usr/bin/env python3
"""Build one vertical Classico montage and upload it only after validation."""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import uuid

ROOT = pathlib.Path.cwd()
WORK = ROOT / "work"
OUT = WORK / "output"
INPUT = WORK / "input"
OUT.mkdir(parents=True, exist_ok=True)
INPUT.mkdir(parents=True, exist_ok=True)

def run(cmd):
    subprocess.run(cmd, check=True)

def probe(path):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path)
    ], text=True)
    return json.loads(raw)

def duration(info):
    return float(info["format"]["duration"])

def main():
    from scripts.lib.dropbox_client import access_token, list_folder, download, upload
    token = access_token()
    sources = [e for e in list_folder(token, "/Classico/vidéo")
               if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in {".mov", ".mp4", ".m4v"}]
    tracks = [e for e in list_folder(token, "/Classico/musique")
              if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in {".mp3", ".m4a", ".aac", ".wav"}]
    if len(sources) < 2:
        sys.exit("ÉCHEC : il faut au moins deux clips vidéo dans /Classico/vidéo.")
    if not tracks:
        sys.exit("ÉCHEC : aucune piste audio compatible dans /Classico/musique.")

    # Prefer the two most recently modified source clips; use the MP3 soundtrack.
    sources.sort(key=lambda e: e.get("client_modified", ""), reverse=True)
    music = sorted(tracks, key=lambda e: e.get("client_modified", ""), reverse=True)[0]
    selected = sources[:2]
    local_videos = []
    for index, item in enumerate(selected, 1):
        target = INPUT / f"source_{index}{pathlib.Path(item['name']).suffix.lower()}"
        download(token, item["path_lower"], target)
        local_videos.append(target)
    music_path = INPUT / "music" + pathlib.Path(music["name"]).suffix.lower()
    download(token, music["path_lower"], music_path)

    infos = [probe(p) for p in local_videos]
    for p, info in zip(local_videos, infos):
        if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
            sys.exit(f"ÉCHEC : {p.name} ne contient pas de flux vidéo.")
    if not any(s.get("codec_type") == "audio" for s in probe(music_path).get("streams", [])):
        sys.exit("ÉCHEC : le fichier musical ne contient pas de flux audio.")

    # Use a different, safe in-point each day when the source is longer than the segment.
    segment = 7.5
    today = dt.datetime.now().timetuple().tm_yday
    offsets = []
    for i, info in enumerate(infos):
        dur = duration(info)
        if dur > segment + 1:
            max_start = max(0.0, dur - segment - 0.25)
            offsets.append((today * (i + 3) * 1.37) % max_start if max_start else 0.0)
        else:
            offsets.append(0.0)

    output = OUT / f"classico-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.mp4"
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    # Normalize each source, concatenate, then burn in two distinct text cards.
    filters = (
        f"[0:v]trim=start={offsets[0]:.3f}:duration={segment},setpts=PTS-STARTPTS,"
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "setsar=1,fps=30,format=yuv420p[v0];"
        f"[1:v]trim=start={offsets[1]:.3f}:duration={segment},setpts=PTS-STARTPTS,"
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "setsar=1,fps=30,format=yuv420p[v1];"
        "[v0][v1]concat=n=2:v=1:a=0[base];"
        f"[base]drawtext=fontfile='{font}':text='L\'HISTOIRE CONTINUE':"
        "fontcolor=white:fontsize=66:borderw=3:bordercolor=black@0.65:"
        "x=(w-text_w)/2:y=h*0.72:box=1:boxcolor=black@0.28:boxborderw=24:"
        "enable='between(t,0,7.5)',"
        f"drawtext=fontfile='{font}':text='CHAQUE DETAIL COMPTE':"
        "fontcolor=white:fontsize=60:borderw=3:bordercolor=black@0.65:"
        "x=(w-text_w)/2:y=h*0.72:box=1:boxcolor=black@0.28:boxborderw=24:"
        "enable='between(t,7.5,15)'[v]"
    )
    run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{offsets[0]:.3f}", "-i", str(local_videos[0]),
        "-ss", f"{offsets[1]:.3f}", "-i", str(local_videos[1]),
        "-stream_loop", "-1", "-i", str(music_path),
        "-filter_complex", filters, "-map", "[v]", "-map", "2:a:0",
        "-t", "15", "-c:v", "libx264", "-preset", "medium", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        "-metadata", "comment=Classico montage; burned-in text overlay",
        str(output)
    ])

    # Strict pre-upload checks: duration, video/audio streams, dimensions, codecs, pixel format, decode.
    result = probe(output)
    secs = duration(result)
    streams = result.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not (10 <= secs <= 20):
        sys.exit(f"ÉCHEC validation : durée {secs:.2f}s hors plage 10–20s.")
    if not video or not audio:
        sys.exit("ÉCHEC validation : flux vidéo ou audio manquant.")
    if (int(video.get("width", 0)), int(video.get("height", 0))) != (1080, 1920):
        sys.exit("ÉCHEC validation : résolution incorrecte.")
    if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p":
        sys.exit("ÉCHEC validation : encodage vidéo incorrect.")
    if audio.get("codec_name") != "aac":
        sys.exit("ÉCHEC validation : encodage audio incorrect.")
    run(["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"])

    remote = f"/Classico/finished video/{output.name}"
    upload(token, output, remote)
    print(f"SUCCÈS : montage validé ({secs:.2f}s) et téléversé dans {remote}")

if __name__ == "__main__":
    main()
