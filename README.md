# Lune Stickman Studio

A stickman animation studio built exactly as taught in FAC 3 Premium
Day 4: type a title, pick a duration, and get back a finished stickman
video with a voiceover. It runs at zero credit cost on the owner's own
accounts.

## Architecture (four services)

- **Firebase** hosts the front end (`public/`). **Firestore** is the
  registry: jobs, settings and live progress live there, per user.
  Nothing is stored on the user's device.
- **GitHub Actions** is the server (`.github/workflows/generate-video.yml`).
  A job created in the app is logged in Firestore; the workflow picks it
  up, runs `pipeline/`, writes progress back to Firestore, and uploads
  the finished video.
- **Hugging Face datasets** store the finished videos. The video URL is
  written back to Firestore so the app can preview it and copy the link.
- **NVIDIA NIM** provides the AI model: it writes the script and plans
  the storyboard. Each user pastes their own key in the Settings tab.

## The app: three tabs

- **Studio** — type a title, pick a duration, create a job; finished
  videos appear here with a player and a link.
- **Logs** — live progress of every job, streamed from Firestore.
- **Settings** — paste your NVIDIA NIM API key, load the available
  models from the NVIDIA API, pick one and save; upload a voice sample
  of at least 10 seconds for voice cloning.

Sign-in is with Google. Firestore and Storage rules
(`firestore.rules`, `storage.rules`) keep every user's data private to
their own account.

## The pipeline (`pipeline/`)

1. `nvidia_client.write_script` — the chosen NVIDIA model writes the
   narration, sized to the requested duration.
2. `tts_engine.synthesize` — F5-TTS records the voiceover (Kokoro
   fallback). With a voice sample uploaded, F5-TTS clones the voice.
3. `nvidia_client.plan_storyboard` — the model plans scenes in the
   Opuscar approach: one stick figure, cream paper, ink, one accent,
   a caption per scene.
4. `render_video.render_video` — PIL draws the frames, ffmpeg encodes
   the video and mixes in sound effects at each scene change.
5. `hf_upload.upload_video` — the MP4 goes to the Hugging Face dataset;
   the URL is written back to the Firestore job.

## Repository secrets

| Secret | Used for |
| --- | --- |
| `HF_TOKEN` | Writing finished videos to the dataset |
| `HF_DATASET` | Which dataset (e.g. `Nroluk/lune-stickman-videos`) |
| `NVIDIA_API_KEY` | Fallback model key (each user's Settings key is used first) |
| `FIREBASE_SERVICE_ACCOUNT` | Service-account JSON so Actions can use Firestore/Storage |

## Status

Phase 1: code written, not yet deployed. Next steps are deploying the
front end to Firebase Hosting, adding the `FIREBASE_SERVICE_ACCOUNT`
secret, and an end-to-end test with one short title.
