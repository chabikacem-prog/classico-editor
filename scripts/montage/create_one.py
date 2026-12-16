#!/usr/bin/env python3
"""Create three distinct Classico edits, with persistent clip rotation and optional Gemini vision."""
import base64
import datetime as dt
import json
import os
import pathlib
import random
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

from PIL import ImageFont
try:
    from gemini_editor import build_edit_plans, review_render
except ModuleNotFoundError:
    from scripts.montage.gemini_editor import build_edit_plans, review_render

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
HISTORY_PATH = "/Classico/.classico_history.json"
GEMINI_MODEL = "gemini-2.5-flash"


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


def load_history(token, list_folder, download):
    entries = list_folder(token, "/Classico")
    state_file = next((e for e in entries if e.get(".tag") == "file" and e.get("path_lower") == HISTORY_PATH.lower()), None)
    if not state_file:
        return {"clips": {}, "last_batch": []}
    path = INPUT / "history.json"
    try:
        download(token, state_file["path_lower"], path)
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state.get("clips"), dict):
            raise ValueError("historique invalide")
        return state
    except Exception as exc:
        print(f"AVERTISSEMENT : historique illisible, démarrage avec un historique vide ({exc}).")
        return {"clips": {}, "last_batch": []}


def frame_for(path, seconds, dest):
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{seconds:.3f}",
         "-i", str(path), "-frames:v", "1", "-vf", "scale=768:-2", "-q:v", "4", str(dest)])
    return dest


def vision_analysis(sequence):
    """Create a grounded overlay from representative frames across all three selected clips."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    frames, parts = [], []
    try:
        for item in sequence:
            frame = INPUT / f"vision_{uuid.uuid4().hex[:8]}.jpg"
            frame_for(item["path"], min(max(item["duration"] * 0.5, 0.1), max(item["duration"] - 0.1, 0.1)), frame)
            frames.append(frame)
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(frame.read_bytes()).decode("ascii")}})
        prompt = (
            "These are representative frames from three clips that will appear together in one short streaming-site montage. "
            "Describe only what is genuinely visible across the frames. Return JSON only with keys: category (2-4 factual words), "
            "line1 (max 24 chars), line2 (max 24 chars), accent (gold, silver, or muted_red). "
            "Write restrained editorial English; no superlatives, no unsupported claims, no year, no claim about free access. "
            "The title must fit the combined visual subject, not just one frame."
        )
        payload = {"contents": [{"parts": [{"text": prompt}] + parts}],
                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={key}",
            data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.load(response)
        item = json.loads(result["candidates"][0]["content"]["parts"][0]["text"])
        def clean(value):
            return "".join(ch for ch in " ".join(str(value).split()) if ch.isalnum() or ch in " &!?-").upper()[:24]
        line1, line2 = clean(item.get("line1", "")), clean(item.get("line2", ""))
        if not line1 or not line2:
            return None
        return {"category": " ".join(str(item.get("category", "Visual content")).split())[:32],
                "line1": line1, "line2": line2,
                "accent": item.get("accent") if item.get("accent") in {"gold", "silver", "muted_red"} else "gold"}
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, ValueError, IndexError, OSError, subprocess.CalledProcessError) as exc:
        print(f"AVERTISSEMENT : analyse visuelle Gemini indisponible: {exc}")
        return None
    finally:
        for frame in frames:
            frame.unlink(missing_ok=True)


def select_sequences(clips, history, day):
    """Build three different 3-clip sets, balancing freshness and prior usage."""
    if len(clips) < 5:
        raise RuntimeError("Au moins 5 clips utilisables sont requis pour varier trois montages.")
    usage = history.setdefault("clips", {})
    # Prioritize low-use clips, then alternate newest and oldest within each tier.
    tiers = {}
    for clip in clips:
        count = usage.get(clip["id"], {}).get("uses", 0)
        tiers.setdefault(count, []).append(clip)
    ordered = []
    for count in sorted(tiers):
        tier = sorted(tiers[count], key=lambda c: (c["modified_ts"], c["name"].lower()), reverse=True)
        while tier:
            ordered.append(tier.pop(0))
            if tier:
                ordered.append(tier.pop(-1))
    newer_pool = ordered[::2]
    older_pool = ordered[1::2]
    if not older_pool:
        raise RuntimeError("Pas assez de clips anciens pour mélanger les époques.")
    sequences, seen_sets = [], set()
    for index in range(3):
        first = newer_pool[(2 * index) % len(newer_pool)]
        second = older_pool[index % len(older_pool)]
        third = newer_pool[(2 * index + 1) % len(newer_pool)]
        chosen = [first, second, third]
        signature = frozenset(item["id"] for item in chosen)
        if len(signature) != 3 or signature in seen_sets:
            for old_item in older_pool:
                candidate = [first, old_item, third]
                candidate_signature = frozenset(item["id"] for item in candidate)
                if len(candidate_signature) == 3 and candidate_signature not in seen_sets:
                    chosen, signature = candidate, candidate_signature
                    break
        if len(signature) != 3 or signature in seen_sets:
            raise RuntimeError("Pas assez de combinaisons pour trois montages distincts.")
        seen_sets.add(signature)
        sequences.append(chosen)
    return sequences


def main():
    from lib.dropbox_client import access_token, list_folder, download, upload

    token = access_token()
    now = dt.datetime.now(dt.timezone.utc)
    local_now = dt.datetime.now()
    day = local_now.strftime("%Y%m%d")
    today_prefix = f"classico-{day}-"
    recent_exports = [
        e for e in list_folder(token, "/Classico/finished video")
        if e.get(".tag") == "file" and e.get("name", "").startswith(today_prefix)
        and e.get("server_modified")
        and (now - dt.datetime.fromisoformat(e["server_modified"].replace("Z", "+00:00"))).total_seconds() < 1200
    ]
    if len(recent_exports) >= 3:
        print(f"IGNORÉ : {len(recent_exports)} exports Classico récents existent déjà; aucun doublon créé.")
        return

    history = load_history(token, list_folder, download)
    sources = [e for e in list_folder(token, "/Classico/vidéo")
               if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in VIDEO_EXTS]
    tracks = [e for e in list_folder(token, "/Classico/musique")
              if e.get(".tag") == "file" and pathlib.Path(e["name"]).suffix.lower() in AUDIO_EXTS]
    sources.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)
    tracks.sort(key=lambda e: (e.get("client_modified", ""), e.get("name", "")), reverse=True)

    usable_sources = []
    # Balanced sample: newest and oldest uploads, not only latest clips.
    candidate_sources = sources if len(sources) <= 12 else sources[:6] + sources[-6:]
    for item in candidate_sources:
        target = INPUT / f"source_{len(usable_sources) + 1}{pathlib.Path(item['name']).suffix.lower()}"
        download(token, item["path_lower"], target)
        info = probe(target)
        if not stream(info, "video") or duration(info) < 0.1:
            continue
        ident = item.get("content_hash") or item["path_lower"]
        modified = item.get("client_modified", "")
        try:
            modified_ts = dt.datetime.fromisoformat(modified.replace("Z", "+00:00")).timestamp()
        except ValueError:
            modified_ts = 0
        usable_sources.append({
            "id": ident, "path": target, "name": item["name"], "duration": duration(info),
            "modified_ts": modified_ts,
        })
    if len(usable_sources) < 5:
        sys.exit(f"ÉCHEC : {len(usable_sources)} clips utilisables. Il en faut au moins 5 pour varier réellement trois montages.")

    if not os.environ.get("GEMINI_API_KEY", "").strip():
        sys.exit("ÉCHEC : GEMINI_API_KEY absent. Aucun montage non piloté par Gemini ne sera publié.")
    plans = build_edit_plans(usable_sources, history)
    clip_by_id = {item["id"]: item for item in usable_sources}
    sequences = [[clip_by_id[shot["clip_id"]] for shot in plan["clips"]] for plan in plans]

    usable_tracks = []
    seen_hashes = set()
    for item in tracks:
        if len(usable_tracks) >= 3:
            break
        if item.get("content_hash") and item["content_hash"] in seen_hashes:
            continue
        target = INPUT / f"music_{len(usable_tracks) + 1}{pathlib.Path(item['name']).suffix.lower()}"
        download(token, item["path_lower"], target)
        if stream(probe(target), "audio"):
            usable_tracks.append({"path": target, "name": item["name"]})
            if item.get("content_hash"):
                seen_hashes.add(item["content_hash"])
    if len(usable_tracks) < 3:
        sys.exit(f"ÉCHEC : seulement {len(usable_tracks)} pistes audio distinctes utilisables trouvées; 3 requises.")

    rendered = []
    for index, plan in enumerate(plans):
        sequence = sequences[index]
        output = OUT / f"classico-{day}-{index + 1}-{uuid.uuid4().hex[:6]}.mp4"
        inputs, segment_lengths, filters = [], [], []
        for shot_index, (item, shot) in enumerate(zip(sequence, plan["clips"])):
            inputs += ["-i", str(item["path"])]
            offset = float(shot["start"])
            shot_duration = min(float(shot["end"]) - offset, SHOT_SECONDS, item["duration"] - offset)
            if offset < 0 or shot_duration <= 0.25 or offset + shot_duration > item["duration"] + 0.02:
                sys.exit(f"ÉCHEC : extrait Gemini invalide pour {item['name']}.")
            segment_lengths.append(shot_duration)
            filters.append(
                f"[{shot_index}:v:0]trim=start={offset:.3f}:duration={shot_duration:.3f},"
                "setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30,format=yuv420p[v" + str(shot_index) + "]"
            )
        music_index = len(sequence)
        inputs += ["-stream_loop", "-1", "-i", str(usable_tracks[index]["path"])]
        total_seconds = sum(segment_lengths)
        joined = "".join(f"[v{i}]" for i in range(len(sequence)))
        line1, line2 = plan["line1"], plan["line2"]
        accents = {"gold": "0xE7BC68", "silver": "0xD6DCE5", "muted_red": "0xB96B68"}
        accent = accents[plan["accent"]]
        title_font = ImageFont.truetype(FONT, TITLE_FONT_SIZE)
        width1, width2 = title_font.getlength(line1), title_font.getlength(line2)
        year_width = title_font.getlength("2026")
        combined_width = width2 + TITLE_GAP + year_width
        line2_x = (1080 - combined_width) / 2
        year_x = line2_x + width2 + TITLE_GAP
        if max(width1, combined_width) > 1000:
            sys.exit(f"ÉCHEC : titre trop long pour l'écran: {line1} / {line2}")
        fade_duration = min(1.2, total_seconds)
        fade_start = max(0.0, total_seconds - fade_duration)
        filters.append(
            f"{joined}concat=n=3:v=1:a=0,eq=brightness=-0.08:saturation=0.92,"
            f"drawtext=fontfile='{FONT}':text='C L A S S I C O  P R E S E N T S':"
            "fontcolor=0xF4F1E9:fontsize=28:shadowcolor=black@0.72:shadowx=1:shadowy=2:"
            "x=(w-text_w)/2:y=165,"
            f"drawtext=fontfile='{FONT}':text='{line1}':fontcolor=white:fontsize=72:"
            "shadowcolor=black@0.78:shadowx=2:shadowy=3:x=(w-text_w)/2:y=245,"
            f"drawtext=fontfile='{FONT}':text='{line2}':fontcolor={accent}:fontsize=72:"
            f"shadowcolor=black@0.78:shadowx=2:shadowy=3:x={line2_x:.2f}:y=335,"
            f"drawtext=fontfile='{FONT}':text='2026':fontcolor=0xE7BC68:fontsize=72:"
            f"shadowcolor=black@0.78:shadowx=2:shadowy=3:x={year_x:.2f}:y=335[vout]"
        )
        filters.append(
            f"[{music_index}:a:0]atrim=duration={total_seconds:.3f},asetpts=PTS-STARTPTS,"
            f"volume=0.85,afade=t=out:st={fade_start:.3f}:d={fade_duration:.3f}[aout]"
        )
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
             "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
             "-r", "30", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
             "-metadata", "comment=Classico multi-clip edit; no frozen-frame padding", str(output)])

        result = probe(output)
        secs, video, audio = duration(result), stream(result, "video"), stream(result, "audio")
        if not 1 <= secs <= TARGET_SECONDS + 0.5 or not video or not audio:
            sys.exit(f"ÉCHEC validation : {output.name}, durée={secs:.2f}s ou flux manquant.")
        if (int(video.get("width", 0)), int(video.get("height", 0))) != (1080, 1920):
            sys.exit(f"ÉCHEC validation : résolution incorrecte dans {output.name}.")
        if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p" or audio.get("codec_name") != "aac":
            sys.exit(f"ÉCHEC validation : codec ou pixel format incorrect dans {output.name}.")
        run(["ffmpeg", "-v", "error", "-i", str(output), "-f", "null", "-"])
        review_render(output, line1 + " / " + line2 + " / CLASSICO PRESENTS / 2026")
        rendered.append({
            "local": output, "remote": f"/Classico/finished video/{output.name}",
            "sources": [x["name"] for x in sequence], "music": usable_tracks[index]["name"], "seconds": secs,
        })
        print(f"VALIDÉ : {output.name} | clips={rendered[-1]['sources']} | musique={rendered[-1]['music']}")

    # Persist usage only after every export passes validation; upload history after successful exports.
    for item in rendered:
        upload(token, item["local"], item["remote"])
        print(f"TÉLÉVERSÉ : {item['remote']} ({item['seconds']:.2f}s)")
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
    for batch in sequences:
        for clip in batch:
            record = history.setdefault("clips", {}).setdefault(clip["id"], {"uses": 0, "last_used": None})
            record["uses"] += 1
            record["last_used"] = timestamp
            record["name"] = clip["name"]
    history["last_batch"] = [[x["id"] for x in batch] for batch in sequences]
    history["updated_at"] = timestamp
    history_file = OUT / "classico_history.json"
    history_file.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    upload(token, history_file, HISTORY_PATH, mode="overwrite")
    print("SUCCÈS : trois montages validés, clips suivis dans un historique persistant, exports téléversés.")


if __name__ == "__main__":
    main()
