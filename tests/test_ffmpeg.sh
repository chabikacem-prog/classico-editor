#!/usr/bin/env bash
# Test FFmpeg : vérifie que FFmpeg est installé, que les encodeurs nécessaires
# existent et qu'un export vidéo vertical (1080x1920, H.264 + AAC, MP4) fonctionne.
# Sortie : output/test_ffmpeg.mp4 + output/test_report.txt
# Code de retour non nul si un contrôle échoue.
set -euo pipefail

OUT_DIR="${OUT_DIR:-output}"
OUT_FILE="$OUT_DIR/test_ffmpeg.mp4"
REPORT="$OUT_DIR/test_report.txt"
DURATION=5
mkdir -p "$OUT_DIR"

fail() { echo "ÉCHEC : $1" | tee -a "$REPORT"; exit 1; }
ok()   { echo "OK : $1"     | tee -a "$REPORT"; }

: > "$REPORT"
echo "Test FFmpeg — $(TZ=America/Toronto date '+%Y-%m-%d %H:%M:%S %Z')" | tee -a "$REPORT"

# 1. FFmpeg et FFprobe présents
command -v ffmpeg  >/dev/null || fail "ffmpeg introuvable"
command -v ffprobe >/dev/null || fail "ffprobe introuvable"
ok "$(ffmpeg -hide_banner -version | head -1)"

# 2. Encodeurs nécessaires
ENCODERS="$(ffmpeg -hide_banner -encoders 2>/dev/null)"
grep -q ' libx264 ' <<<"$ENCODERS" || fail "encodeur H.264 (libx264) absent"
ok "encodeur H.264 (libx264) disponible"
grep -q ' aac '     <<<"$ENCODERS" || fail "encodeur AAC absent"
ok "encodeur AAC disponible"

# 3. Export d'une vidéo de test (mire + son 440 Hz + texte)
START=$(date +%s)
ffmpeg -hide_banner -loglevel error -y \
  -f lavfi -i "testsrc2=size=1080x1920:rate=30:duration=${DURATION}" \
  -f lavfi -i "sine=frequency=440:sample_rate=48000:duration=${DURATION}" \
  -vf "drawbox=x=0:y=860:w=iw:h=200:color=black@0.6:t=fill" \
  -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p \
  -c:a aac -b:a 128k -movflags +faststart -shortest \
  "$OUT_FILE" || fail "l'export vidéo a échoué"
ok "export terminé en $(( $(date +%s) - START )) s"

# 4. Vérification du fichier exporté
[ -s "$OUT_FILE" ] || fail "fichier exporté vide ou absent"
probe() { ffprobe -v error -select_streams "$1" -show_entries "$2" -of default=nw=1:nk=1 "$OUT_FILE" | head -1; }
VCODEC=$(probe v:0 stream=codec_name)
ACODEC=$(probe a:0 stream=codec_name)
WIDTH=$(probe v:0 stream=width)
HEIGHT=$(probe v:0 stream=height)
DUR=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$OUT_FILE")
SIZE=$(stat -c %s "$OUT_FILE")

[ "$VCODEC" = "h264" ] || fail "codec vidéo inattendu : $VCODEC"
[ "$ACODEC" = "aac" ]  || fail "codec audio inattendu : $ACODEC"
[ "$WIDTH" = "1080" ] && [ "$HEIGHT" = "1920" ] || fail "résolution inattendue : ${WIDTH}x${HEIGHT}"
awk -v d="$DUR" -v t="$DURATION" 'BEGIN{exit !(d >= t-0.2 && d <= t+0.2)}' || fail "durée inattendue : $DUR s"
ok "vidéo : ${WIDTH}x${HEIGHT}, $VCODEC + $ACODEC, ${DUR} s, ${SIZE} octets"

# 5. Décodage complet (vérifie que le fichier n'est pas corrompu)
ffmpeg -hide_banner -loglevel error -i "$OUT_FILE" -f null - || fail "le fichier exporté ne se décode pas"
ok "décodage complet sans erreur"

echo "RÉSULTAT : TOUS LES TESTS RÉUSSIS" | tee -a "$REPORT"
