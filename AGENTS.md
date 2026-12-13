# Instructions pour les agents IA (ChatGPT / Codex / Claude)

Ce dépôt sert au montage vidéo automatisé de Classico. Il tourne sur GitHub Actions (ubuntu-latest) avec FFmpeg installé par apt.

## Règles

- Mets les scripts de montage dans `scripts/montage/`. Les fonctions partagées vont dans `scripts/lib/`.
- Garde les réglages non secrets dans `config/`. Les secrets (Dropbox, etc.) vont uniquement dans les secrets GitHub Actions, jamais dans le code.
- Les vidéos sources vont dans `input/` et les exports dans `output/`. Ces deux dossiers sont ignorés par git : ne versionne jamais de vidéo.
- Format de sortie de référence : MP4 vertical 1080x1920, H.264 (`libx264`, `-pix_fmt yuv420p`), AAC, `-movflags +faststart`.
- Fuseau horaire : America/Toronto (la variable `TZ` est déjà définie dans les workflows).
- Après chaque modification, `bash tests/test_ffmpeg.sh` doit toujours réussir.
- Ne supprime aucun fichier existant sans accord explicite.
- Ne publie rien sur les réseaux sociaux depuis ce dépôt sans accord explicite.

## Workflows

- `.github/workflows/ffmpeg-test.yml` : test FFmpeg à chaque push sur `main` et lancement manuel.
- `.github/workflows/daily-editor.yml` : tâche quotidienne à minuit (America/Toronto) et lancement manuel. Le futur montage s'ajoute à l'étape « Montage (à venir) ».
