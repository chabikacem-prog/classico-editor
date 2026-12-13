# classico-editor

Infrastructure de montage vidéo automatisé pour Classico, exécutée dans le cloud avec GitHub Actions et FFmpeg (fonctionne même ordinateur éteint).

## Structure

```
AGENTS.md            Règles pour ChatGPT / Codex / Claude
.github/workflows/
  daily-editor.yml   Tâche quotidienne à minuit (America/Toronto) + lancement manuel
  ffmpeg-test.yml    Test FFmpeg à chaque push sur main + lancement manuel
scripts/
  montage/           Futurs scripts de montage
  lib/               Fonctions partagées
config/              Réglages (formats, durées…) — jamais de secrets ici
input/               Vidéos sources temporaires (ignorées par git)
output/              Exports temporaires (ignorés par git)
tests/
  test_ffmpeg.sh     Vérifie FFmpeg + export vidéo 1080x1920 H.264/AAC
```

## Lancer le test à la main

Onglet **Actions** → **Test FFmpeg** → **Run workflow**. La vidéo de test et le rapport sont téléchargeables dans la page de l'exécution (gardés 3 jours).

En local : `bash tests/test_ffmpeg.sh`

## À savoir

- La programmation utilise `timezone: 'America/Toronto'` : minuit local, heure d'été comprise.
- GitHub peut retarder une tâche programmée de quelques minutes.
- Dépôt public : GitHub désactive les tâches programmées après 60 jours sans activité sur le dépôt.
- Les identifiants (Dropbox, etc.) iront dans **Settings → Secrets and variables → Actions**, jamais dans le code.

## Pas encore en place

Dropbox, montage, publication sur les réseaux sociaux.
