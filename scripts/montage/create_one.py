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
SEGMENT_SECONDS = 7.5
MIN_VIDEOS = 6
OVERLAY = "A STREAMING WEBSITE WORTH EXPLORING"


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
        sys.exit(f"ÉCHEC : {MIN_VIDEOS} clips vidéo distincts sont requis pour créer 3 montages sans réutiliser les mêmes clips; {len(sources)} trouvé(s).")
    if len(tracks) < 3:
        sys.exit(f"ÉCHEC : 3 pistes audio distinctes sont requises; {len(tracks)} fichier(s) trouvé(s).")

    # Newest clips are prioritized. The six clips are partitioned into three
    # disjoint pairs, so no source clip is reused within this night's exports.
    sources.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    tracks.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    selected_videos = sources[:MIN_VIDEOS]
    selected_tracks = tracks[:3]

    local_videos = []
    for index, item in enumerate(selected_videos, 1):
        ext = pathlib.Path(item["name"]).suffix.lower()
        target = INPUT / f"source_{index}{ext}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if not stream(info, "video"):
            sys.exit(f"ÉCHEC : {item['name']} ne contient pas de flux vidéo.")
        if duration(info) < SEGMENT_SECONDS:
            sys.exit(f"ÉCHEC : {item['name']} dure moins de {SEGMENT_SECONDS} secondes.")
        local_videos.append((target, info, item["name"]))

    local_tracks = []
    for index, item in enumerate(selected_tracks, 1):
        ext = pathlib.Path(item["name"]).suffix.lower()
        target = INPUT / f"music_{index}{ext}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if not stream(info, "audio"):
            sys.exit(f"ÉCHEC : {item['name']} ne contient pas de flux audio.")
        local_tracks.append((target, item["name"]))

    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    day = dt.datetime.now().strftime("%Y%m%d")
    created = []
    for index in range(3):
        pair = local_videos[index * 2:index * 2 + 2]
        music_path, music_name = local_tracks[index]
        offsets = []
        for segment_index, (_, info, original_name) in enumerate(pair):
            max_start = max(0.0, duration(info) - SEGMENT_SECONDS)
            seed = sum((pos + 1) * ord(char) for pos, char in enumerate(original_name))
            offsets.append((seed % 100000) / 100000 * max_start if max_start else 0.0)

        output = OUT / f"classico-{day}-{index + 1}-{uuid.uuid4().hex[:6]}.mp4"
        filters = (
            f"[0:v]trim=start={offsets[0]:.3f}:duration={SEGMENT_SECONDS},setpts=PTS-STARTPTS,"
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v0];"
            f"[1:v]trim=start={offsets[1]:.3f}:duration={SEGMENT_SECONDS},setpts=PTS-STARTPTS,"
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v1];"
            "[v0][v1]concat=n=2:v=1:a=0[base];"
            f"[base]drawtext=fontfile='{font}':text='{OVERLAY}':"
            "fontcolor=white:fontsize=46:borderw=3:bordercolor=black@0.65:"
            "x=(w-text_w)/2:y=h*0.075:box=1:boxcolor=black@0.32:boxborderw=22[v]"
        )
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(pair[0][0]), "-i", str(pair[1][0]),
            "-stream_loop", "-1", "-i", str(music_path),
            "-filter_complex", filters, "-map", "[v]", "-map", "2:a:0",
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
        print(f"SUCCÈS : {output.name} validée ({secs:.2f}s), audio={music_name}, clips={pair[0][2]} + {pair[1][2]}, téléversée dans {remote}")

    if len(created) < 3:
        sys.exit(f"ÉCHEC : seulement {len(created)} montage(s) créé(s); minimum requis : 3.")
    print("SUCCÈS FINAL : 3 montages distincts validés et téléversés. Aucun clip source n'a été réutilisé dans cette série.")


if __name__ == "__main__":
    main()
