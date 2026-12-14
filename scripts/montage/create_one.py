#!/usr/bin/env python3
"""Create three distinct, multi-clip vertical Classico edits with FFmpeg."""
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
SHOT_SECONDS = 5.0
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
TITLES = [
    ("THE BEST STREAMING", "WEBSITES OF 2026"),
    ("THE BEST MOVIES TO", "WATCH IN 2026"),
    ("THE BEST SERIES TO", "WATCH IN 2026"),
]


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
    sources.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    tracks.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)

    # Download and probe the newest source clips first; use older footage only as a
    # deliberate variation in the third edit.
    usable_sources = []
    for item in sources:
        if len(usable_sources) >= 8:
            break
        target = INPUT / f"source_{len(usable_sources) + 1}{pathlib.Path(item['name']).suffix.lower()}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if stream(info, "video") and duration(info) > 0:
            usable_sources.append({"path": target, "name": item["name"], "duration": duration(info)})
    if len(usable_sources) < 3:
        sys.exit(f"ÉCHEC : seulement {len(usable_sources)} clips vidéo utilisables trouvés; 3 requis.")

    # Pick three different audio tracks, ignoring exact Dropbox duplicates.
    usable_tracks = []
    seen_hashes = set()
    for item in tracks:
        if len(usable_tracks) >= 3:
            break
        content_hash = item.get("content_hash")
        if content_hash and content_hash in seen_hashes:
            continue
        target = INPUT / f"music_{len(usable_tracks) + 1}{pathlib.Path(item['name']).suffix.lower()}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if stream(info, "audio"):
            usable_tracks.append({"path": target, "name": item["name"]})
            if content_hash:
                seen_hashes.add(content_hash)
    if len(usable_tracks) < 3:
        sys.exit(f"ÉCHEC : seulement {len(usable_tracks)} pistes audio distinctes utilisables trouvées; 3 requises.")

    # Each cut has a different sequence. The first two prioritize the six newest
    # clips; the third combines new footage with one older clip when available.
    if len(usable_sources) >= 7:
        sequences = [
            [0, 1, 2],
            [3, 4, 5],
            [0, 3, 6],
        ]
    elif len(usable_sources) >= 6:
        sequences = [
            [0, 1, 2],
            [3, 4, 5],
            [0, 3, 1],
        ]
    else:
        sequences = [
            [0, 1, 2],
            [2, 1, 0],
            [1, 0, 2],
        ]

    day = dt.datetime.now().strftime("%Y%m%d")
    rendered = []
    for index, sequence in enumerate(sequences):
        output = OUT / f"classico-{day}-{index + 1}-{uuid.uuid4().hex[:6]}.mp4"
        inputs = []
        for source_index in sequence:
            inputs += ["-i", str(usable_sources[source_index]["path"])]
        music_index = len(sequence)
        inputs += ["-stream_loop", "-1", "-i", str(usable_tracks[index]["path"])]

        filters = []
        for shot_index, source_index in enumerate(sequence):
            offset = max(0.0, (usable_sources[source_index]["duration"] - SHOT_SECONDS) * 0.35)
            filters.append(
                f"[{shot_index}:v:0]trim=start={offset:.3f}:duration={SHOT_SECONDS},"
                "setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=5,"
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30,format=yuv420p"
                f"[v{shot_index}]"
            )
        joined = "".join(f"[v{i}]" for i in range(len(sequence)))
        title_top, title_bottom = TITLES[index]
        ass_file = OUT / f"title-{index + 1}.ass"
        header = r"{\\an8\\pos(540,175)\\fs30\\b1\\fsp8\\c&H00F4F1E9&\\bord0\\shad2}" + "C L A S S I C O  P R E S E N T S"
        gold_year = r"{\\c&H0068BCE7&}2026"
        if "2026" in title_bottom:
            title_bottom = title_bottom.replace("2026", gold_year)
        main_title = r"{\\an8\\pos(540,300)\\fs78\\b1\\fsp0\\c&H00FFFFFF&\\bord1\\shad4}" + title_top + r"\\N" + title_bottom
        ass_file.write_text(
            "[Script Info]\\n"
            "ScriptType: v4.00+\\n"
            "PlayResX: 1080\\n"
            "PlayResY: 1920\\n"
            "ScaledBorderAndShadow: yes\\n"
            "WrapStyle: 2\\n"
            "[V4+ Styles]\\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\\n"
            "Style: Default,DejaVu Sans,78,&H00FFFFFF,&H000000FF,&H99000000,&H66000000,1,0,0,0,100,100,0,0,1,2,3,8,50,50,0,1\\n"
            "[Events]\\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\\n"
            "Dialogue: 0,0:00:00.00,0:00:15.00,Default,,0,0,0,," + header + "\\n"
            "Dialogue: 1,0:00:00.00,0:00:15.00,Default,,0,0,0,," + main_title + "\\n",
            encoding="utf-8",
        )
        ass_path = ass_file.as_posix()
        filters.append(f"{joined}concat=n={len(sequence)}:v=1:a=0,")
        filters[-1] += (
            "eq=brightness=-0.08:saturation=0.92,"
            f"ass=filename='{ass_path}':fontsdir='/usr/share/fonts/truetype/dejavu'[vout]"
        )
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            *inputs,
            "-filter_complex", ";".join(filters),
            "-map", "[vout]", "-map", f"{music_index}:a:0",
            "-t", str(TARGET_SECONDS),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "192k",
            "-af", "volume=0.85,afade=t=out:st=13.8:d=1.2",
            "-movflags", "+faststart",
            "-metadata", "comment=Classico streaming website montage; multi-clip edit; title at top",
            str(output),
        ])

        result = probe(output)
        secs = duration(result)
        video = stream(result, "video")
        audio = stream(result, "audio")
        if not 10 <= secs <= 20 or not video or not audio:
            sys.exit(f"ÉCHEC validation : {output.name}, durée={secs:.2f}s ou flux manquant.")
        if (int(video.get("width", 0)), int(video.get("height", 0))) != (1080, 1920):
            sys.exit(f"ÉCHEC validation : résolution incorrecte dans {output.name}.")
        if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p" or audio.get("codec_name") != "aac":
            sys.exit(f"ÉCHEC validation : codec ou pixel format incorrect dans {output.name}.")
        run(["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"])
        rendered.append({
            "local": output,
            "remote": f"/Classico/finished video/{output.name}",
            "sources": [usable_sources[i]["name"] for i in sequence],
            "music": usable_tracks[index]["name"],
            "seconds": secs,
        })
        print(f"VALIDÉ : {output.name} | clips={rendered[-1]['sources']} | musique={rendered[-1]['music']}")

    # Upload only after all three exports have passed validation.
    for item in rendered:
        upload(token, item["local"], item["remote"])
        print(f"TÉLÉVERSÉ : {item['remote']} ({item['seconds']:.2f}s)")

    print("SUCCÈS FINAL : trois montages distincts, multi-clips, validés et téléversés dans /Classico/finished video.")
    

if __name__ == "__main__":
    main()
