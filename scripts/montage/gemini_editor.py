"""Gemini video analysis and AI edit planning for Classico."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


MODEL = "gemini-2.5-flash"
ROOT = "https://generativelanguage.googleapis.com/v1beta"
UPLOAD = "https://generativelanguage.googleapis.com/upload/v1beta"


def request(url, data=None, headers=None, method=None, timeout=180):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Gemini HTTP %s: %s" % (exc.code, exc.read().decode("utf-8", "replace")[:400]))


def upload_video(path, key):
    size = os.path.getsize(path)
    mime = "video/mov" if path.lower().endswith(".mov") else "video/mp4"
    req = urllib.request.Request(
        UPLOAD + "/files?key=" + urllib.parse.quote(key),
        data=json.dumps({"file": {"display_name": os.path.basename(path)}}).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(size),
            "X-Goog-Upload-Header-Content-Type": mime,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        upload_url = response.headers.get("X-Goog-Upload-URL")
    if not upload_url:
        raise RuntimeError("Gemini did not return a resumable upload URL.")
    with open(path, "rb") as handle:
        data = handle.read()
    req = urllib.request.Request(
        upload_url, data=data,
        headers={"Content-Length": str(len(data)), "X-Goog-Upload-Offset": "0",
                 "X-Goog-Upload-Command": "upload, finalize"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as response:
        uploaded = json.loads(response.read())
    return uploaded["file"], mime


def wait_active(file_obj, key):
    for _ in range(48):
        state = file_obj.get("state", "")
        if isinstance(state, dict):
            state = state.get("name", "")
        if state == "ACTIVE":
            return file_obj
        if state == "FAILED":
            raise RuntimeError("Gemini failed to process an uploaded clip.")
        file_obj = request(ROOT + "/" + file_obj["name"] + "?key=" + urllib.parse.quote(key), timeout=30)
        time.sleep(5)
    raise RuntimeError("Gemini timed out processing an uploaded clip.")


def delete_file(name, key):
    try:
        req = urllib.request.Request(ROOT + "/" + name + "?key=" + urllib.parse.quote(key), method="DELETE")
        with urllib.request.urlopen(req, timeout=30):
            pass
    except Exception as exc:
        print("AVERTISSEMENT : fichier Gemini temporaire non supprimé: %s" % exc)


def generate(parts, key, temperature=0.2):
    payload = {"contents": [{"parts": parts}],
               "generationConfig": {"responseMimeType": "application/json", "temperature": temperature}}
    result = request(
        ROOT + "/models/" + MODEL + ":generateContent?key=" + urllib.parse.quote(key),
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        return json.loads(result["candidates"][0]["content"]["parts"][0]["text"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise RuntimeError("Gemini returned invalid JSON.")


def analyze_clip(clip, key):
    uploaded, mime = upload_video(str(clip["path"]), key)
    name = uploaded.get("name")
    try:
        uploaded = wait_active(uploaded, key)
        prompt = (
            "Analyze the entire video. Return JSON only: {summary, category, mood, "
            "shots:[{start:number,end:number,score:integer,reason:string}]}. "
            "Find 2 or 3 strongest usable excerpts with timestamps in seconds. Each excerpt "
            "must be 2 to 5 seconds and remain inside the clip. Avoid black frames, transitions, "
            "weak openings and accidental pauses. Describe only what is genuinely visible. "
            "Clip duration: %.3f seconds." % clip["duration"]
        )
        result = generate([
            {"fileData": {"mimeType": mime, "fileUri": uploaded["uri"]}},
            {"text": prompt},
        ], key)
        shots = []
        for shot in result.get("shots", []):
            start, end = float(shot["start"]), float(shot["end"])
            score = int(shot.get("score", 0))
            if 0 <= start < end <= clip["duration"] + 0.02 and 2 <= end - start <= 5 and 1 <= score <= 10:
                shots.append({"start": round(start, 3), "end": round(min(end, clip["duration"]), 3),
                              "score": score, "reason": str(shot.get("reason", ""))[:160]})
        if not shots:
            raise RuntimeError("Gemini found no valid excerpt in " + clip["name"])
        return {"summary": str(result.get("summary", ""))[:400],
                "category": str(result.get("category", ""))[:80],
                "mood": str(result.get("mood", ""))[:80],
                "shots": sorted(shots, key=lambda x: x["score"], reverse=True)[:3]}
    finally:
        if name:
            delete_file(name, key)


def build_edit_plans(clips, history):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing; refusing to publish a non-AI edit.")
    cache = history.setdefault("analysis", {})
    for index, clip in enumerate(clips, 1):
        if clip["id"] not in cache:
            print("GEMINI VIDEO ANALYSIS %s/%s: %s" % (index, len(clips), clip["name"]))
            cache[clip["id"]] = analyze_clip(clip, key)
        else:
            print("GEMINI CACHE: " + clip["name"])
    ordered = sorted(clips, key=lambda c: c["modified_ts"])
    third = max(1, len(ordered) // 3)
    old_ids = [c["id"] for c in ordered[:third]]
    new_ids = [c["id"] for c in ordered[-third:]]
    catalog = [{
        "clip_id": c["id"], "name": c["name"], "modified_ts": c["modified_ts"],
        "uses": history.get("clips", {}).get(c["id"], {}).get("uses", 0),
        "analysis": cache[c["id"]],
    } for c in clips]
    prompt = (
        "Act as the lead editor of a premium cinematic streaming-discovery account. Create exactly "
        "3 genuinely different edits, each with exactly 3 distinct clips. Every edit MUST contain "
        "at least one clip from old_ids and one from new_ids. Prefer clips with fewer prior uses. "
        "Do not repeat a 3-clip set. Prefer different clips across the three edits. Select only "
        "timestamps inside the analyzed shots for that clip; never invent timestamps. Each selected "
        "excerpt must be 2-5 seconds. Order clips for visual rhythm. Write two concise English overlay "
        "lines, each <=24 characters, accurate to the combined footage. No unsupported claims, no "
        "superlatives, no false genre labels, no claims about free access. Accent: gold, silver, muted_red. "
        'Return JSON: {"edits":[{"clips":[{"clip_id":"id","start":0.0,"end":4.0},'
        '{"clip_id":"id","start":0.0,"end":4.0},{"clip_id":"id","start":0.0,"end":4.0}],'
        '"line1":"...","line2":"...","accent":"silver"}]}. '
        "old_ids=" + json.dumps(old_ids) + "; new_ids=" + json.dumps(new_ids) +
        "; analyzed_catalog=" + json.dumps(catalog, ensure_ascii=False)
    )
    result = generate([{"text": prompt}], key, 0.35)
    edits = result.get("edits", [])
    if len(edits) != 3:
        raise RuntimeError("Gemini must return exactly three edit plans.")
    by_id = {c["id"]: c for c in clips}
    plans, signatures = [], set()
    for edit in edits:
        selections = edit.get("clips", [])
        ids = [s.get("clip_id") for s in selections]
        if len(ids) != 3 or len(set(ids)) != 3 or any(i not in by_id for i in ids):
            raise RuntimeError("Gemini returned invalid or repeated clip selections.")
        if not any(i in old_ids for i in ids) or not any(i in new_ids for i in ids):
            raise RuntimeError("An edit did not mix older and newer clips.")
        signature = frozenset(ids)
        if signature in signatures:
            raise RuntimeError("Gemini returned duplicate edit combinations.")
        signatures.add(signature)
        shots = []
        for selection in selections:
            clip = by_id[selection["clip_id"]]
            start, end = float(selection["start"]), float(selection["end"])
            if not any(start >= s["start"] - 0.05 and end <= s["end"] + 0.05
                       for s in cache[clip["id"]]["shots"]):
                raise RuntimeError("Gemini chose an unapproved timestamp for " + clip["name"])
            if not 2 <= end - start <= 5 or end > clip["duration"] + 0.02:
                raise RuntimeError("Gemini chose an invalid time range for " + clip["name"])
            shots.append({"clip_id": clip["id"], "start": round(start, 3), "end": round(end, 3)})
        def clean(value):
            return "".join(ch for ch in " ".join(str(value).split())
                           if ch.isalnum() or ch in " &!?-'").upper()[:24]
        line1, line2 = clean(edit.get("line1", "")), clean(edit.get("line2", ""))
        accent = edit.get("accent", "silver")
        if not line1 or not line2 or accent not in {"gold", "silver", "muted_red"}:
            raise RuntimeError("Gemini returned an invalid overlay.")
        plans.append({"clips": shots, "line1": line1, "line2": line2, "accent": accent})
    print("GEMINI: three edit plans validated (clip selection, excerpts, order and titles).")
    return plans


def review_render(path, expected_overlay):
    """Ask Gemini to inspect each final render before Dropbox upload."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing during final quality review.")
    uploaded, mime = upload_video(str(path), key)
    name = uploaded.get("name")
    try:
        uploaded = wait_active(uploaded, key)
        prompt = (
            "You are the final quality-control editor. Inspect this complete rendered vertical video. "
            "Return JSON only: {pass:boolean, freeze_or_stutter:boolean, overlay_relevant:boolean, "
            "text_legible:boolean, issues:[string]}. Verify that motion remains natural throughout, "
            "there are no accidental frozen frames or stutters, the overlay accurately describes the "
            "actual footage, every line is readable and fully inside the frame, and the year/overlay "
            "alignment is clean. Expected main overlay text: " + expected_overlay + ". "
            "Set pass=true only if all checks pass. If a problem is visible, set the relevant flag false "
            "and explain it briefly in issues. Do not fail solely because the footage contains an intentional "
            "brief static shot; fail only for an apparent rendering freeze or playback defect."
        )
        result = generate([
            {"fileData": {"mimeType": mime, "fileUri": uploaded["uri"]}},
            {"text": prompt},
        ], key, 0.1)
        if (result.get("pass") is not True or result.get("freeze_or_stutter") is not False
                or result.get("overlay_relevant") is not True or result.get("text_legible") is not True):
            raise RuntimeError("Gemini final review rejected the render: " +
                               json.dumps(result.get("issues", []), ensure_ascii=False))
        print("GEMINI QA: final render approved; no freeze/stutter or overlay issue reported.")
        return result
    finally:
        if name:
            delete_file(name, key)
