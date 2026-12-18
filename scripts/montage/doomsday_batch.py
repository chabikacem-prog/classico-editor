#!/usr/bin/env python3
"""Temporary Doomsday Classico batch: 20 distinct vertical edits on Dec 17 and 18, 2026."""
import datetime as dt
import itertools
import json
import pathlib
import random
import subprocess
import sys
from zoneinfo import ZoneInfo

from PIL import ImageFont

ROOT = pathlib.Path.cwd()
WORK = ROOT / "work"
INPUT = WORK / "input"
OUTPUT = WORK / "output"
INPUT.mkdir(parents=True, exist_ok=True)
OUTPUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(ROOT / "scripts"))
from lib.dropbox_client import access_token, api, download, list_folder, upload
from montage.create_one import probe, duration, stream, run
from montage.local_editor import _scene_times, review_render

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SHOT_SECONDS = 4.6
COUNT = 20
ROOT_FOLDER = "/Classico/doom"

CLIP_NAMES = [
    "Vidéo 2026-12-17 22 28 09.mov",
    "Vidéo 2026-12-17 22 28 24.mov",
    "Vidéo 2026-12-17 22 28 49.mov",
    "Vidéo 2026-12-17 22 30 23.mov",
]
TRACK_NAMES = [
    "Vidéo 2026-12-17 22 32 35.mp4",
    "Vidéo 2026-12-17 22 32 35 (1).mp4",
    "Vidéo 2026-12-17 22 32 35 (2).mp4",
    "Vidéo 2026-12-17 22 32 35 (3).mp4",
]

COPY = [
    "LOOKING WHERE TO WATCH",
    "WHERE TO WATCH",
    "WANT TO WATCH",
    "SEARCHING WHERE TO WATCH",
    "LOOKING FOR",
]
ACCENTS = ["0xE7BC68", "0xD6DCE5", "0xB96B68", "0xE7BC68"]


def ensure_folder(token, path):
    parent = str(pathlib.PurePosixPath(path).parent)
    name = pathlib.PurePosixPath(path).name
    existing = list_folder(token, parent)
    if any(e.get(".tag") == "folder" and e.get("name") == name for e in existing):
        return
    try:
        api(token, "files/create_folder_v2", {"path": path, "autorename": False})
        print(f"DOSSIER CRÉÉ : {path}")
    except SystemExit as exc:
        # A concurrent run may have created the folder between listing and creation.
        fresh = list_folder(token, parent)
        if not any(e.get(".tag") == "folder" and e.get("name") == name for e in fresh):
            raise exc


def choose_start(path, clip_duration, variant):
    shot = min(SHOT_SECONDS, clip_duration - 0.15)
    if shot < 2.5:
        raise RuntimeError(f"Clip trop court pour un extrait propre : {path.name} ({clip_duration:.2f}s)")
    max_start = max(0.0, clip_duration - shot)
    try:
        cuts = [t for t in _scene_times(path) if 0.4 < t < clip_duration - 0.4]
    except Exception:
        cuts = []
    if cuts:
        candidates = [min(max(0.0, c - shot * 0.45), max_start) for c in cuts]
        # Choose different scene regions across the 20 outputs.
        start = candidates[(variant * 7 + len(candidates) // 2) % len(candidates)]
    else:
        fractions = [0.08, 0.22, 0.38, 0.54, 0.70, 0.84]
        start = max_start * fractions[variant % len(fractions)]
    return round(start, 3), round(shot, 3)


def main():
    local_now = dt.datetime.now(ZoneInfo("America/Toronto"))
    day = local_now.strftime("%Y-%m-%d")
    if day not in {"2026-12-17", "2026-12-18"}:
        print(f"IGNORÉ : édition Doomsday temporaire inactive le {day}.")
        return

    token = access_token()
    clips_listing = list_folder(token, "/Classico/vidéo")
    tracks_listing = list_folder(token, "/Classico/musique")
    clips_by_name = {e.get("name"): e for e in clips_listing if e.get(".tag") == "file"}
    tracks_by_name = {e.get("name"): e for e in tracks_listing if e.get(".tag") == "file"}

    missing_clips = [n for n in CLIP_NAMES if n not in clips_by_name]
    missing_tracks = [n for n in TRACK_NAMES if n not in tracks_by_name]
    if missing_clips or missing_tracks:
        raise RuntimeError(
            "Sélection Doomsday incomplète. Clips manquants: "
            + repr(missing_clips) + " ; musiques manquantes: " + repr(missing_tracks)
        )

    usable_clips = []
    for i, name in enumerate(CLIP_NAMES, 1):
        entry = clips_by_name[name]
        local = INPUT / f"doomsday_clip_{i}.mov"
        download(token, entry["path_lower"], local)
        info = probe(local)
        if not stream(info, "video"):
            raise RuntimeError(f"Aucun flux vidéo dans {name}")
        secs = duration(info)
        if secs < 2.65:
            raise RuntimeError(f"Clip trop court : {name} ({secs:.2f}s)")
        usable_clips.append({"name": name, "path": local, "duration": secs})

    usable_tracks = []
    for i, name in enumerate(TRACK_NAMES, 1):
        entry = tracks_by_name[name]
        local = INPUT / f"doomsday_music_{i}.mp4"
        download(token, entry["path_lower"], local)
        if not stream(probe(local), "audio"):
            raise RuntimeError(f"Aucun flux audio dans {name}")
        usable_tracks.append({"name": name, "path": local})

    date_folder = f"{ROOT_FOLDER}/{day}"
    ensure_folder(token, date_folder)
    already = list_folder(token, date_folder)
    completed = {
        e.get("name") for e in already
        if e.get(".tag") == "file" and e.get("name", "").lower().endswith(".mp4")
    }
    permutations = list(itertools.permutations(range(len(usable_clips)), 3))
    # A fixed but varied order gives 20 genuinely different clip sequences.
    sequences = [permutations[i] for i in range(COUNT)]
    font = ImageFont.truetype(FONT, 58)

    for index, sequence in enumerate(sequences, 1):
        filename = f"Doomsday {index}.mp4"
        if filename in completed:
            print(f"DÉJÀ PRÉSENT : {date_folder}/{filename}")
            continue

        text1 = COPY[(index - 1) % len(COPY)]
        if font.getlength(text1) > 990:
            raise RuntimeError(f"Texte trop large pour le format vertical : {text1}")

        inputs = []
        filters = []
        lengths = []
        for shot_index, clip_index in enumerate(sequence):
            clip = usable_clips[clip_index]
            start, shot = choose_start(clip["path"], clip["duration"], index + shot_index * 3)
            inputs += ["-i", str(clip["path"])]
            lengths.append(shot)
            filters.append(
                f"[{shot_index}:v:0]trim=start={start:.3f}:duration={shot:.3f},"
                "setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30,format=yuv420p[v"
                + str(shot_index) + "]"
            )

        music_index = len(sequence)
        track = usable_tracks[(index - 1) % len(usable_tracks)]
        inputs += ["-stream_loop", "-1", "-i", str(track["path"])]
        total = sum(lengths)
        joined = "".join(f"[v{i}]" for i in range(len(sequence)))
        x1 = "(w-text_w)/2"
        x2 = "(w-text_w)/2"
        filters.append(
            f"{joined}concat=n=3:v=1:a=0,eq=brightness=-0.06:saturation=0.94,"
            f"drawtext=fontfile='{FONT}':text='C L A S S I C O  P R E S E N T S':"
            "fontcolor=0xF4F1E9:fontsize=27:shadowcolor=black@0.72:shadowx=1:shadowy=2:"
            "x=(w-text_w)/2:y=160,"
            f"drawtext=fontfile='{FONT}':text='{text1}':fontcolor=white:fontsize=54:"
            f"shadowcolor=black@0.82:shadowx=2:shadowy=3:x={x1}:y=245,"
            f"drawtext=fontfile='{FONT}':text='DOOMSDAY':fontcolor=0x39C65A:fontsize=64:"
            f"shadowcolor=black@0.82:shadowx=2:shadowy=3:x=(w-text_w)/2:y=315,"
            f"drawtext=fontfile='{FONT}':text='FOR FREE?':fontcolor=0x39C65A:fontsize=58:"
            f"shadowcolor=black@0.82:shadowx=2:shadowy=3:x=(w-text_w)/2:y=390[vout]"
        )
        fade = min(1.0, total)
        filters.append(
            f"[{music_index}:a:0]atrim=duration={total:.3f},asetpts=PTS-STARTPTS,"
            f"volume=0.82,afade=t=out:st={max(0.0, total-fade):.3f}:d={fade:.3f}[aout]"
        )

        output = OUTPUT / f"doomsday-{day}-{index:02d}.mp4"
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
            "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-metadata", "comment=Classico Doomsday special edit", str(output)
        ])

        info = probe(output)
        secs = duration(info)
        video, audio = stream(info, "video"), stream(info, "audio")
        if not video or not audio or not 1 <= secs <= 15.0:
            raise RuntimeError(f"Validation durée/flux refusée : {filename} ({secs:.2f}s)")
        if (int(video.get("width", 0)), int(video.get("height", 0))) != (1080, 1920):
            raise RuntimeError(f"Résolution incorrecte : {filename}")
        if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p" or audio.get("codec_name") != "aac":
            raise RuntimeError(f"Codec incorrect : {filename}")
        review_render(output, f"{text1} / DOOMSDAY / FOR FREE? / CLASSICO PRESENTS")
        remote = f"{date_folder}/{filename}"
        upload(token, output, remote)
        print(
            f"PUBLIÉ DANS DROPBOX : {remote} | "
            f"clips={[usable_clips[i]['name'] for i in sequence]} | "
            f"musique={track['name']} | durée={secs:.2f}s"
        )

    print(f"TERMINÉ : {COUNT} versions Doomsday vérifiées pour le {day}.")


if __name__ == "__main__":
    main()
