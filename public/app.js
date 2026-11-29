// Lune Stickman Studio — front end.
//
// Data model in Firestore (nothing is stored on the device):
//   users/{uid}/settings/main   NVIDIA key, chosen model, voice sample info
//   users/{uid}/jobs/{jobId}    one document per video job; the GitHub
//                               Actions pipeline updates status, progress,
//                               log lines and the final videoUrl on it, and
//                               this page listens live (Logs tab).
// Voice samples are uploaded to Firebase Storage at
//   users/{uid}/voice/sample.<ext>
// and only their path/metadata are recorded in the settings document.

import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import {
  getAuth, GoogleAuthProvider, signInWithPopup, signOut, onAuthStateChanged
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import {
  getFirestore, doc, collection, addDoc, setDoc, getDoc, onSnapshot,
  query, orderBy, serverTimestamp
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js";
import {
  getStorage, ref as storageRef, uploadBytes, getDownloadURL
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-storage.js";
import { firebaseConfig } from "./firebase-config.js";

const NVIDIA_MODELS_URL = "https://integrate.api.nvidia.com/v1/models";
const MIN_VOICE_SECONDS = 10;

const app = initializeApp(firebaseConfig);
const auth = getAuth(app);
const db = getFirestore(app);
const storage = getStorage(app);

const $ = (id) => document.getElementById(id);
let currentUser = null;
let unsubscribeJobs = null;

// ---------- Auth ----------

$("sign-in-btn").addEventListener("click", async () => {
  try {
    await signInWithPopup(auth, new GoogleAuthProvider());
  } catch (err) {
    alert("Sign-in failed: " + err.message);
  }
});

$("sign-out-btn").addEventListener("click", () => signOut(auth));

onAuthStateChanged(auth, (user) => {
  currentUser = user;
  $("signed-out-view").classList.toggle("hidden", !!user);
  $("app-view").classList.toggle("hidden", !user);
  $("user-area").classList.toggle("hidden", !user);
  if (user) {
    $("user-name").textContent = user.displayName || user.email;
    $("user-photo").src = user.photoURL || "";
    loadSettings();
    watchJobs();
  } else if (unsubscribeJobs) {
    unsubscribeJobs();
    unsubscribeJobs = null;
  }
});

// ---------- Tabs ----------

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    ["studio", "logs", "settings"].forEach((name) => {
      $("tab-" + name).classList.toggle("hidden", name !== btn.dataset.tab);
    });
  });
});

// ---------- Firestore helpers ----------

const settingsDoc = () => doc(db, "users", currentUser.uid, "settings", "main");
const jobsCol = () => collection(db, "users", currentUser.uid, "jobs");

// ---------- Studio tab: create a job ----------

$("job-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const settingsSnap = await getDoc(settingsDoc());
  const settings = settingsSnap.exists() ? settingsSnap.data() : {};
  if (!settings.nvidiaApiKey || !settings.nvidiaModel) {
    $("job-form-note").textContent =
      "First add your NVIDIA API key and pick a model in the Settings tab.";
    return;
  }
  const title = $("job-title").value.trim();
  const durationSec = parseInt($("job-duration").value, 10);
  await addDoc(jobsCol(), {
    title,
    durationSec,
    status: "queued",
    progress: 0,
    stage: "Queued",
    log: ["Job created in the Studio. Waiting for the studio engine to pick it up."],
    videoUrl: "",
    error: "",
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp()
  });
  $("job-title").value = "";
  $("job-form-note").textContent =
    "Job created. Watch it live in the Logs tab.";
});

// ---------- Logs tab + video list: live from Firestore ----------

function watchJobs() {
  if (unsubscribeJobs) unsubscribeJobs();
  const q = query(jobsCol(), orderBy("createdAt", "desc"));
  unsubscribeJobs = onSnapshot(q, (snap) => {
    const jobs = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
    renderJobs(jobs);
    renderVideos(jobs);
  });
}

function badgeClass(status) {
  if (status === "done") return "badge done";
  if (status === "failed") return "badge failed";
  if (status === "queued") return "badge";
  return "badge running";
}

function renderJobs(jobs) {
  const box = $("job-list");
  if (!jobs.length) {
    box.innerHTML = '<p class="note">No jobs yet. Create one in the Studio tab.</p>';
    return;
  }
  box.innerHTML = "";
  for (const job of jobs) {
    const el = document.createElement("div");
    el.className = "job";
    const lines = (job.log || []).map((l) => `<li>${escapeHtml(l)}</li>`).join("");
    el.innerHTML = `
      <div class="job-head">
        <span class="job-title">${escapeHtml(job.title || "")}</span>
        <span class="${badgeClass(job.status)}">${escapeHtml(job.status || "")}</span>
      </div>
      <div class="progress"><div style="width:${job.progress || 0}%"></div></div>
      <div class="note">${escapeHtml(job.stage || "")} · ${job.progress || 0}%</div>
      <ul class="log-lines">${lines}</ul>
      ${job.error ? `<p class="note">Error: ${escapeHtml(job.error)}</p>` : ""}`;
    box.appendChild(el);
  }
}

function renderVideos(jobs) {
  const box = $("video-list");
  const done = jobs.filter((j) => j.status === "done" && j.videoUrl);
  if (!done.length) {
    box.innerHTML = '<p class="note">No videos yet.</p>';
    return;
  }
  box.innerHTML = "";
  for (const job of done) {
    const el = document.createElement("div");
    el.className = "video-card";
    el.innerHTML = `
      <div class="job-head">
        <span class="job-title">${escapeHtml(job.title || "")}</span>
        <a href="${job.videoUrl}" target="_blank" rel="noopener">Copy/open link</a>
      </div>
      <video controls preload="metadata" src="${job.videoUrl}"></video>`;
    box.appendChild(el);
  }
}

// ---------- Settings tab: NVIDIA key + model ----------

async function loadSettings() {
  const snap = await getDoc(settingsDoc());
  if (!snap.exists()) return;
  const s = snap.data();
  if (s.nvidiaApiKey) $("nvidia-key").value = s.nvidiaApiKey;
  if (s.nvidiaModel) {
    const sel = $("nvidia-model");
    sel.innerHTML = "";
    const opt = document.createElement("option");
    opt.value = s.nvidiaModel;
    opt.textContent = s.nvidiaModel;
    sel.appendChild(opt);
    sel.value = s.nvidiaModel;
  }
  if (s.voiceSampleName) {
    $("voice-note").textContent = "Current voice sample: " + s.voiceSampleName;
  }
}

// Built-in model list, used when the browser cannot fetch the live list
// from NVIDIA (the models endpoint does not allow cross-origin browser
// calls from this site, so the fetch fails with "Failed to fetch").
// Verified against NVIDIA's live catalogue on 29 November 2026: the
// older Llama instruct models (3.1 / 3.3) have been retired from the
// hosted endpoint and return 410 Gone, so they are not listed here.
const FALLBACK_MODELS = [
  "mistralai/mistral-large-4-1t-a52b",
  "moonshotai/kimi-k3.1-pro",
  "nvidia/nemotron-3-ultra-550b-a55b",
  "google/gemma-3-12b-it",
  "minimaxai/minimax-m3.1-flash",
  "z-ai/glm-5.3-flash",
  "nvidia/nemotron-3.5-lightning-30b-a3b",
  "google/gemma-3-4b-it"
];

$("load-models-btn").addEventListener("click", async () => {
  const key = $("nvidia-key").value.trim();
  if (!key) {
    $("models-note").textContent = "Paste your NVIDIA API key first.";
    return;
  }
  $("models-note").textContent = "Loading models...";
  try {
    const res = await fetch(NVIDIA_MODELS_URL, {
      headers: { "Authorization": "Bearer " + key }
    });
    if (!res.ok) throw new Error("NVIDIA API returned " + res.status);
    const data = await res.json();
    const sel = $("nvidia-model");
    const previous = sel.value;
    sel.innerHTML = "";
    for (const m of data.data || []) {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = m.id;
      sel.appendChild(opt);
    }
    if (previous) sel.value = previous;
    $("models-note").textContent =
      "Loaded " + sel.options.length + " models. Pick one and save.";
  } catch (err) {
    const sel = $("nvidia-model");
    const previous = sel.value;
    sel.innerHTML = "";
    for (const id of FALLBACK_MODELS) {
      const opt = document.createElement("option");
      opt.value = id;
      opt.textContent = id;
      sel.appendChild(opt);
    }
    if (previous) sel.value = previous;
    $("models-note").textContent =
      "The live model list could not be loaded in the browser, so the " +
      "built-in list is shown instead. Pick one and save.";
  }
});

$("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await setDoc(settingsDoc(), {
    nvidiaApiKey: $("nvidia-key").value.trim(),
    nvidiaModel: $("nvidia-model").value,
    updatedAt: serverTimestamp()
  }, { merge: true });
  $("settings-note").textContent = "Settings saved to your account.";
});

// ---------- Settings tab: voice sample upload ----------

$("voice-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = $("voice-file").files[0];
  if (!file) {
    $("voice-note").textContent = "Choose an audio file first.";
    return;
  }
  const seconds = await audioDuration(file);
  if (seconds && seconds < MIN_VOICE_SECONDS) {
    $("voice-note").textContent =
      "That sample is about " + Math.round(seconds) +
      " seconds. Please upload at least " + MIN_VOICE_SECONDS + " seconds.";
    return;
  }
  const ext = (file.name.split(".").pop() || "wav").toLowerCase();
  const path = "users/" + currentUser.uid + "/voice/sample." + ext;
  $("voice-note").textContent = "Uploading...";
  await uploadBytes(storageRef(storage, path), file);
  const url = await getDownloadURL(storageRef(storage, path));
  await setDoc(settingsDoc(), {
    voiceSamplePath: path,
    voiceSampleUrl: url,
    voiceSampleName: file.name,
    voiceSampleSeconds: seconds || null,
    updatedAt: serverTimestamp()
  }, { merge: true });
  $("voice-note").textContent =
    "Voice sample saved: " + file.name + ". It will be used to clone your voice.";
});

function audioDuration(file) {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const audio = new Audio();
    audio.preload = "metadata";
    audio.onloadedmetadata = () => {
      URL.revokeObjectURL(url);
      resolve(audio.duration);
    };
    audio.onerror = () => {
      URL.revokeObjectURL(url);
      resolve(null);
    };
    audio.src = url;
  });
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}
