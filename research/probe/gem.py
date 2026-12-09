"""Minimal Gemini API helper for the Live2D-style parts probe."""
import base64, json, os, sys, time, urllib.request, urllib.error

BASE = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
KEY = os.environ["GEMINI_API_KEY"]


def call(model, parts, gen_cfg=None, timeout=300):
    body = {"contents": [{"role": "user", "parts": parts}]}
    if gen_cfg:
        body["generationConfig"] = gen_cfg
    req = urllib.request.Request(
        f"{BASE}/models/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": KEY},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:800]}")
    data["_elapsed"] = round(time.time() - t0, 1)
    return data


def img_part(path):
    mime = "image/png" if path.endswith(".png") else "image/jpeg"
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(open(path, "rb").read()).decode()}}


def gen_image(model, prompt, inputs=(), out=None, aspect=None, size=None):
    parts = [img_part(p) for p in inputs] + [{"text": prompt}]
    cfg = {"responseModalities": ["IMAGE"]}
    ic = {}
    if aspect:
        ic["aspectRatio"] = aspect
    if size:
        ic["imageSize"] = size
    if ic:
        cfg["imageConfig"] = ic
    d = call(model, parts, cfg)
    imgs, texts = [], []
    for c in d.get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            if "inlineData" in p:
                imgs.append(base64.b64decode(p["inlineData"]["data"]))
            elif "text" in p:
                texts.append(p["text"])
    if not imgs:
        raise RuntimeError(f"no image; finish={[c.get('finishReason') for c in d.get('candidates', [])]} text={texts} raw={json.dumps(d)[:600]}")
    if out:
        open(out, "wb").write(imgs[0])
    return out, d.get("usageMetadata"), d["_elapsed"]


def gen_json(model, prompt, inputs=()):
    parts = [img_part(p) for p in inputs] + [{"text": prompt}]
    d = call(model, parts, {"responseMimeType": "application/json"})
    txt = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"] if not p.get("thought"))
    return json.loads(txt), d.get("usageMetadata"), d["_elapsed"]
