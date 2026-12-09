"""Fully automatic parts pipeline probe (v2).

Usage: python3 -I pipeline.py <input_image> <run_dir>

Steps:
  0 normalize: flatten alpha, pad to the nearest supported aspect ratio, cap size
  1 analyze (gemini-4-neon): riggable?, parts present, head box, keypoints
  2 generate parts (nano banana 3): big parts on full canvas, face parts on an upscaled head crop
  3 key out background (auto key color), despill, paste head-crop parts back
  4 recompose and score against the input
"""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gem

IMG_MODEL = os.environ.get("IMG_MODEL", "gemini-nano-banana-3")
LLM_MODEL = os.environ.get("LLM_MODEL", "gemini-4-neon")
RATIOS = {"1:1": 1, "2:3": 2 / 3, "3:2": 1.5, "3:4": 0.75, "4:3": 4 / 3, "4:5": 0.8, "5:4": 1.25, "9:16": 9 / 16, "16:9": 16 / 9}
BG = (224, 224, 224)
MAXSIDE = 2048

src, run = sys.argv[1], sys.argv[2]
os.makedirs(f"{run}/parts", exist_ok=True)
os.makedirs(f"{run}/keyed", exist_ok=True)
log = open(f"{run}/log.txt", "a")


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    log.write(s + "\n"); log.flush()


T0 = time.time()
REKEY = os.environ.get("REKEY") == "1"

# ---------- 0 normalize ----------
im = Image.open(src)
if im.mode in ("RGBA", "LA", "P"):
    im = im.convert("RGBA")
    flat = Image.new("RGB", im.size, BG)
    flat.paste(im, mask=im.split()[-1])
    im = flat
else:
    im = im.convert("RGB")
w, h = im.size
r = w / h
ratio = min(RATIOS, key=lambda k: abs(np.log(RATIOS[k] / r)))
R = RATIOS[ratio]
if R > r:
    W2, H2 = round(h * R), h
else:
    W2, H2 = w, round(w / R)
# pad with edge-median color so the frame looks natural
edge = np.concatenate([np.asarray(im)[0], np.asarray(im)[-1], np.asarray(im)[:, 0], np.asarray(im)[:, -1]])
padc = tuple(int(x) for x in np.median(edge, axis=0))
canvas = Image.new("RGB", (W2, H2), padc)
canvas.paste(im, ((W2 - w) // 2, (H2 - h) // 2))
s = min(1.0, MAXSIDE / max(W2, H2))
if s < 1:
    canvas = canvas.resize((round(W2 * s), round(H2 * s)), Image.LANCZOS)
canvas.save(f"{run}/input.png")
W, H = canvas.size
base = np.asarray(canvas).astype(np.float32)
say(f"[0] input {w}x{h} -> {W}x{H} ratio {ratio}")

# auto key color: pick the candidate farthest from all image colors (5th percentile distance)
cands = {"magenta": (255, 0, 255), "green": (0, 255, 0), "blue": (0, 0, 255)}
px = base.reshape(-1, 3)[:: max(1, (W * H) // 200000)]
keyname = max(cands, key=lambda k: np.percentile(np.linalg.norm(px - np.array(cands[k]), axis=1), 1))
KEY = np.array(cands[keyname], np.float32)
hexkey = "#%02X%02X%02X" % tuple(cands[keyname])
say(f"[0] key color {keyname} {hexkey}")

# ---------- 1 analyze ----------
APROMPT = """You are rigging a 2D character for a Live2D-style puppet (a single front-ish view, parts deformed by meshes). Analyze the image.
Return JSON:
{"riggable": bool, "reason": str, "view": "front|three_quarter|side", "framing": "head|bust|upper_body|full_body",
 "head_box": [x0,y0,x1,y1]  // box tightly containing the whole head INCLUDING all hair near the head, hats/helmets, ears,
 "parts": [{"id": str, "desc": str}],
 "keypoints": {"head_pivot":[x,y], "eye_left_center":[x,y], "eye_right_center":[x,y], "mouth_center":[x,y], "neck_base":[x,y], "chest_center":[x,y]}}
Choose parts ONLY from this catalog, and only those present:
 back_hair (hair mass behind the head), hair_tail_left, hair_tail_right (twin tails / long side strands that can sway independently), ponytail,
 body (torso, arms, hands, clothes, neck), face_base (face skin and ears), eye_left, eye_right, brows, mouth, front_hair (bangs and side locks),
 headwear (hat/helmet/hood), glasses, front_object (hands or objects that are IN FRONT of the face or hair, e.g. hands holding hood strings),
 back_object (props carried or held that are mostly BEHIND or beside the body, e.g. a rifle on the back, a staff, a sword, a bag),
 background (ONLY if the background is a scene or has effects, not a flat or near-flat color).
"left" means the character's own left (viewer's right). "desc" is a short visual description usable in an image-editing prompt.
All coordinates normalized 0..1 of the full image (x by width, y by height)."""
if REKEY:
    j, t = json.load(open(f"{run}/analysis.json")), 0
else:
    j, u, t = gem.gen_json(LLM_MODEL, APROMPT, [f"{run}/input.png"])
    json.dump(j, open(f"{run}/analysis.json", "w"), indent=1, ensure_ascii=False)
say(f"[1] analyze {t}s riggable={j.get('riggable')} view={j.get('view')} framing={j.get('framing')} parts={[p['id'] for p in j['parts']]}")
say(f"    reason: {j.get('reason')}")

# head crop box: square around head_box with margin, clamped
x0, y0, x1, y1 = j["head_box"]
cx, cy = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H
side = max((x1 - x0) * W, (y1 - y0) * H) * 1.25
side = min(side, W, H)
hx0 = int(np.clip(cx - side / 2, 0, W - side)); hy0 = int(np.clip(cy - side / 2, 0, H - side))
HB = (hx0, hy0, hx0 + int(side), hy0 + int(side))
canvas.crop(HB).resize((2048, 2048), Image.LANCZOS).save(f"{run}/head.png")
say(f"[1] head crop {HB} ({int(side)}px -> 2048)")

# ---------- 2 generate ----------
COMMON = (
    "This is a layer-separation task for a 2D puppet rig. Output an image with EXACTLY the same canvas, framing, "
    "character position, scale and art style as the input. Do not move, resize, redraw or restyle anything. "
    "Keep ONLY the requested part, painted exactly as it appears in the input. Where the requested part is hidden "
    "behind other parts, complete the hidden area plausibly in the same style so the part is whole. "
    f"Fill every other pixel (background, and all other parts) with a single flat pure color {hexkey}, "
    "no shadows, no gradients, no outline glow."
)
present = {p["id"]: p.get("desc", "") for p in j["parts"]}
SPECIAL = {
    "face_base": "the bare face skin and ears only. Remove eyes, eyelashes, eyebrows, mouth and any glasses, and paint blank smooth skin there "
                 "(keep blush and nose). Remove all hair and headwear, and complete the forehead skin that was under the bangs.",
    "body": "neck, torso, arms, hands and clothes. Remove the head, all hair, and objects in front; complete the clothes and shoulders hidden under the hair.",
    "back_hair": "only the hair mass behind the head (scalp back side), without separate tails/ponytails, without bangs and side locks; "
                 "complete the part hidden behind the face.",
    "eyes_closed": "both eyes CLOSED: draw the character's two eyes gently closed (curved upper-lid lash lines at the same position as the open eyes). No eyebrows, no skin, no shadow or blush around them, nothing else.",
    "mouth_open": "the mouth OPEN as if saying 'ah', same position and proportion as the current mouth, nothing else.",
}
HEAD_PARTS = {"face_base", "eyes", "brows", "mouth", "eyes_closed", "mouth_open", "glasses"}
SPECIAL["eyes"] = "both eyes (whites, irises, highlights and eyelashes of BOTH eyes), nothing else."
SPECIAL["background"] = "the background scene only. Remove the character and everything she holds, and repaint the hidden background naturally so it is complete. Here, do NOT use a flat key color; output the full background."
SPECIAL["back_object"] = (present.get("back_object", "") + ". Only these objects; remove the character; complete the parts hidden behind the character.")
names = [x for x in present if x not in ("eye_left", "eye_right")]
if "eye_left" in present or "eye_right" in present:
    names.append("eyes")
jobs = []
for pid in names + ["eyes_closed", "mouth_open"]:
    desc = SPECIAL.get(pid) or present.get(pid) or pid
    jobs.append((pid, "head" if pid in HEAD_PARTS else "full", f"Requested part: {pid} = {desc}"))


def gen(job):
    pid, where, text = job
    inp = f"{run}/head.png" if where == "head" else f"{run}/input.png"
    asp = "1:1" if where == "head" else ratio
    err = ""
    for attempt in range(3):
        try:
            _, usage, t = gem.gen_image(IMG_MODEL, COMMON + "\n" + text, [inp], out=f"{run}/parts/{pid}.png", aspect=asp, size="2K")
            return pid, "ok", t, attempt
        except Exception as e:
            err = str(e)[:200]
            time.sleep(8)
    return pid, "FAIL " + err, 0, attempt


t2 = time.time()
if REKEY:
    results = json.load(open(f"{run}/summary.json"))["results"]
else:
    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(gen, jobs))
for r_ in results:
    say("[2]", *r_)
say(f"[2] generation wall {time.time() - t2:.0f}s, {len(jobs)} parts")

# ---------- 3 key + despill + place ----------


def key(a):
    # green-screen style: alpha from how much the key channel(s) exceed the others,
    # then unmix the key color out of semi-transparent pixels.
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    if keyname == "green":
        excess = g - np.maximum(r, b)
    elif keyname == "magenta":
        excess = np.minimum(r, b) - g
    else:
        excess = b - np.maximum(r, g)
    alpha = 1 - np.clip(excess / 120, 0, 1)
    al = np.maximum(alpha, 1e-3)[..., None]
    fg = np.clip((a - (1 - al) * KEY) / al, 0, 255)
    # final despill: key channel may not exceed the others
    if keyname == "green":
        fg[..., 1] = np.minimum(fg[..., 1], np.maximum(fg[..., 0], fg[..., 2]))
    elif keyname == "magenta":
        sp = np.maximum(np.minimum(fg[..., 0], fg[..., 2]) - fg[..., 1], 0)
        fg[..., 0] -= sp
        fg[..., 2] -= sp
    else:
        fg[..., 2] = np.minimum(fg[..., 2], np.maximum(fg[..., 0], fg[..., 1]))
    alpha = np.where(alpha < 0.04, 0, alpha)
    return fg, alpha


stats = {}
pixcount = {}
for pid, where, _ in jobs:
    f = f"{run}/parts/{pid}.png"
    if not os.path.exists(f):
        continue
    p = Image.open(f).convert("RGB")
    if pid == "background":
        p.resize((W, H), Image.LANCZOS).convert("RGBA").save(f"{run}/keyed/{pid}.png")
        stats[pid] = 1.0; pixcount[pid] = W * H
        continue
    if where == "head":
        p = p.resize((HB[2] - HB[0], HB[3] - HB[1]), Image.LANCZOS)
        a = np.asarray(p).astype(np.float32)
        fg, al = key(a)
        FG = np.zeros((H, W, 3), np.float32); AL = np.zeros((H, W), np.float32)
        FG[HB[1]:HB[3], HB[0]:HB[2]] = fg; AL[HB[1]:HB[3], HB[0]:HB[2]] = al
    else:
        size_ok = p.size == (W, H)
        if not size_ok and abs(p.size[0] / p.size[1] - W / H) > 0.01:
            say(f"[3] {pid} aspect {p.size} != {(W, H)}, resized anyway")
        if not size_ok:
            p = p.resize((W, H), Image.LANCZOS)
        FG, AL = key(np.asarray(p).astype(np.float32))
    stats[pid] = float((AL > 0.5).mean())
    pixcount[pid] = int((AL > 0.5).sum())
    Image.fromarray(np.dstack([FG, AL * 255]).astype(np.uint8), "RGBA").save(f"{run}/keyed/{pid}.png")
if os.path.exists(f"{run}/keyed/eyes.png"):
    kp = j["keypoints"]
    midx = int((kp["eye_left_center"][0] + kp["eye_right_center"][0]) / 2 * W)
    E = np.asarray(Image.open(f"{run}/keyed/eyes.png")).copy()
    L, R = E.copy(), E.copy()
    L[:, :midx, 3] = 0   # character's left eye = image right half
    R[:, midx:, 3] = 0
    Image.fromarray(L, "RGBA").save(f"{run}/keyed/eye_left.png")
    Image.fromarray(R, "RGBA").save(f"{run}/keyed/eye_right.png")
    for k_, A_ in (("eye_left", L), ("eye_right", R)):
        pixcount[k_] = int((A_[..., 3] > 128).sum()); stats[k_] = pixcount[k_] / (W * H)
    del stats["eyes"], pixcount["eyes"]
say("[3] coverage", {k: round(v, 4) for k, v in stats.items()})
empty = [k for k, v in pixcount.items() if v < 20]
if empty:
    say("[3] EMPTY parts:", empty)

# ---------- 4 recompose + score ----------
ORDER = ["background", "back_object", "hair_tail_left", "hair_tail_right", "ponytail", "back_hair", "body", "face_base", "eye_left", "eye_right",
         "brows", "mouth", "glasses", "front_hair", "headwear", "front_object"]


def compose(layers):
    c = Image.new("RGBA", (W, H), padc + (255,))
    for l in layers:
        if os.path.exists(f"{run}/keyed/{l}.png"):
            c = Image.alpha_composite(c, Image.open(f"{run}/keyed/{l}.png"))
    return c.convert("RGB")


rec = compose([l for l in ORDER if l in stats])
rec.save(f"{run}/recomposed.png")
alt = [("eyes_closed" if l in ("eye_left", "eye_right") else "mouth_open" if l == "mouth" else l) for l in ORDER if l in stats]
alt = list(dict.fromkeys(alt))
compose(alt).save(f"{run}/expr.png")
ra = np.asarray(rec).astype(np.float32)
union = np.zeros((H, W), bool)
for l in [x for x in stats if x != "background"]:
    union |= np.asarray(Image.open(f"{run}/keyed/{l}.png"))[..., 3] > 128
d = np.abs(ra - base).mean(axis=2)
score = {"mad_in_character": round(float(d[union].mean()), 2), "pct_pixels_off_gt40": round(float((d[union] > 40).mean() * 100), 2),
         "character_coverage": round(float(union.mean()), 3)}
say("[4] score", score)

# review sheet: input | recomposed | expression | head crops
def th(img, box=None, wmax=520, hmax=700):
    if box:
        img = img.crop(box)
    img = img.copy(); img.thumbnail((wmax, hmax)); return img
row1 = [th(canvas), th(rec), th(Image.open(f"{run}/expr.png"))]
row2 = [th(canvas, HB, 520, 520), th(rec, HB, 520, 520), th(Image.open(f"{run}/expr.png"), HB, 520, 520)]
sheet = Image.new("RGB", (1560, 700 + 540), "white")
for i, t_ in enumerate(row1):
    sheet.paste(t_, (i * 520, 0))
for i, t_ in enumerate(row2):
    sheet.paste(t_, (i * 520, 710))
sheet.save(f"{run}/review.jpg", quality=88)
json.dump({"ratio": ratio, "key": keyname, "head_box": HB, "results": results, "coverage": stats, "score": score,
           "total_s": round(time.time() - T0)}, open(f"{run}/summary.json", "w"), indent=1)
say(f"[done] total {time.time() - T0:.0f}s")
