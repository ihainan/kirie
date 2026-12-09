# Kirie Design

## Scope

Kirie turns a single character illustration into an animated, Live2D-style puppet that runs in the browser.
The user supplies a Gemini-compatible API endpoint and key, uploads an image, and receives a layered,
rigged model without manual steps.

Version 1 targets anime-style characters in a front or near-front view, framed from bust to full body.
It does not produce Live2D Cubism files (`.moc3`); the model format and the player are Kirie's own.

## Architecture

```
Browser (React + PixiJS)                     Backend (FastAPI)                       Gemini API
-------------------------                    ------------------                      ----------
Settings (base URL, key, models)  ──────▶    POST /api/connection/check   ──────▶    models.list
Upload image                      ──────▶    POST /api/jobs               ──────▶    analyze (LLM)
Progress view  ◀── SSE events ────────────   job worker (pipeline)        ──────▶    parts (image model, parallel)
Player (mesh deformation)         ◀───────   model.json + part PNGs
Regenerate one part               ──────▶    POST /api/jobs/{id}/parts/{part}/regenerate
```

The backend is stateless with respect to credentials: the API key travels with each request that needs it,
is held in memory only while the job runs, and is never written to disk or logs.

## Pipeline

The reference implementation is `research/probe/pipeline.py`. It was validated on five illustrations of
different styles (cel-shaded anime, classic manga, low-resolution screenshot, semi-realistic painting).

| Step | Model | Description |
|---|---|---|
| Normalize | none | Flatten transparency onto a light background, pad to the nearest aspect ratio the image model supports, cap the long side at 2048 px |
| Key color | none | Choose green, magenta or blue, whichever is farthest from all colors in the image |
| Analyze | LLM (`gemini-4-neon`) | JSON: riggable or not with a reason, view, framing, head box, the parts present (from a fixed catalog), keypoints |
| Head crop | none | Square crop around the head box with 25% margin, upscaled to 2048 px; face parts are generated on it |
| Generate parts | Image model (`gemini-nano-banana-3`) | One request per part, four in parallel, up to three attempts each; each part is drawn on the same canvas over a flat key color, with occluded areas completed |
| Key out | none | Alpha from how far the key channel exceeds the other channels, unmixing of the key color, final despill |
| Place | none | Head-crop parts are scaled back into the canvas; the merged `eyes` layer is split at the midpoint between the eye keypoints |
| Score | none | Recompose all layers and compare with the input inside the character mask |

Lessons from validation that the implementation must keep:

- Generate both eyes as one `eyes` layer and split them by keypoints. Asked for one eye, the model confuses the character's left and right.
- Generate small facial parts (eyes, brows, mouth, closed eyes, open mouth, face base, glasses) on the upscaled head crop.
- Treat a part with fewer than 20 opaque pixels as empty and regenerate it once.
- The `background` part is not keyed. It is only requested when the analysis reports a non-flat background.

### Part catalog

| Part | Group | Notes |
|---|---|---|
| `background` | background | Scene with the character removed and completed |
| `back_object` | body | Props behind or beside the body (rifle, staff) |
| `hair_tail_left`, `hair_tail_right`, `ponytail` | head | Swaying hair with physics |
| `back_hair` | head | Hair mass behind the head |
| `body` | body | Neck, torso, arms, hands, clothes |
| `face_base` | head | Face skin and ears, with features removed |
| `eye_left`, `eye_right` | head | Split from `eyes` |
| `eyes_closed` | head | Variant shown while blinking |
| `brows` | head | |
| `mouth`, `mouth_open` | head | `mouth_open` is a variant |
| `glasses` | head | |
| `front_hair` | head | Bangs and side locks |
| `headwear` | head | Hat, helmet, hood |
| `front_object` | body | Hands or objects in front of the face |

"Left" always means the character's own left, which is the viewer's right.

Draw order, back to front: `background`, `back_object`, `hair_tail_left`, `hair_tail_right`, `ponytail`,
`back_hair`, `body`, `face_base`, `eye_left`, `eye_right`, `brows`, `mouth`, `glasses`, `front_hair`,
`headwear`, `front_object`.

## Model Format

A finished job is a directory, also downloadable as a zip:

```
model.json
parts/<part>.png        RGBA, cropped to the opaque bounding box plus a 4 px margin
preview.png             recomposed still image
input.png               normalized input
```

`model.json`:

```json
{
  "format": "kirie-model",
  "version": 1,
  "canvas": {"width": 1536, "height": 2048},
  "parts": [
    {"id": "front_hair", "file": "parts/front_hair.png", "rect": [x, y, w, h], "group": "head", "order": 13,
     "depth": 0.8, "variantOf": null}
  ],
  "keypoints": {"head_pivot": [x, y], "eye_left_center": [x, y], "eye_right_center": [x, y],
                "mouth_center": [x, y], "neck_base": [x, y], "chest_center": [x, y],
                "hair_tail_left_root": [x, y], "hair_tail_right_root": [x, y]},
  "headBox": [x0, y0, x1, y1],
  "physics": {"hair_tail_left": {"stiffness": 0.08, "damping": 0.9, "gravity": 0.6}}
}
```

Coordinates are canvas pixels. `variantOf` links `eyes_closed` to `["eye_left", "eye_right"]` and `mouth_open` to `"mouth"`.

## Player

Each part is a textured grid mesh (PixiJS `MeshPlane`, about one segment per 24 px, at most 40 × 40).
Every frame the player computes vertex positions from the parameters below.

| Parameter | Range | Effect |
|---|---|---|
| Head angle X | −30 … 30 | Horizontal turn. Head-group vertices shift by `sin(angle) × depth × radius`, scaled by a spherical falloff from the face center, so the face center moves more than the outline; the side turning away is compressed slightly |
| Head angle Y | −30 … 30 | Vertical nod, same method on the vertical axis |
| Head angle Z | −30 … 30 | In-plane tilt around the head pivot |
| Eye open (left, right) | 0 … 1 | Vertical scale of the eye around its center; below 0.4 the eye fades into `eyes_closed` |
| Brow | −1 … 1 | Vertical offset of the brows |
| Mouth open | 0 … 1 | Crossfade from `mouth` to `mouth_open` with a slight vertical stretch |
| Cheek | 0 … 1 | Procedural blush, two soft ellipses below the eyes |
| Body X | −10 … 10 | Lean; body vertices shear with weight increasing toward the neck, and the head group follows the neck |
| Body Z | −10 … 10 | Twist; small horizontal compression of one side of the body |
| Breath | 0 … 1 | Upper-body vertical scale around the waist; head group rises with it |
| Physics strength | 0 … 2 | Multiplier on hair sway |
| Hair sway | 0 … 1 | Amplitude of idle sway for hair tails and back hair |
| Wind | 0 … 1 | Constant sideways force with noise |

Depth per part, used by head angle X and Y: `back_hair` −0.5, hair tails −0.3, `face_base` 0.3,
eyes and brows and mouth 0.6, `glasses` 0.7, `front_hair` 0.8, `headwear` 0.7.

Hair physics: each tail is a damped spring pendulum pinned at its root keypoint (fallback: top center of its rect).
The tip offset is driven by head movement, body movement and wind; a vertex moves by the tip offset times
`(distance from root / length) ^ 1.5`.

Idle behavior, each switchable from the toolbar: pointer follow (head angle and body lean ease toward the pointer),
automatic blinking every 2–6 seconds, breathing, physics. "Show mesh" draws the grid wireframe.

Expressions set target parameter values: neutral, pouting (brows down, eyes 0.7), shy (cheek 1, eyes 0.8, slight tilt),
wink (left eye 0), surprised (eyes 1.15 scale, mouth 0.6, brows up), sleeping (both eyes 0, head tilt).
Motions are short timed curves: nod, head tilt, talk (mouth oscillation), breeze (wind ramp), hop (vertical bounce).

## Interface

One page with three states: settings and upload, progress, player.

- Settings: base URL (default `https://generativelanguage.googleapis.com/v1beta`), API key, image model
  (default `gemini-nano-banana-3`), analysis model (default `gemini-4-neon`), and a connection test that lists
  the models visible to the key. Stored in the browser only.
- Progress: the steps of the pipeline with elapsed time, and part thumbnails appearing as they complete.
  A failed part shows its error and a retry action. A non-riggable image shows the analysis reason before
  any image generation is spent.
- Player: canvas in the center, expressions and motions on one side, parameters and the part list on the other,
  toolbar on top. Each part in the list can be hidden or regenerated. Download exports the zip.
- Layout must work on phones (390 × 844), tablets (820 × 1180 and 1180 × 820) and desktops (1280–1920 wide).
  On phones the side panels become a tabbed bottom sheet.
- Interface languages: English and Simplified Chinese, following the browser, with a switch.

## Limits

- Turning beyond about 15 degrees exposes the 2D nature of the rig.
- Effects such as glows and particles are not separated and are lost.
- Semi-realistic styles get facial features slightly redrawn by the image model.
- Three-quarter views are rigged as front views.
