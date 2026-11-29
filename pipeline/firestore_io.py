"""Firestore access for the studio pipeline.

Uses the Firebase Admin SDK. Credentials come from the
FIREBASE_SERVICE_ACCOUNT GitHub secret (a service-account JSON), which the
workflow writes to a file and points GOOGLE_APPLICATION_CREDENTIALS at.
The Admin SDK bypasses the Firestore security rules, so this module must
only ever touch the job it was asked to process.

Data model (written by the web front end):
  users/{uid}/settings/main   nvidiaApiKey, nvidiaModel, voiceSamplePath
  users/{uid}/jobs/{jobId}    title, durationSec, status, progress, stage,
                              log[], videoUrl, error, createdAt, updatedAt
"""

import os

import firebase_admin
from firebase_admin import credentials, firestore, storage

_app = None


def init_firebase():
    global _app
    if _app is not None:
        return _app
    cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if not cred_path or not os.path.exists(cred_path):
        raise RuntimeError(
            "GOOGLE_APPLICATION_CREDENTIALS is not set. The workflow must "
            "write the FIREBASE_SERVICE_ACCOUNT secret to a file first."
        )
    bucket = os.environ.get("FIREBASE_STORAGE_BUCKET",
                            "stickman-studio-7c7c8.firebasestorage.app")
    _app = firebase_admin.initialize_app(
        credentials.Certificate(cred_path), {"storageBucket": bucket})
    return _app


def db():
    init_firebase()
    return firestore.client()


def job_ref(uid, job_id):
    return db().collection("users").document(uid) \
        .collection("jobs").document(job_id)


def settings_ref(uid):
    return db().collection("users").document(uid) \
        .collection("settings").document("main")


def get_job(uid, job_id):
    snap = job_ref(uid, job_id).get()
    if not snap.exists:
        raise RuntimeError(f"Job {job_id} for user {uid} not found.")
    return snap.to_dict()


def get_settings(uid):
    snap = settings_ref(uid).get()
    return snap.to_dict() if snap.exists else {}


def update_job(uid, job_id, **fields):
    fields["updatedAt"] = firestore.SERVER_TIMESTAMP
    job_ref(uid, job_id).update(fields)


def set_progress(uid, job_id, status, stage, progress, log_line=None):
    fields = {"status": status, "stage": stage, "progress": progress}
    if log_line:
        fields["log"] = firestore.ArrayUnion([log_line])
    update_job(uid, job_id, **fields)
    print(f"[{progress:3d}%] {stage} - {log_line or ''}", flush=True)


def find_queued_jobs(limit=1):
    """Return [(uid, job_id, job_dict)] for the oldest queued jobs.

    Uses a collection-group scan over every user's jobs. Scanning the
    "users" collection itself does not work here: the web app only ever
    writes subcollection documents (jobs and settings) and never a
    users/{uid} document, and Firestore does not list documents that
    exist only as subcollection parents, so the old scan found no users
    and therefore no queued jobs. Filtering and sorting happen in
    Python, which also keeps the lookup free of composite-index
    requirements; the job count in this app is small.
    """
    import datetime

    epoch = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    found = []
    for snap in db().collection_group("jobs").stream():
        job = snap.to_dict() or {}
        if job.get("status") != "queued":
            continue
        uid = snap.reference.parent.parent.id
        found.append((job.get("createdAt") or epoch, uid, snap.id, job))
    found.sort(key=lambda item: item[0])
    return [(uid, job_id, job) for _, uid, job_id, job in found[:limit]]


def download_voice_sample(uid, settings, dest_path):
    """Download the user's uploaded voice sample from Firebase Storage.

    Returns dest_path, or None when the user has no sample.
    """
    path = settings.get("voiceSamplePath")
    if not path:
        return None
    init_firebase()
    blob = storage.bucket().blob(path)
    if not blob.exists():
        return None
    blob.download_to_filename(dest_path)
    return dest_path
