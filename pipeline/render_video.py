"""Stickman renderer, following the Opuscar approach from the class:
one stick figure on plain cream paper, ink lines, one red-orange accent,
a short caption under each scene. Frames are drawn with PIL and encoded
with ffmpeg; simple sound effects are synthesised and mixed under the
voiceover.

House style (Lune Stickman Studio):
  paper  #F3F0EA   ink  #24242C   accent  #EB4A2A
Vertical 1080x1920, the studio's standard format.
"""

import math
import os
import subprocess

from PIL import Image, ImageDraw, ImageFont

PAPER = (243, 240, 234)
INK = (36, 36, 44)
ACCENT = (235, 74, 42)
W, H = 1080, 1920
FPS = 24
GROUND_Y = 1420


def _font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _limb(draw, joint, length, angle_deg, width=16):
    rad = math.radians(angle_deg)
    end = (joint[0] + length * math.sin(rad), joint[1] + length * math.cos(rad))
    draw.line([joint, end], fill=INK, width=width)
    return end


# Pose = joint angles (degrees, 0 = straight down, + = forward swing).
# (arm_front, arm_back, leg_front, leg_back, lean, bob)
POSES = {
    "stand":     (10, -10, 5, -5, 0, 0),
    "walk":      (35, -35, 30, -30, 4, 6),
    "run":       (60, -60, 55, -45, 14, 10),
    "jump":      (-150, -120, 40, -20, 0, -160),
    "sit":       (20, -5, 85, 80, 0, 130),
    "point":     (-85, -10, 5, -5, 0, 0),
    "wave":      (-165, -10, 5, -5, 0, 0),
    "think":     (-40, -130, 5, -5, 0, 0),
    "celebrate": (-160, -170, 10, -10, 0, -30),
    "fall":      (-60, -100, 30, -60, 70, 60),
}


def draw_figure(draw, cx, pose_name, t):
    """Draw one stick figure centred at x=cx. t is 0..1 within the scene,
    used to animate swings and the wave."""
    arm_f, arm_b, leg_f, leg_b, lean, bob = POSES.get(pose_name,
                                                     POSES["stand"])
    if pose_name in ("walk", "run"):
        swing = math.sin(t * math.pi * 4)
        arm_f, arm_b = arm_f * swing, arm_b * swing
        leg_f, leg_b = leg_f * swing, leg_b * swing
        bob = abs(math.sin(t * math.pi * 4)) * bob
    if pose_name == "wave":
        arm_f = -165 + math.sin(t * math.pi * 6) * 25
    hip = (cx, GROUND_Y - 330 + bob)
    neck = (hip[0] + lean * 2.2, hip[1] - 300)
    head_r = 78
    head = (neck[0], neck[1] - head_r - 8)
    draw.ellipse([head[0] - head_r, head[1] - head_r,
                  head[0] + head_r, head[1] + head_r],
                 outline=INK, width=14)
    # Smile and eyes.
    draw.ellipse([head[0] - 30, head[1] - 18, head[0] - 14, head[1] - 2],
                 fill=INK)
    draw.ellipse([head[0] + 14, head[1] - 18, head[0] + 30, head[1] - 2],
                 fill=INK)
    draw.arc([head[0] - 34, head[1] - 6, head[0] + 34, head[1] + 44],
             start=15, end=165, fill=INK, width=9)
    draw.line([hip, neck], fill=INK, width=18)          # body
    _limb(draw, neck, 235, arm_f)                        # front arm
    _limb(draw, neck, 235, arm_b)                        # back arm
    knee_f = _limb(draw, hip, 190, leg_f)                # front thigh
    _limb(draw, knee_f, 190, leg_f * 0.35)               # front shin
    knee_b = _limb(draw, hip, 190, leg_b)                # back thigh
    _limb(draw, knee_b, 190, leg_b * 0.35)               # back shin
    return head


def draw_prop(draw, prop, cx, head):
    """Draw one simple prop in the accent colour, named by the storyboard."""
    if not prop:
        return
    p = prop.lower()
    x, gy = cx + 330, GROUND_Y
    if "ball" in p:
        draw.ellipse([x - 70, gy - 140, x + 70, gy], outline=ACCENT, width=12)
    elif "book" in p:
        draw.rectangle([x - 90, gy - 120, x + 90, gy - 10], outline=ACCENT,
                       width=12)
        draw.line([x, gy - 120, x, gy - 10], fill=ACCENT, width=8)
    elif "tree" in p:
        draw.line([x, gy, x, gy - 260], fill=INK, width=16)
        draw.ellipse([x - 130, gy - 470, x + 130, gy - 210],
                     outline=ACCENT, width=12)
    elif "box" in p or "gift" in p:
        draw.rectangle([x - 100, gy - 160, x + 100, gy], outline=ACCENT,
                       width=12)
        draw.line([x, gy - 160, x, gy], fill=ACCENT, width=8)
    elif "sun" in p:
        draw.ellipse([x - 80, 180, x + 80, 340], outline=ACCENT, width=12)
    elif "car" in p:
        draw.rectangle([x - 180, gy - 150, x + 180, gy - 60],
                       outline=ACCENT, width=12)
        draw.ellipse([x - 130, gy - 70, x - 50, gy + 10], outline=INK,
                     width=10)
        draw.ellipse([x + 50, gy - 70, x + 130, gy + 10], outline=INK,
                     width=10)
    else:
        # Generic prop: a labelled accent sign.
        draw.rectangle([x - 110, gy - 200, x + 110, gy - 90],
                       outline=ACCENT, width=10)
        f = _font(44)
        draw.text((x, gy - 145), prop[:10], fill=ACCENT, font=f,
                  anchor="mm")


def render_scene_frames(scene, frames_dir, start_idx):
    """Render one scene's frames; returns the next frame index."""
    seconds = float(scene.get("seconds", 4))
    count = max(1, int(seconds * FPS))
    caption = scene.get("caption", "")
    pose = scene.get("pose", "stand")
    prop = scene.get("prop", "")
    for i in range(count):
        t = i / count
        img = Image.new("RGB", (W, H), PAPER)
        draw = ImageDraw.Draw(img)
        draw.line([(0, GROUND_Y), (W, GROUND_Y)], fill=INK, width=6)
        cx = 420 if prop else W // 2
        head = draw_figure(draw, cx, pose, t)
        draw_prop(draw, prop, cx, head)
        if caption:
            f = _font(58)
            draw.multiline_text((W // 2, 1640), caption, fill=INK, font=f,
                                anchor="ma", align="center", spacing=10)
        img.save(os.path.join(frames_dir, f"frame_{start_idx + i:06d}.png"))
    return start_idx + count


def make_sfx(path, kind="pop", seconds=0.35):
    """Synthesise a simple sound effect with ffmpeg."""
    if kind == "whoosh":
        src = "anoisesrc=d={}:c=white:a=0.25".format(seconds)
        filt = "afade=t=in:st=0:d=0.1,afade=t=out:st=0.15:d=0.2,lowpass=f=900"
    else:  # pop
        src = "sine=frequency=520:duration={}".format(seconds)
        filt = "afade=t=out:st=0.05:d=0.25"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", src, "-af", filt, path],
        capture_output=True, check=True)


def render_video(scenes, voiceover_wav, out_mp4, work_dir, log=print):
    """Render all scenes, then encode with voiceover + scene-change SFX."""
    frames_dir = os.path.join(work_dir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    idx = 0
    scene_starts = []
    total_seconds = 0.0
    for scene in scenes:
        scene_starts.append(total_seconds)
        total_seconds += float(scene.get("seconds", 4))
        idx = render_scene_frames(scene, frames_dir, idx)
    log(f"Rendered {idx} frames across {len(scenes)} scenes "
        f"({total_seconds:.1f}s of picture).")

    silent_mp4 = os.path.join(work_dir, "silent.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-framerate", str(FPS), "-i",
         os.path.join(frames_dir, "frame_%06d.png"),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", silent_mp4],
        capture_output=True, check=True)

    # Sound effects at each scene change (except the first).
    sfx_path = os.path.join(work_dir, "sfx.wav")
    inputs = ["-i", silent_mp4, "-i", voiceover_wav]
    filters = ["[1:a]volume=1.0[voice]"]
    labels = ["[voice]"]
    for n, start in enumerate(scene_starts[1:], start=1):
        sfx_file = os.path.join(work_dir, f"sfx_{n}.wav")
        make_sfx(sfx_file, kind="whoosh" if n % 2 else "pop")
        inputs += ["-i", sfx_file]
        delay_ms = int(start * 1000)
        filters.append(
            f"[{n + 1}:a]adelay={delay_ms}|{delay_ms},volume=0.5[sfx{n}]")
        labels.append(f"[sfx{n}]")
    filters.append(
        "".join(labels) + f"amix=inputs={len(labels)}:normalize=0[aout]")
    subprocess.run(
        ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters),
         "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
         "-c:a", "aac", "-shortest", out_mp4],
        capture_output=True, check=True)
    log(f"Video encoded: {out_mp4}")
    return out_mp4
