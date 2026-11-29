"""Lune Stickman Studio — pipeline entry point (runs in GitHub Actions).

Picks up one job from Firestore and runs the class pipeline:
  1. The user's NVIDIA NIM model writes the script, sized to the duration.
  2. F5-TTS records the voiceover (Kokoro fallback; the user's uploaded
     voice sample gives a cloned voice).
  3. The model plans a stickman storyboard (Opuscar approach).
  4. The video is rendered with sound effects, uploaded to the Hugging
     Face dataset, and the video URL is written back to Firestore.
Progress is written to the job document at every stage so the Logs tab
shows it live.

Usage:
  python run_job.py                 # oldest queued job, any user
  python run_job.py <uid> <job_id>  # one specific job (workflow dispatch)
"""

import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import firestore_io as fio
import nvidia_client
import render_video
import tts_engine
from hf_upload import upload_video


def process(uid, job_id):
    job = fio.get_job(uid, job_id)
    settings = fio.get_settings(uid)
    title = job.get("title", "Untitled")
    duration = int(job.get("durationSec", 60))

    settings_key = (settings.get("nvidiaApiKey") or "").strip()
    env_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    api_key = settings_key or env_key
    fallback_key = env_key if env_key and env_key != api_key else ""
    model = (settings.get("nvidiaModel") or "").strip()
    if not api_key or not model:
        raise RuntimeError(
            "No NVIDIA API key or model saved. Add them in the Settings tab.")

    def progress(status, stage, pct, line):
        fio.set_progress(uid, job_id, status, stage, pct, line)

    work = tempfile.mkdtemp(prefix="stickman-")
    try:
        progress("writing_script", "Writing the script", 10,
                 f"Writing a {duration}-second script for \"{title}\".")
        try:
            script = nvidia_client.write_script(api_key, model, title, duration)
        except Exception:
            if not fallback_key:
                raise
            # The key saved in Settings did not work (for example a key
            # type the NIM endpoint rejects). Retry once with the
            # workflow's own NVIDIA_API_KEY secret and use it throughout.
            api_key = fallback_key
            fallback_key = ""
            script = nvidia_client.write_script(api_key, model, title, duration)
        fio.update_job(uid, job_id, script=script)
        progress("writing_script", "Writing the script", 25,
                 "Script finished.")

        progress("voiceover", "Recording the voiceover", 35,
                 "Recording the voiceover.")
        sample_path = None
        if settings.get("voiceSamplePath"):
            sample_path = fio.download_voice_sample(
                uid, settings, os.path.join(work, "voice_sample"))
        voice_wav = os.path.join(work, "voiceover.wav")
        tts_engine.synthesize(
            script, voice_wav, voice_sample=sample_path,
            log=lambda m: progress("voiceover", "Recording the voiceover",
                                   45, m))
        heard = tts_engine.audio_seconds(voice_wav)
        progress("voiceover", "Recording the voiceover", 55,
                 f"Voiceover recorded ({heard:.0f} seconds).")

        progress("storyboard", "Planning the storyboard", 65,
                 "Planning the stickman storyboard.")
        # Plan against the voiceover's real length, not the requested
        # duration, so the picture covers the whole narration instead
        # of ending early (the renderer cuts at the shorter stream).
        scenes = nvidia_client.plan_storyboard(
            api_key, model, title, script, max(duration, round(heard)))
        fio.update_job(uid, job_id, storyboard=scenes)
        progress("storyboard", "Planning the storyboard", 75,
                 f"Storyboard planned: {len(scenes)} scenes.")

        progress("rendering", "Rendering the video", 85,
                 "Drawing the stickman scenes and adding sound effects.")
        out_mp4 = os.path.join(work, "video.mp4")
        render_video.render_video(
            scenes, voice_wav, out_mp4, work,
            log=lambda m: progress("rendering", "Rendering the video", 88, m))

        progress("uploading", "Uploading the video", 95,
                 "Saving the finished video to storage.")
        remote_name = f"videos/{uid}/{job_id}.mp4"
        url = upload_video(out_mp4, remote_name)

        fio.update_job(uid, job_id, videoUrl=url)
        progress("done", "Done", 100,
                 "Your video is ready. Find it in the Studio tab.")
        return url
    except Exception as exc:
        traceback.print_exc()
        fio.update_job(uid, job_id, error=str(exc))
        fio.set_progress(uid, job_id, "failed", "Failed", 100,
                         f"Something went wrong: {exc}")
        raise


def main():
    if len(sys.argv) == 3:
        uid, job_id = sys.argv[1], sys.argv[2]
    else:
        queued = fio.find_queued_jobs(limit=1)
        if not queued:
            print("No queued jobs. Nothing to do.")
            return
        uid, job_id, _ = queued[0]
    print(f"Processing job {job_id} for user {uid}")
    process(uid, job_id)


if __name__ == "__main__":
    main()
