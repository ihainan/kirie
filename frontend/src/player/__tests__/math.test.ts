import { describe, expect, it } from 'vitest';

import {
  computeBodyDeform,
  computeEyeBlink,
  computeHairVertexOffset,
  computeHeadTilt,
  computeHeadTurnOffset,
  computeMeshGrid,
  computeMouthCrossfade,
  computeNeckFollowOffset,
  getExpressionTargets,
  sampleMotionCurve,
  sphericalFalloff,
  stepHairSpring,
} from '../math.ts';

describe('player math', () => {
  it('computes mesh grid ~1 segment per 24px capped at 40x40', () => {
    expect(computeMeshGrid(24, 24)).toEqual({ verticesX: 3, verticesY: 3 });
    expect(computeMeshGrid(240, 480)).toEqual({ verticesX: 11, verticesY: 21 });
    expect(computeMeshGrid(2000, 2000)).toEqual({ verticesX: 41, verticesY: 41 });
  });

  it('sphericalFalloff peaks at center and decreases toward outline', () => {
    const center = sphericalFalloff(0, 0, 200);
    const mid = sphericalFalloff(100, 0, 200);
    const edge = sphericalFalloff(200, 0, 200);
    expect(center).toBeCloseTo(1, 5);
    expect(center).toBeGreaterThan(mid);
    expect(mid).toBeGreaterThan(edge);
    expect(edge).toBeGreaterThanOrEqual(0.35);
  });

  it('head turn shifts positive depth forward, negative depth opposite, and compresses far side', () => {
    const front = computeHeadTurnOffset(500, 500, 500, 500, 250, 20, 0, 0.8);
    const back = computeHeadTurnOffset(500, 500, 500, 500, 250, 20, 0, -0.5);
    expect(front.dx).toBeGreaterThan(0);
    expect(back.dx).toBeLessThan(0);
    expect(Math.abs(front.dx)).toBeGreaterThan(Math.abs(back.dx));

    // Side turning away (x > center when angleX > 0) shifts less than near side due to foreshortening
    const nearSide = computeHeadTurnOffset(350, 500, 500, 500, 250, 20, 0, 0.6);
    const farSide = computeHeadTurnOffset(650, 500, 500, 500, 250, 20, 0, 0.6);
    expect(farSide.dx).toBeLessThan(nearSide.dx);
  });

  it('head tilt rotates in-plane around head pivot', () => {
    const rotated = computeHeadTilt(100, 0, 100, 100, 30);
    expect(rotated.x).toBeGreaterThan(100);
    expect(rotated.y).toBeGreaterThan(0);
    expect(Math.hypot(rotated.x - 100, rotated.y - 100)).toBeCloseTo(100, 4);
  });

  it('eye blink crossfades to eyes_closed below 0.4 and scales up when surprised', () => {
    expect(computeEyeBlink(1)).toEqual({ openAlpha: 1, closedAlpha: 0, scaleY: 1 });
    expect(computeEyeBlink(1.15).scaleY).toBeCloseTo(1.15, 5);

    const mid = computeEyeBlink(0.2);
    expect(mid.openAlpha).toBeCloseTo(0.5, 5);
    expect(mid.closedAlpha).toBeCloseTo(0.5, 5);

    const closed = computeEyeBlink(0);
    expect(closed.openAlpha).toBe(0);
    expect(closed.closedAlpha).toBe(1);
  });

  it('mouth crossfade blends closed to open with vertical stretch', () => {
    const closed = computeMouthCrossfade(0);
    expect(closed.closedAlpha).toBe(1);
    expect(closed.openAlpha).toBe(0);

    const open = computeMouthCrossfade(1);
    expect(open.closedAlpha).toBe(0);
    expect(open.openAlpha).toBe(1);
    expect(open.openScaleY).toBeGreaterThan(1);
  });

  it('body lean and breath displace neck and keep waist anchored', () => {
    const waist = computeBodyDeform(500, 1200, 500, 1200, 700, 10, 0, 1);
    expect(waist.x).toBeCloseTo(500, 4);
    expect(waist.y).toBeCloseTo(1200, 4);

    const neck = computeNeckFollowOffset(500, 1200, 700, 10, 0, 1);
    expect(neck.dx).toBeGreaterThan(0);
    expect(neck.dy).toBeLessThan(0); // rises with breath
  });

  it('hair spring converges toward target and hair deform follows (dist/length)^1.5', () => {
    let state = { x: 0, y: 0, vx: 0, vy: 0 };
    const cfg = { stiffness: 0.08, damping: 0.9, gravity: 0.6 };
    for (let i = 0; i < 180; i++) {
      state = stepHairSpring(state, 40, 10, cfg, 1 / 60);
    }
    expect(state.x).toBeCloseTo(40, 0);
    expect(state.y).toBeCloseTo(10, 0);

    const atRoot = computeHairVertexOffset(100, 100, 100, 100, 200, 50, 0);
    const atHalf = computeHairVertexOffset(100, 200, 100, 100, 200, 50, 0);
    const atTip = computeHairVertexOffset(100, 300, 100, 100, 200, 50, 0);
    expect(atRoot.dx).toBe(0);
    expect(atHalf.dx).toBeCloseTo(50 * Math.pow(0.5, 1.5), 4);
    expect(atTip.dx).toBeCloseTo(50, 4);
  });

  it('provides all expressions and timed motions', () => {
    expect(getExpressionTargets('wink').eyeOpenLeft).toBe(0);
    expect(getExpressionTargets('wink').eyeOpenRight).toBe(1);
    expect(getExpressionTargets('surprised').eyeOpenLeft).toBe(1.15);
    expect(getExpressionTargets('sleeping').eyeOpenLeft).toBe(0);
    expect(getExpressionTargets('shy').cheek).toBe(1);

    expect(sampleMotionCurve('hop', 0.25).active).toBe(true);
    expect(sampleMotionCurve('hop', 0.25).hopOffsetY).toBeLessThan(0);
    expect(sampleMotionCurve('hop', 1.5).active).toBe(false);
    expect(sampleMotionCurve('talk', 0.5).mouthOpen).toBeGreaterThan(0);
    expect(sampleMotionCurve('breeze', 1.0).wind).toBeGreaterThan(0);
  });
});
