import type {
  ExpressionId,
  HairSpringState,
  MotionId,
  MotionSample,
  PhysicsConfig,
  PlayerParams,
} from './types.ts';

const DEG_TO_RAD = Math.PI / 180;

export function clamp(value: number, min: number, max: number): number {
  if (value < min) return min;
  if (value > max) return max;
  return value;
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/**
 * Compute mesh vertex counts for a part rectangle:
 * roughly 1 segment per 24 px, clamped to 2..40 segments (3..41 vertices).
 */
export function computeMeshGrid(width: number, height: number): { verticesX: number; verticesY: number } {
  const segX = clamp(Math.round(width / 24), 2, 40);
  const segY = clamp(Math.round(height / 24), 2, 40);
  return { verticesX: segX + 1, verticesY: segY + 1 };
}

/**
 * Smooth spherical falloff from the face center so the center moves more than the outline.
 * Returns a value in [0.35, 1.0].
 */
export function sphericalFalloff(dx: number, dy: number, radius: number): number {
  if (radius <= 1e-6) return 1;
  const distSq = (dx * dx + dy * dy) / (radius * radius);
  const clamped = clamp(distSq, 0, 1);
  // Hemisphere cosine profile blended with a floor so outer hair/edges still move coherently
  const dome = Math.sqrt(1 - clamped * 0.72);
  return 0.35 + 0.65 * dome;
}

/**
 * Compute horizontal and vertical displacement for a head-group vertex under Head angle X/Y.
 * Includes depth parallax (`sin(angle) * depth * radius`), spherical falloff,
 * and slight foreshortening compression on the side turning away.
 */
export function computeHeadTurnOffset(
  x: number,
  y: number,
  faceCenterX: number,
  faceCenterY: number,
  faceRadius: number,
  angleXDeg: number,
  angleYDeg: number,
  depth: number,
): { dx: number; dy: number } {
  const rx = x - faceCenterX;
  const ry = y - faceCenterY;
  const radX = clamp(angleXDeg, -30, 30) * DEG_TO_RAD;
  const radY = clamp(angleYDeg, -30, 30) * DEG_TO_RAD;

  const falloff = sphericalFalloff(rx, ry, faceRadius * 1.35);
  const parallaxScale = faceRadius * 0.34;
  const sinX = Math.sin(radX);
  const sinY = Math.sin(radY);

  let dx = sinX * depth * parallaxScale * falloff;
  let dy = sinY * depth * parallaxScale * falloff;

  // Foreshortening: side turning away compresses slightly toward the center
  const normX = faceRadius > 1e-6 ? clamp(rx / faceRadius, -1.5, 1.5) : 0;
  const normY = faceRadius > 1e-6 ? clamp(ry / faceRadius, -1.5, 1.5) : 0;

  // When turning right (sinX > 0), right side (normX > 0) turns away and compresses slightly
  const compressX = Math.max(0, normX * sinX) * 0.14;
  dx -= rx * compressX * (0.4 + 0.6 * Math.abs(depth));

  const compressY = Math.max(0, normY * sinY) * 0.12;
  dy -= ry * compressY * (0.4 + 0.6 * Math.abs(depth));

  return { dx, dy };
}

/**
 * Rotate point (x, y) around (pivotX, pivotY) by angleZDeg in-plane.
 */
export function computeHeadTilt(
  x: number,
  y: number,
  pivotX: number,
  pivotY: number,
  angleZDeg: number,
): { x: number; y: number } {
  if (Math.abs(angleZDeg) < 1e-5) return { x, y };
  const rad = clamp(angleZDeg, -30, 30) * DEG_TO_RAD;
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const rx = x - pivotX;
  const ry = y - pivotY;
  return {
    x: pivotX + rx * c - ry * s,
    y: pivotY + rx * s + ry * c,
  };
}

/**
 * Eye open deformation and crossfade to eyes_closed below 0.4.
 */
export function computeEyeBlink(eyeOpen: number): {
  openAlpha: number;
  closedAlpha: number;
  scaleY: number;
} {
  const clamped = clamp(eyeOpen, 0, 1.25);
  if (clamped >= 0.4) {
    // Smooth scale from ~0.48 at 0.4 up to 1.0 at 1.0, and up to 1.15 when surprised
    const scaleY = clamped <= 1.0 ? lerp(0.45, 1.0, (clamped - 0.4) / 0.6) : clamped;
    return { openAlpha: 1, closedAlpha: 0, scaleY };
  }
  const t = clamp(clamped / 0.4, 0, 1);
  return {
    openAlpha: t,
    closedAlpha: 1 - t,
    scaleY: lerp(0.18, 0.45, t),
  };
}

/**
 * Mouth crossfade from `mouth` to `mouth_open` with a slight vertical stretch.
 */
export function computeMouthCrossfade(mouthOpen: number): {
  closedAlpha: number;
  openAlpha: number;
  closedScaleY: number;
  openScaleY: number;
} {
  const t = clamp(mouthOpen, 0, 1);
  // Smooth crossfade centered around 0.25..0.55 so transitions feel crisp
  const openAlpha = clamp((t - 0.08) / 0.45, 0, 1);
  const closedAlpha = 1 - clamp((t - 0.18) / 0.45, 0, 1);
  return {
    closedAlpha,
    openAlpha,
    closedScaleY: 1 + t * 0.22,
    openScaleY: 0.72 + t * 0.42,
  };
}

/**
 * Compute body deformation (Body X lean, Body Z twist, Breath vertical scale around waist)
 * plus the resulting neck offset so the head group rides on the body seamlessly.
 */
export function computeBodyDeform(
  x: number,
  y: number,
  centerX: number,
  waistY: number,
  neckY: number,
  bodyXDeg: number,
  bodyZDeg: number,
  breath: number,
): { x: number; y: number } {
  const span = Math.max(1, waistY - neckY);
  // Weight = 0 at or below waist, 1 at neck
  const weight = clamp((waistY - y) / span, 0, 1.25);
  const leanRad = clamp(bodyXDeg, -10, 10) * DEG_TO_RAD;
  const twistNorm = clamp(bodyZDeg, -10, 10) / 10;
  const b = clamp(breath, 0, 1);

  // Shear toward neck for Body X
  const shearX = Math.sin(leanRad) * span * 0.9 * weight;

  // Breath: upper body scales vertically around waist by up to +2.8%
  const breathScaleY = 1 + b * 0.028;
  const dyBreath = y < waistY ? (y - waistY) * (breathScaleY - 1) : 0;

  // Body Z twist: horizontal compression on one side of centerX
  const rx = x - centerX;
  const sideSign = rx * twistNorm > 0 ? 1 : 0;
  const twistCompress = sideSign * Math.abs(twistNorm) * 0.18 * weight;
  const twistShiftX = twistNorm * span * 0.08 * weight;

  return {
    x: x + shearX - rx * twistCompress + twistShiftX,
    y: y + dyBreath,
  };
}

/**
 * Whether a part is a hanging spring hair tail (hair_tail_* or ponytail) whose head follow
 * should fade along its length from root to tip.
 */
export function isSpringTailPart(partId: string): boolean {
  return partId.startsWith('hair_tail_') || partId === 'ponytail';
}

/**
 * Fade weight along a spring hair tail: 1 at root, 0.25 at tip (`1 - 0.75 * clamp(d/L, 0, 1)^1.2`).
 */
export function computeTailFollowWeight(distFromRoot: number, length: number): number {
  if (length <= 1e-6) return 1;
  const t = clamp(distFromRoot / length, 0, 1);
  return 1 - 0.75 * Math.pow(t, 1.2);
}

/**
 * Apply head turn (X/Y) and tilt (Z) to a hanging hair tail vertex so the root follows
 * the head rigidly while the tip fades out and stays hanging instead of flying out.
 */
export function computeTailHeadTransform(
  x: number,
  y: number,
  rootX: number,
  rootY: number,
  length: number,
  faceCenterX: number,
  faceCenterY: number,
  faceRadius: number,
  headPivotX: number,
  headPivotY: number,
  angleXDeg: number,
  angleYDeg: number,
  angleZDeg: number,
  depth: number,
): { x: number; y: number } {
  const rootTurn = computeHeadTurnOffset(
    rootX,
    rootY,
    faceCenterX,
    faceCenterY,
    faceRadius,
    angleXDeg,
    angleYDeg,
    depth,
  );
  const rootMoved = computeHeadTilt(rootX + rootTurn.dx, rootY + rootTurn.dy, headPivotX, headPivotY, angleZDeg);
  const rootDx = rootMoved.x - rootX;
  const rootDy = rootMoved.y - rootY;

  const vertTurn = computeHeadTurnOffset(
    x,
    y,
    faceCenterX,
    faceCenterY,
    faceRadius,
    angleXDeg,
    angleYDeg,
    depth,
  );
  const vertMoved = computeHeadTilt(x + vertTurn.dx, y + vertTurn.dy, headPivotX, headPivotY, angleZDeg);
  const vertDx = vertMoved.x - x;
  const vertDy = vertMoved.y - y;

  const dist = Math.hypot(x - rootX, y - rootY);
  const w = computeTailFollowWeight(dist, length);
  return {
    x: x + rootDx + (vertDx - rootDx) * w,
    y: y + rootDy + (vertDy - rootDy) * w,
  };
}

/**
 * Compute neck displacement from Body X, Body Z, and Breath for translating the head group.
 */
export function computeNeckFollowOffset(
  centerX: number,
  waistY: number,
  neckY: number,
  bodyXDeg: number,
  bodyZDeg: number,
  breath: number,
): { dx: number; dy: number } {
  const moved = computeBodyDeform(centerX, neckY, centerX, waistY, neckY, bodyXDeg, bodyZDeg, breath);
  return { dx: moved.x - centerX, dy: moved.y - neckY };
}

/**
 * Damped spring pendulum step for hair physics (fixed-rate normalized around 60 fps).
 */
export function stepHairSpring(
  state: HairSpringState,
  targetX: number,
  targetY: number,
  config: PhysicsConfig,
  dtSeconds: number,
): HairSpringState {
  const dtScale = clamp(dtSeconds * 60, 0.05, 3.0);
  const stiffness = clamp(config.stiffness, 0.01, 0.5);
  const damping = Math.pow(clamp(config.damping, 0.5, 0.99), dtScale);

  const ax = (targetX - state.x) * stiffness;
  const ay = (targetY - state.y) * stiffness;

  const vx = (state.vx + ax * dtScale) * damping;
  const vy = (state.vy + ay * dtScale) * damping;

  const maxOffset = 180;
  const nx = clamp(state.x + vx * dtScale, -maxOffset, maxOffset);
  const ny = clamp(state.y + vy * dtScale, -maxOffset, maxOffset);

  return { x: nx, y: ny, vx, vy };
}

/**
 * Deform a hair vertex using `(distanceFromRoot / length) ^ 1.5`.
 */
export function computeHairVertexOffset(
  x: number,
  y: number,
  rootX: number,
  rootY: number,
  length: number,
  tipOffsetX: number,
  tipOffsetY: number,
): { dx: number; dy: number } {
  if (length <= 1e-6) return { dx: 0, dy: 0 };
  const dist = Math.hypot(x - rootX, y - rootY);
  const t = clamp(dist / length, 0, 1.25);
  const weight = Math.pow(t, 1.5);
  return {
    dx: tipOffsetX * weight,
    dy: tipOffsetY * weight,
  };
}

/**
 * Target parameters for each preset expression from docs/design.md.
 */
export function getExpressionTargets(expression: ExpressionId): Partial<PlayerParams> {
  switch (expression) {
    case 'neutral':
      return {
        headAngleX: 0,
        headAngleY: 0,
        headAngleZ: 0,
        eyeOpenLeft: 1,
        eyeOpenRight: 1,
        brow: 0,
        mouthOpen: 0,
        cheek: 0,
      };
    case 'pouting':
      return {
        headAngleX: 0,
        headAngleY: 4,
        headAngleZ: -4,
        eyeOpenLeft: 0.7,
        eyeOpenRight: 0.7,
        brow: -0.75,
        mouthOpen: 0,
        cheek: 0.25,
      };
    case 'shy':
      return {
        headAngleX: -5,
        headAngleY: 6,
        headAngleZ: 8,
        eyeOpenLeft: 0.8,
        eyeOpenRight: 0.8,
        brow: -0.2,
        mouthOpen: 0,
        cheek: 1.0,
      };
    case 'wink':
      return {
        headAngleX: 4,
        headAngleY: -2,
        headAngleZ: -6,
        eyeOpenLeft: 0,
        eyeOpenRight: 1,
        brow: 0.15,
        mouthOpen: 0.15,
        cheek: 0.3,
      };
    case 'surprised':
      return {
        headAngleX: 0,
        headAngleY: -4,
        headAngleZ: 0,
        eyeOpenLeft: 1.15,
        eyeOpenRight: 1.15,
        brow: 0.85,
        mouthOpen: 0.6,
        cheek: 0.1,
      };
    case 'sleeping':
      return {
        headAngleX: 0,
        headAngleY: 10,
        headAngleZ: 12,
        eyeOpenLeft: 0,
        eyeOpenRight: 0,
        brow: -0.15,
        mouthOpen: 0,
        cheek: 0.15,
      };
  }
}

/**
 * Sample short timed motion curves from docs/design.md.
 */
export function sampleMotionCurve(motion: MotionId, elapsedSec: number): MotionSample {
  if (elapsedSec < 0) return { active: false };
  switch (motion) {
    case 'nod': {
      const duration = 1.05;
      if (elapsedSec >= duration) return { active: false };
      const p = elapsedSec / duration;
      const wave = Math.sin(p * Math.PI * 2) * Math.sin(p * Math.PI);
      return { active: true, headAngleY: 16 * wave };
    }
    case 'head_tilt': {
      const duration = 1.35;
      if (elapsedSec >= duration) return { active: false };
      const p = elapsedSec / duration;
      const env = Math.sin(p * Math.PI);
      const tilt = Math.sin(p * Math.PI * 2) * 14 * env;
      return { active: true, headAngleZ: tilt };
    }
    case 'talk': {
      const duration = 2.0;
      if (elapsedSec >= duration) return { active: false };
      const p = elapsedSec / duration;
      const env = Math.sin(p * Math.PI);
      const syllables = Math.abs(Math.sin(elapsedSec * 9.5)) * 0.75 + Math.abs(Math.sin(elapsedSec * 4.2)) * 0.25;
      return { active: true, mouthOpen: clamp(syllables * env * 1.15, 0, 1) };
    }
    case 'breeze': {
      const duration = 2.6;
      if (elapsedSec >= duration) return { active: false };
      const p = elapsedSec / duration;
      const ramp = p < 0.25 ? p / 0.25 : p < 0.7 ? 1 : (1 - p) / 0.3;
      const gust = 0.78 + 0.22 * Math.sin(elapsedSec * 7.0);
      return { active: true, wind: clamp(ramp * gust, 0, 1) };
    }
    case 'hop': {
      const duration = 0.65;
      if (elapsedSec >= duration) return { active: false };
      const p = elapsedSec / duration;
      // Parabolic jump arc with small settle bounce
      let height = 0;
      if (p < 0.68) {
        const u = p / 0.68;
        height = Math.sin(u * Math.PI);
      } else {
        const u = (p - 0.68) / 0.32;
        height = Math.sin(u * Math.PI) * 0.22;
      }
      return { active: true, hopOffsetY: -height };
    }
  }
}
