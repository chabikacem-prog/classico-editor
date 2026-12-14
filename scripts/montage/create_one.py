#!/usr/bin/env python3
"""Build three distinct vertical Classico edits and upload only validated exports."""
import datetime as dt
import json
import pathlib
import subprocess
import sys
import uuid

ROOT = pathlib.Path.cwd()
sys.path.insert(0, str(ROOT / "scripts"))
WORK = ROOT / "work"
OUT = WORK / "output"
INPUT = WORK / "input"
OUT.mkdir(parents=True, exist_ok=True)
INPUT.mkdir(parents=True, exist_ok=True)

VIDEO_EXTS = {".mov", ".mp4", ".m4v"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".mp4", ".mov"}
TARGET_SECONDS = 15.0
MIN_VIDEOS = 3
OVERLAY = "Your streaming website"


def run(cmd):
    subprocess.run(cmd, check=True)


def probe(path):
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        text=True,
    )
    return json.loads(raw)


def duration(info):
    return float(info["format"]["duration"])


def stream(info, kind):
    return next((s for s in info.get("streams", []) if s.get("codec_type") == kind), None)


def main():
    from lib.dropbox_client import access_token, list_folder, download, upload

    token = access_token()
    sources = [
        e for e in list_folder(token, "/Classico/vidéo")
        if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in VIDEO_EXTS
    ]
    tracks = [
        e for e in list_folder(token, "/Classico/musique")
        if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in AUDIO_EXTS
    ]
    if len(sources) < MIN_VIDEOS:
        sys.exit(f"ÉCHEC : au moins {MIN_VIDEOS} clips vidéo sont requis pour créer 3 montages; {len(sources)} trouvé(s).")

    sources.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    tracks.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    selected_videos = sources[:3]

    local_videos = []
    for index, item in enumerate(selected_videos, 1):
        ext = pathlib.Path(item["name"]).suffix.lower()
        target = INPUT / f"source_{index}{ext}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if not stream(info, "video"):
            sys.exit(f"ÉCHEC : {item['name']} ne contient pas de flux vidéo.")
        local_videos.append((target, item["name"], duration(info)))

    local_tracks = []
    for item in tracks:
        if len(local_tracks) == 3:
            break
        ext = pathlib.Path(item["name"]).suffix.lower()
        target = INPUT / f"music_{len(local_tracks) + 1}{ext}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if stream(info, "audio"):
            local_tracks.append((target, item["name"]))
    if len(local_tracks) < 3:
        sys.exit(f"ÉCHEC : seulement {len(local_tracks)} pistes avec audio utilisables trouvées; 3 requises.")

    font = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
    day = dt.datetime.now().strftime("%Y%m%d")
    created = []
    for index, (video_path, video_name, source_duration) in enumerate(local_videos):
        music_path, music_name = local_tracks[index]
        output = OUT / f"classico-{day}-{index + 1}-{uuid.uuid4().hex[:6]}.mp4"
        filters = (
            f"[0:v]trim=duration={TARGET_SECONDS},setpts=PTS-STARTPTS,"
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "setsar=1,fps=30,format=yuv420p,"
            f"drawtext=fontfile='{font}':text='{OVERLAY}':"
            "fontcolor=white:fontsize=40:borderw=1:bordercolor=black@0.25:"
            "shadowcolor=black@0.65:shadowx=2:shadowy=2:"
            "x=(w-text_w)/2:y=h*0.07:fix_bounds=1[v]"
        )
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-i", str(video_path),
            "-stream_loop", "-1", "-i", str(music_path),
            "-filter_complex", filters, "-map", "[v]", "-map", "1:a:0",
            "-t", str(TARGET_SECONDS), "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k",
            "-af", "afade=t=out:st=13.8:d=1.2", "-movflags", "+faststart",
            "-metadata", "comment=Classico streaming website montage; text overlay at top",
            str(output),
        ])

        result = probe(output)
        secs = duration(result)
        video = stream(result, "video")
        audio = stream(result, "audio")
        if not 10 <= secs <= 20:
            sys.exit(f"ÉCHEC validation : {output.name}, durée {secs:.2f}s hors plage 10–20s.")
        if not video or not audio:
            sys.exit(f"ÉCHEC validation : flux vidéo ou audio manquant dans {output.name}.")
        if (int(video.get("width", 0)), int(video.get("height", 0))) != (1080, 1920):
            sys.exit(f"ÉCHEC validation : résolution incorrecte dans {output.name}.")
        if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p":
            sys.exit(f"ÉCHEC validation : encodage vidéo incorrect dans {output.name}.")
        if audio.get("codec_name") != "aac":
            sys.exit(f"ÉCHEC validation : encodage audio incorrect dans {output.name}.")
        run(["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"])
        remote = f"/Classico/finished video/{output.name}"
        upload(token, output, remote)
        created.append(remote)
        print(
            f"SUCCÈS : {output.name} validée ({secs:.2f}s), source={video_name} "
            f"({source_duration:.2f}s; répétée si nécessaire), audio={music_name}, téléversée dans {remote}"
        )

    if len(created) != 3:
        sys.exit(f"ÉCHEC : seulement {len(created)} montage(s) créé(s); 3 requis.")
    print("SUCCÈS FINAL : 3 montages validés et téléversés. Chaque vidéo peut utiliser un seul clip source.")


if __name__ == "__main__":
    main()
