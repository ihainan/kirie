"""Shared constants, catalog metadata, and validated prompts for Kirie."""

from __future__ import annotations

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_IMAGE_MODEL = "gemini-nano-banana-3"
DEFAULT_LLM_MODEL = "gemini-4-neon"

SUPPORTED_RATIOS: dict[str, float] = {
    "1:1": 1.0,
    "2:3": 2 / 3,
    "3:2": 1.5,
    "3:4": 0.75,
    "4:3": 4 / 3,
    "4:5": 0.8,
    "5:4": 1.25,
    "9:16": 9 / 16,
    "16:9": 16 / 9,
}

FLATTEN_BG: tuple[int, int, int] = (224, 224, 224)
MAX_SIDE = 2048
HEAD_CROP_SIZE = 2048
HEAD_CROP_MARGIN = 1.25
EMPTY_PIXEL_THRESHOLD = 20
CROP_MARGIN = 4
DUPLICATE_OVERLAP_THRESHOLD = 0.5
DUPLICATE_EDGE_BAND_PX = 6
DUPLICATE_COLOR_DIFF_THRESHOLD = 12.0
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
MAX_PART_CONCURRENCY = 4

KEY_CANDIDATES: dict[str, tuple[int, int, int]] = {
    "magenta": (255, 0, 255),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
}

PART_ORDER: list[str] = [
    "background",
    "back_object",
    "hair_tail_left",
    "hair_tail_right",
    "ponytail",
    "back_hair",
    "body",
    "face_base",
    "eye_left",
    "eye_right",
    "brows",
    "mouth",
    "glasses",
    "front_hair",
    "headwear",
    "front_object",
]

PART_ORDER_INDEX: dict[str, int] = {part: idx for idx, part in enumerate(PART_ORDER)}
PART_ORDER_INDEX["eyes_closed"] = PART_ORDER_INDEX["eye_right"]
PART_ORDER_INDEX["mouth_open"] = PART_ORDER_INDEX["mouth"]

PART_GROUP: dict[str, str] = {
    "background": "background",
    "back_object": "body",
    "hair_tail_left": "head",
    "hair_tail_right": "head",
    "ponytail": "head",
    "back_hair": "head",
    "body": "body",
    "face_base": "head",
    "eye_left": "head",
    "eye_right": "head",
    "eyes_closed": "head",
    "brows": "head",
    "mouth": "head",
    "mouth_open": "head",
    "glasses": "head",
    "front_hair": "head",
    "headwear": "head",
    "front_object": "body",
}

PART_DEPTH: dict[str, float] = {
    "background": 0.0,
    "back_object": 0.0,
    "hair_tail_left": -0.3,
    "hair_tail_right": -0.3,
    "ponytail": -0.3,
    "back_hair": -0.5,
    "body": 0.0,
    "face_base": 0.3,
    "eye_left": 0.6,
    "eye_right": 0.6,
    "eyes_closed": 0.6,
    "brows": 0.6,
    "mouth": 0.6,
    "mouth_open": 0.6,
    "glasses": 0.7,
    "front_hair": 0.8,
    "headwear": 0.7,
    "front_object": 0.0,
}

VARIANT_OF: dict[str, str | list[str] | None] = {
    "eyes_closed": ["eye_left", "eye_right"],
    "mouth_open": "mouth",
}

HAIR_PHYSICS_DEFAULTS: dict[str, dict[str, float]] = {
    "hair_tail_left": {"stiffness": 0.08, "damping": 0.9, "gravity": 0.6},
    "hair_tail_right": {"stiffness": 0.08, "damping": 0.9, "gravity": 0.6},
    "ponytail": {"stiffness": 0.08, "damping": 0.9, "gravity": 0.6},
    "back_hair": {"stiffness": 0.12, "damping": 0.9, "gravity": 0.35},
}

TAIL_ROOT_KEYPOINTS: dict[str, str] = {
    "hair_tail_left": "hair_tail_left_root",
    "hair_tail_right": "hair_tail_right_root",
    "ponytail": "ponytail_root",
}

HEAD_PARTS: frozenset[str] = frozenset(
    {
        "face_base",
        "eyes",
        "brows",
        "mouth",
        "eyes_closed",
        "mouth_open",
        "glasses",
    }
)

VALID_CATALOG_PARTS: frozenset[str] = frozenset(PART_GROUP.keys())

ANALYSIS_PROMPT = (
    "You are rigging a 2D character for a Live2D-style puppet "
    "(a single front-ish view, parts deformed by meshes). Analyze the image.\n"
    "Return JSON:\n"
    '{"riggable": bool, "reason": str, "view": "front|three_quarter|side", '
    '"framing": "head|bust|upper_body|full_body",\n'
    ' "head_box": [x0,y0,x1,y1]  // box tightly containing the whole head '
    "INCLUDING all hair near the head, hats/helmets, ears,\n"
    ' "parts": [{"id": str, "desc": str}],\n'
    ' "keypoints": {"head_pivot":[x,y], "eye_left_center":[x,y], '
    '"eye_right_center":[x,y], "mouth_center":[x,y], "neck_base":[x,y], '
    '"chest_center":[x,y]}}\n'
    "Choose parts ONLY from this catalog, and only those present:\n"
    " back_hair (hair mass behind the head), hair_tail_left, hair_tail_right "
    "(twin tails / long side strands that can sway independently), ponytail,\n"
    " body (torso, arms, hands, clothes, neck), face_base (face skin and ears), "
    "eye_left, eye_right, brows, mouth, front_hair (bangs and side locks),\n"
    " headwear (hat/helmet/hood), glasses, front_object (hands or objects that "
    "are IN FRONT of the face or hair, e.g. hands holding hood strings),\n"
    " back_object (props carried or held that are mostly BEHIND or beside the "
    "body, e.g. a rifle on the back, a staff, a sword, a bag),\n"
    " background (ONLY if the background is a scene or has effects, not a flat "
    "or near-flat color).\n"
    '"left" means the character\'s own left (viewer\'s right). "desc" is a short '
    "visual description usable in an image-editing prompt.\n"
    "All coordinates normalized 0..1 of the full image (x by width, y by height)."
)


def build_common_part_prompt(hex_key: str) -> str:
    """Return the validated common part separation prompt for the chosen key color."""
    return (
        "This is a layer-separation task for a 2D puppet rig. Output an image with EXACTLY the same canvas, framing, "
        "character position, scale and art style as the input. Do not move, resize, redraw or restyle anything. "
        "Keep ONLY the requested part, painted exactly as it appears in the input. Where the requested part is hidden "
        "behind other parts, complete the hidden area plausibly in the same style so the part is whole. "
        f"Fill every other pixel (background, and all other parts) with a single flat pure color {hex_key}, "
        "no shadows, no gradients, no outline glow."
    )


def build_special_descriptions(present: dict[str, str]) -> dict[str, str]:
    """Return validated per-part prompt descriptions."""
    return {
        "face_base": (
            "the bare face skin and ears only. Remove eyes, eyelashes, eyebrows, mouth and any glasses, "
            "and paint blank smooth skin there (keep blush and nose). Remove all hair and headwear, "
            "and complete the forehead skin that was under the bangs."
        ),
        "body": (
            "neck, torso, arms, hands and clothes. Remove the head, all hair, headwear "
            "(hoods count as headwear even when attached to clothing), front_object, and back_object; "
            "complete the clothes and shoulders hidden under them."
        ),
        "back_hair": (
            "only the hair mass behind the head (scalp back side), without headwear, without separate "
            "tails/ponytails, without bangs and side locks; complete the part hidden behind the face."
        ),
        "eyes_closed": (
            "both eyes CLOSED: draw the character's two eyes gently closed (curved upper-lid lash lines "
            "at the same position as the open eyes). No eyebrows, no skin, no shadow or blush around them, "
            "nothing else."
        ),
        "mouth_open": (
            "the mouth OPEN as if saying 'ah', same position and proportion as the current mouth, nothing else."
        ),
        "eyes": "both eyes (whites, irises, highlights and eyelashes of BOTH eyes), nothing else.",
        "background": (
            "the background scene only. Remove the character and everything she holds, and repaint the "
            "hidden background naturally so it is complete. Here, do NOT use a flat key color; "
            "output the full background."
        ),
        "back_object": (
            present.get("back_object", "")
            + ". Only these objects; remove the character; complete the parts hidden behind the character."
        ),
    }


def build_exclusion_clause(part_id: str, present: dict[str, str]) -> str:
    """Build an explicit exclusion sentence listing other present layers that must not be drawn."""
    if part_id == "background":
        return ""

    skip_self: set[str] = {part_id, "background"}
    if part_id in ("eyes", "eyes_closed"):
        skip_self.update({"eye_left", "eye_right", "eyes", "eyes_closed"})
    elif part_id in ("mouth", "mouth_open"):
        skip_self.update({"mouth", "mouth_open"})

    exclusions: list[str] = []
    # Prioritize key frequently-duplicated layers first, then remaining present layers
    priority = [
        "headwear",
        "front_object",
        "back_object",
        "hair_tail_left",
        "hair_tail_right",
        "ponytail",
        "front_hair",
        "back_hair",
    ]
    ordered_ids: list[str] = []
    for pid in priority:
        if pid in present and pid not in skip_self:
            ordered_ids.append(pid)
    for pid in present:
        if pid not in skip_self and pid not in ordered_ids:
            ordered_ids.append(pid)

    for pid in ordered_ids:
        desc = present.get(pid, "").strip()
        if part_id == "body" and pid == "headwear":
            note = "hoods count as headwear even when attached to clothing"
            desc = f"{desc} ({note})" if desc else note
        exclusions.append(f"{pid} = {desc}" if desc else pid)

    if not exclusions:
        return ""
    return "These are separate layers and must NOT appear in this image: " + "; ".join(exclusions) + "."
