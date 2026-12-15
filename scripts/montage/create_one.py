#!/usr/bin/env python3
"""Create three distinct, multi-clip vertical Classico edits with FFmpeg."""
import datetime as dt
import json
import pathlib
import subprocess
import sys
import uuid

from PIL import ImageFont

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
TITLE_FONT_SIZE = 72
TITLE_GAP = 18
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
    # Avoid duplicate batches when a prior run has already uploaded today's three cuts.
    today_prefix = f"classico-{dt.datetime.now().strftime('%Y%m%d')}-"
    now_utc = dt.datetime.now(dt.timezone.utc)
    recent_exports = [
        e for e in list_folder(token, "/Classico/finished video")
        if e.get(".tag") == "file"
        and e.get("name", "").startswith(today_prefix)
        and e.get("server_modified")
        and (now_utc - dt.datetime.fromisoformat(e["server_modified"].replace("Z", "+00:00"))).total_seconds() < 1200
    ]
    if len(recent_exports) >= 3:
        print(f"IGNORÉ : {len(recent_exports)} exports Classico récents existent déjà dans Dropbox; aucun doublon créé.")
        return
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
        if stream(info, "video") and duration(info) >= 0.05:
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
        segment_lengths = []
        for source_index in sequence:
            inputs += ["-i", str(usable_sources[source_index]["path"])]
        music_index = len(sequence)
        inputs += ["-stream_loop", "-1", "-i", str(usable_tracks[index]["path"])]

        filters = []
        for shot_index, source_index in enumerate(sequence):
            source_duration = usable_sources[source_index]["duration"]
            offset = max(0.0, (source_duration - SHOT_SECONDS) * 0.35)
            shot_duration = min(SHOT_SECONDS, source_duration - offset)
            if shot_duration <= 0.05:
                sys.exit(f"ÉCHEC : durée exploitable trop courte pour {usable_sources[source_index]['name']}.")
            segment_lengths.append(shot_duration)
            filters.append(
                f"[{shot_index}:v:0]trim=start={offset:.3f}:duration={shot_duration:.3f},"
                "setpts=PTS-STARTPTS,"
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30,format=yuv420p"
                f"[v{shot_index}]"
            )
        total_seconds = sum(segment_lengths)
        if total_seconds <= 0.05:
            sys.exit("ÉCHEC : durée totale des clips insuffisante.")
        joined = "".join(f"[v{i}]" for i in range(len(sequence)))
        title_top, title_bottom = TITLES[index]
        title_prefix = title_bottom.rsplit(" 2026", 1)[0]
        title_font = ImageFont.truetype(FONT, TITLE_FONT_SIZE)
        prefix_width = title_font.getlength(title_prefix)
        year_width = title_font.getlength("2026")
        full_line_width = prefix_width + TITLE_GAP + year_width
        phrase_x = (1080 - full_line_width) / 2
        year_x = phrase_x + prefix_width + TITLE_GAP
        filters.append(f"{joined}concat=n={len(sequence)}:v=1:a=0,")
        filters[-1] += (
            "eq=brightness=-0.08:saturation=0.92,"
            f"drawtext=fontfile='{FONT}':text='C L A S S I C O  P R E S E N T S':"
            "fontcolor=0xF4F1E9:fontsize=28:borderw=0:"
            "shadowcolor=black@0.72:shadowx=1:shadowy=2:"
            "x=(w-text_w)/2:y=165,"
            f"drawtext=fontfile='{FONT}':text='{title_top}':"
            "fontcolor=white:fontsize=72:borderw=0:"
            "shadowcolor=black@0.78:shadowx=2:shadowy=3:"
            "x=(w-text_w)/2:y=245,"
            f"drawtext=fontfile='{FONT}':text='{title_prefix}':"
            f"fontcolor=white:fontsize={TITLE_FONT_SIZE}:borderw=0:"
            "shadowcolor=black@0.78:shadowx=2:shadowy=3:"
            f"x={phrase_x:.2f}:y=335,"
            f"drawtext=fontfile='{FONT}':text='2026':"
            f"fontcolor=0xE7BC68:fontsize={TITLE_FONT_SIZE}:borderw=0:"
            "shadowcolor=black@0.78:shadowx=2:shadowy=3:"
            f"x={year_x:.2f}:y=335[vout]"
        )
        fade_duration = min(1.2, total_seconds)
        fade_start = max(0.0, total_seconds - fade_duration)
        filters.append(
            f"[{music_index}:a:0]atrim=duration={total_seconds:.3f},"
            "asetpts=PTS-STARTPTS,volume=0.85,"
            f"afade=t=out:st={fade_start:.3f}:d={fade_duration:.3f}[aout]"
        )
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            *inputs,
            "-filter_complex", ";".join(filters),
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            "-metadata", "comment=Classico streaming website montage; multi-clip edit; title at top",
            str(output),
        ])

        result = probe(output)
        secs = duration(result)
        video = stream(result, "video")
        audio = stream(result, "audio")
        if not 1 <= secs <= TARGET_SECONDS + 0.5 or not video or not audio:
            sys.exit(f"ÉCHEC validation : {output.name}, durée={secs:.2f}s (attendu <= {TARGET_SECONDS:.1f}s) ou flux manquant.")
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
