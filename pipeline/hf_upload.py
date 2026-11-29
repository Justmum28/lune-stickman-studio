"""Upload the finished video to the Hugging Face dataset.

Uses the HF_TOKEN and HF_DATASET workflow secrets. Returns the public
resolve URL of the uploaded file, which is written back to Firestore so
the front end can preview it and copy the link.
"""

import os

from huggingface_hub import HfApi


def upload_video(local_path, remote_name):
    token = os.environ.get("HF_TOKEN")
    dataset = os.environ.get("HF_DATASET")
    if not token or not dataset:
        raise RuntimeError("HF_TOKEN and HF_DATASET secrets are required.")
    api = HfApi(token=token)
    api.upload_file(
        path_or_fileobj=local_path,
        path_in_repo=remote_name,
        repo_id=dataset,
        repo_type="dataset",
    )
    return (f"https://huggingface.co/datasets/{dataset}"
            f"/resolve/main/{remote_name}")
