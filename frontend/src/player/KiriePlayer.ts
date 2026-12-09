import { Application, Assets, Container, Graphics, MeshPlane, Rectangle, Texture } from 'pixi.js';

import {
  clamp,
  computeBodyDeform,
  computeEyeBlink,
  computeHairVertexOffset,
  computeHeadTilt,
  computeHeadTurnOffset,
  computeMeshGrid,
  computeMouthCrossfade,
  computeNeckFollowOffset,
  computeTailHeadTransform,
  getExpressionTargets,
  isSpringTailPart,
  lerp,
  sampleMotionCurve,
  stepHairSpring,
} from './math.ts';
import {
  DEFAULT_IDLE_CONFIG,
  DEFAULT_PLAYER_PARAMS,
  type BackgroundMode,
  type ExpressionId,
  type HairSpringState,
  type IdleConfig,
  type KirieModel,
  type ModelPart,
  type MotionId,
  type ParamKey,
  type PlayerParams,
} from './types.ts';

interface MeshEntry {
  part: ModelPart;
  plane: MeshPlane;
  restLocalX: Float32Array;
  restLocalY: Float32Array;
  rect: [number, number, number, number];
  subSide?: 'left' | 'right';
}

export interface KiriePlayerCallbacks {
  onModelLoaded?: (model: KirieModel) => void;
  onError?: (message: string) => void;
  onParamsChange?: (params: PlayerParams) => void;
}

export class KiriePlayer {
  private host: HTMLElement;
  private callbacks: KiriePlayerCallbacks;
  private app: Application | null = null;
  private resizeObserver: ResizeObserver | null = null;

  private bgGraphics: Graphics | null = null;
  private rootContainer: Container | null = null;
  private stageContainer: Container | null = null;
  private blushGraphics: Graphics | null = null;
  private wireframeGraphics: Graphics | null = null;

  private model: KirieModel | null = null;
  private modelBaseUrl = '';
  private meshes: MeshEntry[] = [];
  private loadedTextures: Texture[] = [];

  private baseParams: PlayerParams = { ...DEFAULT_PLAYER_PARAMS };
  private targetParams: PlayerParams = { ...DEFAULT_PLAYER_PARAMS };
  private currentParams: PlayerParams = { ...DEFAULT_PLAYER_PARAMS };
  private idleConfig: IdleConfig = { ...DEFAULT_IDLE_CONFIG };
  private partVisible: Record<string, boolean> = {};
  private showMesh = false;
  private backgroundMode: BackgroundMode = 'dark';

  private activeMotion: { id: MotionId; elapsed: number } | null = null;
  private hairSprings: Record<string, HairSpringState> = {};
  private prevHeadX = 0;
  private prevHeadY = 0;
  private prevBodyX = 0;
  private clockSec = 0;
  private blinkCooldown = 2.8;
  private blinkPhase = -1;

  // Viewport transform
  private panX = 0;
  private panY = 0;
  private zoom = 1;
  private fitScale = 1;

  // Pointer & touch state
  private pointerNormX = 0;
  private pointerNormY = 0;
  private pointerActive = false;
  private dragMode: 'none' | 'gaze' | 'pan' = 'none';
  private dragStartX = 0;
  private dragStartY = 0;
  private dragMoved = false;
  private panStartX = 0;
  private panStartY = 0;
  private activePointers: Map<number, { x: number; y: number }> = new Map();
  private pinchStartDist = 0;
  private pinchStartZoom = 1;

  private destroyed = false;
  private initPromise: Promise<void>;
  private loadSeq = 0;

  constructor(host: HTMLElement, callbacks: KiriePlayerCallbacks = {}) {
    this.host = host;
    this.callbacks = callbacks;
    this.initPromise = this.init();
  }

  private async init(): Promise<void> {
    const app = new Application();
    const rect = this.host.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width || this.host.clientWidth || 640));
    const height = Math.max(1, Math.round(rect.height || this.host.clientHeight || 480));

    await app.init({
      width,
      height,
      antialias: true,
      backgroundAlpha: 0,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
      autoDensity: true,
      preference: 'webgl',
    });

    if (this.destroyed) {
      app.destroy(true);
      return;
    }

    this.app = app;
    const canvas = app.canvas;
    canvas.style.display = 'block';
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    canvas.style.touchAction = 'none';
    this.host.innerHTML = '';
    this.host.appendChild(canvas);

    this.bgGraphics = new Graphics();
    this.rootContainer = new Container();
    this.stageContainer = new Container();
    this.blushGraphics = new Graphics();
    this.wireframeGraphics = new Graphics();

    app.stage.addChild(this.bgGraphics);
    app.stage.addChild(this.rootContainer);
    this.rootContainer.addChild(this.stageContainer);
    this.rootContainer.addChild(this.wireframeGraphics);

    this.bindPointerEvents(canvas);

    this.resizeObserver = new ResizeObserver(() => {
      this.handleResize();
    });
    this.resizeObserver.observe(this.host);

    this.drawBackgroundBackdrop();
    app.ticker.add(this.onTick);
  }

  private handleResize(): void {
    if (!this.app || this.destroyed) return;
    const rect = this.host.getBoundingClientRect();
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    this.app.renderer.resize(w, h);
    this.updateFitTransform();
    this.drawBackgroundBackdrop();
  }

  private updateFitTransform(): void {
    if (!this.app || !this.model || !this.rootContainer) return;
    const vw = this.app.screen.width;
    const vh = this.app.screen.height;
    const cw = this.model.canvas.width;
    const ch = this.model.canvas.height;
    const padding = 0.92;
    this.fitScale = Math.min((vw * padding) / cw, (vh * padding) / ch);
    const scale = this.fitScale * this.zoom;
    this.rootContainer.scale.set(scale);
    this.rootContainer.position.set(
      vw / 2 - (cw * scale) / 2 + this.panX,
      vh / 2 - (ch * scale) / 2 + this.panY,
    );
  }

  private drawBackgroundBackdrop(): void {
    if (!this.app || !this.bgGraphics) return;
    const g = this.bgGraphics;
    const w = this.app.screen.width;
    const h = this.app.screen.height;
    g.clear();

    if (this.backgroundMode === 'light') {
      g.rect(0, 0, w, h).fill({ color: 0xe6e7ea });
    } else if (this.backgroundMode === 'transparent') {
      const tile = 16;
      g.rect(0, 0, w, h).fill({ color: 0x26272b });
      for (let y = 0; y < h; y += tile) {
        for (let x = ((y / tile) % 2) * tile; x < w; x += tile * 2) {
          g.rect(x, y, tile, tile).fill({ color: 0x32343a });
        }
      }
    } else {
      // 'dark' or 'model' (model's background layer draws over this)
      g.rect(0, 0, w, h).fill({ color: 0x16171a });
    }
  }

  private bindPointerEvents(canvas: HTMLCanvasElement): void {
    canvas.addEventListener('contextmenu', this.onContextMenu);
    canvas.addEventListener('pointerdown', this.onPointerDown);
    canvas.addEventListener('pointermove', this.onPointerMove);
    canvas.addEventListener('pointerup', this.onPointerUp);
    canvas.addEventListener('pointercancel', this.onPointerUp);
    canvas.addEventListener('pointerleave', this.onPointerLeave);
    canvas.addEventListener('wheel', this.onWheel, { passive: false });
  }

  private unbindPointerEvents(canvas: HTMLCanvasElement): void {
    canvas.removeEventListener('contextmenu', this.onContextMenu);
    canvas.removeEventListener('pointerdown', this.onPointerDown);
    canvas.removeEventListener('pointermove', this.onPointerMove);
    canvas.removeEventListener('pointerup', this.onPointerUp);
    canvas.removeEventListener('pointercancel', this.onPointerUp);
    canvas.removeEventListener('pointerleave', this.onPointerLeave);
    canvas.removeEventListener('wheel', this.onWheel);
  }

  private onContextMenu = (e: MouseEvent): void => {
    e.preventDefault();
  };

  private updatePointerNorm(clientX: number, clientY: number): void {
    const rect = this.host.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    this.pointerNormX = clamp(((clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
    this.pointerNormY = clamp(((clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
    this.pointerActive = true;
  }

  private onPointerDown = (e: PointerEvent): void => {
    const canvas = this.app?.canvas;
    if (canvas && canvas.setPointerCapture) {
      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // Ignore capture failure on synthetic events
      }
    }
    this.activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

    if (this.activePointers.size === 2) {
      const pts = Array.from(this.activePointers.values());
      this.pinchStartDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      this.pinchStartZoom = this.zoom;
      this.dragMode = 'none';
      this.dragMoved = true;
      return;
    }

    this.dragStartX = e.clientX;
    this.dragStartY = e.clientY;
    this.dragMoved = false;

    if (e.button === 2) {
      this.dragMode = 'pan';
      this.panStartX = this.panX;
      this.panStartY = this.panY;
    } else {
      this.dragMode = 'gaze';
      this.updatePointerNorm(e.clientX, e.clientY);
    }
  };

  private onPointerMove = (e: PointerEvent): void => {
    if (this.activePointers.has(e.pointerId)) {
      this.activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }

    if (this.activePointers.size === 2 && this.pinchStartDist > 4) {
      const pts = Array.from(this.activePointers.values());
      const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      this.zoom = clamp(this.pinchStartZoom * (dist / this.pinchStartDist), 0.4, 3.5);
      this.updateFitTransform();
      return;
    }

    const moveDist = Math.hypot(e.clientX - this.dragStartX, e.clientY - this.dragStartY);
    if (this.dragMode !== 'none' && moveDist > 5) {
      this.dragMoved = true;
    }

    if (this.dragMode === 'pan') {
      this.panX = this.panStartX + (e.clientX - this.dragStartX);
      this.panY = this.panStartY + (e.clientY - this.dragStartY);
      this.updateFitTransform();
      return;
    }

    if (this.dragMode === 'gaze' || this.idleConfig.pointerFollow) {
      this.updatePointerNorm(e.clientX, e.clientY);
    }
  };

  private onPointerUp = (e: PointerEvent): void => {
    this.activePointers.delete(e.pointerId);
    if (this.dragMode === 'gaze' && !this.dragMoved && e.button === 0) {
      this.triggerMotion('hop');
    }
    if (this.activePointers.size === 0) {
      this.dragMode = 'none';
    }
  };

  private onPointerLeave = (): void => {
    if (this.dragMode === 'none') {
      this.pointerActive = false;
    }
  };

  private onWheel = (e: WheelEvent): void => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;
    this.zoom = clamp(this.zoom * factor, 0.4, 3.5);
    this.updateFitTransform();
  };

  async load(modelUrl: string, cacheBust?: string): Promise<void> {
    await this.initPromise;
    if (this.destroyed) return;
    const seq = ++this.loadSeq;

    try {
      const fetchUrl = cacheBust ? `${modelUrl}${modelUrl.includes('?') ? '&' : '?'}v=${cacheBust}` : modelUrl;
      const resp = await fetch(fetchUrl);
      if (!resp.ok) {
        throw new Error(`Failed to load model (${resp.status})`);
      }
      const model = (await resp.json()) as KirieModel;
      if (this.destroyed || seq !== this.loadSeq) return;

      const resolvedBase = new URL(modelUrl, window.location.href);
      const basePath = resolvedBase.href.slice(0, resolvedBase.href.lastIndexOf('/') + 1);
      this.modelBaseUrl = basePath;

      await this.buildScene(model, seq, cacheBust);
      if (this.destroyed || seq !== this.loadSeq) return;

      this.model = model;
      this.panX = 0;
      this.panY = 0;
      this.zoom = 1;
      this.updateFitTransform();
      this.applyDeformation(0.016);
      this.callbacks.onModelLoaded?.(model);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to load model';
      this.callbacks.onError?.(message);
    }
  }

  private clearScene(): void {
    if (this.stageContainer) {
      this.stageContainer.removeChildren();
    }
    for (const entry of this.meshes) {
      entry.plane.destroy({ texture: false, textureSource: false });
    }
    this.meshes = [];
    for (const tex of this.loadedTextures) {
      tex.destroy(true);
    }
    this.loadedTextures = [];
    this.hairSprings = {};
  }

  private async buildScene(model: KirieModel, seq: number, cacheBust?: string): Promise<void> {
    this.clearScene();
    if (!this.stageContainer || !this.blushGraphics) return;

    const sortedParts = [...model.parts].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));

    // Load textures in parallel
    const textures = await Promise.all(
      sortedParts.map(async (part) => {
        const url = new URL(part.file, this.modelBaseUrl).href;
        const busted = cacheBust ? `${url}${url.includes('?') ? '&' : '?'}v=${cacheBust}` : url;
        const tex = await Assets.load<Texture>({ src: busted, parser: 'loadTextures' });
        return { part, tex };
      }),
    );

    if (this.destroyed || seq !== this.loadSeq) {
      for (const item of textures) {
        item.tex.destroy(true);
      }
      return;
    }

    const eyeMidX = this.computeEyeMidX(model);
    let blushInserted = false;

    for (const { part, tex } of textures) {
      this.loadedTextures.push(tex);
      if (!(part.id in this.partVisible)) {
        this.partVisible[part.id] = true;
      }

      // Split eyes_closed horizontally at eye midpoint so wink works cleanly per-eye
      if (part.id === 'eyes_closed') {
        const [rx, ry, rw, rh] = part.rect;
        const splitLocal = Math.round(eyeMidX - rx);
        if (splitLocal > 8 && splitLocal < rw - 8) {
          // Viewer's left = character's right eye; viewer's right = character's left eye
          const rightFrame = new Rectangle(0, 0, splitLocal, rh);
          const leftFrame = new Rectangle(splitLocal, 0, rw - splitLocal, rh);
          const rightTex = new Texture({ source: tex.source, frame: rightFrame });
          const leftTex = new Texture({ source: tex.source, frame: leftFrame });
          this.loadedTextures.push(rightTex, leftTex);

          this.addMeshPlane(part, rightTex, [rx, ry, splitLocal, rh], 'right');
          this.addMeshPlane(part, leftTex, [rx + splitLocal, ry, rw - splitLocal, rh], 'left');
          continue;
        }
      }

      this.addMeshPlane(part, tex, part.rect);

      // Insert procedural cheek blush right above face_base
      if (part.id === 'face_base' && !blushInserted) {
        this.stageContainer.addChild(this.blushGraphics);
        blushInserted = true;
      }
    }

    if (!blushInserted) {
      this.stageContainer.addChild(this.blushGraphics);
    }

    // Initialize hair spring states
    for (const partId of Object.keys(model.physics)) {
      this.hairSprings[partId] = { x: 0, y: 0, vx: 0, vy: 0 };
    }
  }

  private addMeshPlane(
    part: ModelPart,
    texture: Texture,
    rect: [number, number, number, number],
    subSide?: 'left' | 'right',
  ): void {
    if (!this.stageContainer) return;
    const [rx, ry, rw, rh] = rect;
    const { verticesX, verticesY } = computeMeshGrid(rw, rh);
    const plane = new MeshPlane({
      texture,
      verticesX,
      verticesY,
    });
    plane.autoResize = false;
    plane.position.set(rx, ry);

    const posAttr = plane.geometry.getAttribute('aPosition');
    const data = posAttr.buffer.data as Float32Array;
    const count = data.length / 2;
    const restLocalX = new Float32Array(count);
    const restLocalY = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      restLocalX[i] = data[i * 2];
      restLocalY[i] = data[i * 2 + 1];
    }

    this.stageContainer.addChild(plane);
    this.meshes.push({ part, plane, restLocalX, restLocalY, rect, subSide });
  }

  private computeEyeMidX(model: KirieModel): number {
    const l = model.keypoints.eye_left_center;
    const r = model.keypoints.eye_right_center;
    if (l && r) {
      return (l[0] + r[0]) / 2;
    }
    return (model.headBox[0] + model.headBox[2]) / 2;
  }

  setParam(key: ParamKey, value: number): void {
    this.baseParams[key] = value;
    this.targetParams[key] = value;
  }

  setParams(partial: Partial<PlayerParams>): void {
    Object.assign(this.baseParams, partial);
    Object.assign(this.targetParams, partial);
  }

  resetParams(): void {
    this.baseParams = { ...DEFAULT_PLAYER_PARAMS };
    this.targetParams = { ...DEFAULT_PLAYER_PARAMS };
  }

  setExpression(expression: ExpressionId): void {
    const targets = getExpressionTargets(expression);
    this.targetParams = {
      ...this.baseParams,
      ...targets,
    };
    this.callbacks.onParamsChange?.({ ...this.targetParams });
  }

  triggerMotion(motion: MotionId): void {
    this.activeMotion = { id: motion, elapsed: 0 };
  }

  setIdleConfig(config: Partial<IdleConfig>): void {
    this.idleConfig = { ...this.idleConfig, ...config };
  }

  setPartVisible(partId: string, visible: boolean): void {
    this.partVisible[partId] = visible;
  }

  setShowMesh(show: boolean): void {
    this.showMesh = show;
    if (!show && this.wireframeGraphics) {
      this.wireframeGraphics.clear();
    }
  }

  setBackgroundMode(mode: BackgroundMode): void {
    this.backgroundMode = mode;
    this.drawBackgroundBackdrop();
  }

  resetView(): void {
    this.panX = 0;
    this.panY = 0;
    this.zoom = 1;
    this.updateFitTransform();
  }

  private onTick = (): void => {
    if (!this.app || !this.model || this.destroyed) return;
    const dt = Math.min(this.app.ticker.deltaMS / 1000, 0.05);
    this.applyDeformation(dt);
  };

  private applyDeformation(dt: number): void {
    if (!this.model || !this.stageContainer) return;
    this.clockSec += dt;

    // 1. Ease base/expression target parameters into currentParams
    const ease = 1 - Math.exp(-dt * 10);
    for (const key of Object.keys(this.currentParams) as ParamKey[]) {
      this.currentParams[key] = lerp(this.currentParams[key], this.targetParams[key], ease);
    }

    // 2. Compose effective frame parameters with idle behaviors and active motion
    const p: PlayerParams = { ...this.currentParams };

    if (this.idleConfig.pointerFollow && (this.pointerActive || this.dragMode === 'gaze')) {
      p.headAngleX = clamp(p.headAngleX + this.pointerNormX * 16, -30, 30);
      p.headAngleY = clamp(p.headAngleY + this.pointerNormY * 12, -30, 30);
      p.headAngleZ = clamp(p.headAngleZ + this.pointerNormX * 4, -30, 30);
      p.bodyX = clamp(p.bodyX + this.pointerNormX * 4.5, -10, 10);
    }

    if (this.idleConfig.breathing) {
      const cycle = 0.5 + 0.5 * Math.sin(this.clockSec * 1.75);
      p.breath = clamp(p.breath + cycle * 0.55, 0, 1);
    }

    if (this.idleConfig.autoBlink) {
      if (this.blinkPhase >= 0) {
        this.blinkPhase += dt;
        const closeT = 0.085;
        const holdT = 0.04;
        const openT = 0.125;
        const total = closeT + holdT + openT;
        let blinkFactor = 1;
        if (this.blinkPhase < closeT) {
          blinkFactor = 1 - this.blinkPhase / closeT;
        } else if (this.blinkPhase < closeT + holdT) {
          blinkFactor = 0;
        } else if (this.blinkPhase < total) {
          blinkFactor = (this.blinkPhase - closeT - holdT) / openT;
        } else {
          this.blinkPhase = -1;
          this.blinkCooldown = 2.0 + Math.random() * 4.0;
        }
        p.eyeOpenLeft *= blinkFactor;
        p.eyeOpenRight *= blinkFactor;
      } else {
        this.blinkCooldown -= dt;
        if (this.blinkCooldown <= 0) {
          this.blinkPhase = 0;
        }
      }
    }

    let hopOffsetY = 0;
    if (this.activeMotion) {
      this.activeMotion.elapsed += dt;
      const sample = sampleMotionCurve(this.activeMotion.id, this.activeMotion.elapsed);
      if (!sample.active) {
        this.activeMotion = null;
      } else {
        if (sample.headAngleX !== undefined) p.headAngleX = clamp(p.headAngleX + sample.headAngleX, -30, 30);
        if (sample.headAngleY !== undefined) p.headAngleY = clamp(p.headAngleY + sample.headAngleY, -30, 30);
        if (sample.headAngleZ !== undefined) p.headAngleZ = clamp(p.headAngleZ + sample.headAngleZ, -30, 30);
        if (sample.mouthOpen !== undefined) p.mouthOpen = clamp(Math.max(p.mouthOpen, sample.mouthOpen), 0, 1);
        if (sample.wind !== undefined) p.wind = clamp(Math.max(p.wind, sample.wind), 0, 1);
        if (sample.hopOffsetY !== undefined) hopOffsetY = sample.hopOffsetY * this.model.canvas.height * 0.045;
      }
    }

    // 3. Keypoints and reference anchors
    const cw = this.model.canvas.width;
    const ch = this.model.canvas.height;
    const [hbX0, hbY0, hbX1, hbY1] = this.model.headBox;
    const faceCenterX = (hbX0 + hbX1) / 2;
    const faceCenterY = (hbY0 + hbY1) / 2;
    const faceRadius = Math.max(hbX1 - hbX0, hbY1 - hbY0) * 0.5;

    const headPivot = this.model.keypoints.head_pivot ?? [faceCenterX, hbY1 * 0.96];
    const neckBase = this.model.keypoints.neck_base ?? [faceCenterX, hbY1];
    const chestCenter = this.model.keypoints.chest_center ?? [cw * 0.5, ch * 0.6];
    const waistY = Math.min(ch, chestCenter[1] + (chestCenter[1] - neckBase[1]) * 1.45);
    const bodyCenterX = neckBase[0];

    const eyeLeftCenter = this.model.keypoints.eye_left_center ?? [faceCenterX + faceRadius * 0.35, faceCenterY];
    const eyeRightCenter = this.model.keypoints.eye_right_center ?? [faceCenterX - faceRadius * 0.35, faceCenterY];
    const mouthCenter = this.model.keypoints.mouth_center ?? [faceCenterX, faceCenterY + faceRadius * 0.45];

    const neckFollow = computeNeckFollowOffset(bodyCenterX, waistY, neckBase[1], p.bodyX, p.bodyZ, p.breath);

    // 4. Update hair spring physics
    const headVelX = (p.headAngleX - this.prevHeadX) / Math.max(dt, 1 / 120);
    const headVelY = (p.headAngleY - this.prevHeadY) / Math.max(dt, 1 / 120);
    const bodyVelX = (p.bodyX - this.prevBodyX) / Math.max(dt, 1 / 120);
    this.prevHeadX = p.headAngleX;
    this.prevHeadY = p.headAngleY;
    this.prevBodyX = p.bodyX;

    const windNoise = 0.65 + 0.35 * Math.sin(this.clockSec * 4.3) * Math.cos(this.clockSec * 1.9);
    const windForce = p.wind * windNoise * faceRadius * 0.32;

    for (const [partId, cfg] of Object.entries(this.model.physics)) {
      const state = this.hairSprings[partId] ?? { x: 0, y: 0, vx: 0, vy: 0 };
      if (!this.idleConfig.physics || p.physicsStrength <= 0.001) {
        this.hairSprings[partId] = stepHairSpring(state, 0, 0, cfg, dt);
        continue;
      }
      const phaseOffset = partId.includes('left') ? 0.0 : partId.includes('right') ? 1.1 : 2.2;
      const idleWave =
        Math.sin(this.clockSec * 1.9 + phaseOffset) * p.hairSway * faceRadius * 0.065;
      const targetX =
        (-p.headAngleZ * 1.9 - headVelX * 0.14 - bodyVelX * 0.35 + idleWave + windForce) *
        p.physicsStrength;
      const targetY =
        (Math.abs(p.headAngleX) * 0.18 + headVelY * 0.08 + cfg.gravity * p.wind * 12) *
        p.physicsStrength;
      this.hairSprings[partId] = stepHairSpring(state, targetX, targetY, cfg, dt);
    }

    // 5. Blink & mouth crossfade coefficients
    const leftEyeBlink = computeEyeBlink(p.eyeOpenLeft);
    const rightEyeBlink = computeEyeBlink(p.eyeOpenRight);
    const mouthFade = computeMouthCrossfade(p.mouthOpen);
    const browOffsetY = -p.brow * faceRadius * 0.085;

    // 6. Deform every mesh
    const wire = this.wireframeGraphics;
    if (wire) {
      wire.clear();
    }

    for (const entry of this.meshes) {
      const { part, plane, restLocalX, restLocalY, rect, subSide } = entry;
      const [rx, ry, rw, rh] = rect;

      if (part.id === 'background') {
        plane.visible = this.backgroundMode === 'model' && this.partVisible[part.id] !== false;
        continue;
      }

      const userVisible = this.partVisible[part.id] !== false;
      plane.visible = userVisible;
      if (!userVisible) continue;

      // Per-part alpha for variants
      if (part.id === 'eye_left') {
        plane.alpha = leftEyeBlink.openAlpha;
      } else if (part.id === 'eye_right') {
        plane.alpha = rightEyeBlink.openAlpha;
      } else if (part.id === 'eyes_closed') {
        if (subSide === 'left') {
          plane.alpha = leftEyeBlink.closedAlpha;
        } else if (subSide === 'right') {
          plane.alpha = rightEyeBlink.closedAlpha;
        } else {
          plane.alpha = Math.max(leftEyeBlink.closedAlpha, rightEyeBlink.closedAlpha);
        }
      } else if (part.id === 'mouth') {
        plane.alpha = mouthFade.closedAlpha;
      } else if (part.id === 'mouth_open') {
        plane.alpha = mouthFade.openAlpha;
      } else {
        plane.alpha = 1;
      }

      if (plane.alpha <= 0.002) {
        plane.visible = false;
        continue;
      }

      const posAttr = plane.geometry.getAttribute('aPosition');
      const data = posAttr.buffer.data as Float32Array;
      const count = restLocalX.length;

      const hairSpring = this.hairSprings[part.id];
      const rootKey = `${part.id}_root`;
      const hairRoot =
        this.model.keypoints[rootKey] ??
        (part.id === 'back_hair' ? headPivot : [rx + rw / 2, ry]);
      const hairLength = Math.max(1, rh);

      for (let i = 0; i < count; i++) {
        let cx = rx + restLocalX[i];
        let cy = ry + restLocalY[i];

        if (part.group === 'body') {
          const moved = computeBodyDeform(
            cx,
            cy,
            bodyCenterX,
            waistY,
            neckBase[1],
            p.bodyX,
            p.bodyZ,
            p.breath,
          );
          cx = moved.x;
          cy = moved.y;
        } else if (part.group === 'head') {
          // Part-specific local animation before head turn & tilt
          if (part.id === 'eye_left') {
            cy = eyeLeftCenter[1] + (cy - eyeLeftCenter[1]) * leftEyeBlink.scaleY;
          } else if (part.id === 'eye_right') {
            cy = eyeRightCenter[1] + (cy - eyeRightCenter[1]) * rightEyeBlink.scaleY;
          } else if (part.id === 'brows') {
            cy += browOffsetY;
          } else if (part.id === 'mouth') {
            cy = mouthCenter[1] + (cy - mouthCenter[1]) * mouthFade.closedScaleY;
          } else if (part.id === 'mouth_open') {
            cy = mouthCenter[1] + (cy - mouthCenter[1]) * mouthFade.openScaleY;
          }

          const isSpringTail = Boolean(hairSpring) && isSpringTailPart(part.id);
          if (isSpringTail) {
            const tailMoved = computeTailHeadTransform(
              cx,
              cy,
              hairRoot[0],
              hairRoot[1],
              hairLength,
              faceCenterX,
              faceCenterY,
              faceRadius,
              headPivot[0],
              headPivot[1],
              p.headAngleX,
              p.headAngleY,
              p.headAngleZ,
              part.depth,
            );
            const hOff = computeHairVertexOffset(
              cx,
              cy,
              hairRoot[0],
              hairRoot[1],
              hairLength,
              hairSpring.x,
              hairSpring.y,
            );
            cx = tailMoved.x + hOff.dx + neckFollow.dx;
            cy = tailMoved.y + hOff.dy + neckFollow.dy;
          } else {
            // Hair spring sway for non-tail hair (e.g. back_hair)
            if (hairSpring) {
              const hOff = computeHairVertexOffset(
                cx,
                cy,
                hairRoot[0],
                hairRoot[1],
                hairLength,
                hairSpring.x,
                hairSpring.y,
              );
              cx += hOff.dx;
              cy += hOff.dy;
            }

            // Head turn X/Y with depth parallax and spherical falloff
            const turn = computeHeadTurnOffset(
              cx,
              cy,
              faceCenterX,
              faceCenterY,
              faceRadius,
              p.headAngleX,
              p.headAngleY,
              part.depth,
            );
            cx += turn.dx;
            cy += turn.dy;

            // Head tilt Z around head_pivot
            const tilted = computeHeadTilt(cx, cy, headPivot[0], headPivot[1], p.headAngleZ);
            cx = tilted.x + neckFollow.dx;
            cy = tilted.y + neckFollow.dy;
          }
        }

        // Apply hop bounce to character layers
        cy += hopOffsetY;

        data[i * 2] = cx - rx;
        data[i * 2 + 1] = cy - ry;
      }

      posAttr.buffer.update();

      if (this.showMesh && wire) {
        this.drawMeshWireframe(wire, data, plane, rx, ry);
      }
    }

    // 7. Procedural cheek blush (two soft ellipses below the eyes)
    this.drawCheekBlush(
      p.cheek,
      eyeLeftCenter,
      eyeRightCenter,
      faceCenterX,
      faceCenterY,
      faceRadius,
      headPivot,
      neckFollow,
      p.headAngleX,
      p.headAngleY,
      p.headAngleZ,
      hopOffsetY,
    );
  }

  private drawCheekBlush(
    cheek: number,
    eyeLeftCenter: [number, number],
    eyeRightCenter: [number, number],
    faceCenterX: number,
    faceCenterY: number,
    faceRadius: number,
    headPivot: [number, number],
    neckFollow: { dx: number; dy: number },
    headAngleX: number,
    headAngleY: number,
    headAngleZ: number,
    hopOffsetY: number,
  ): void {
    const g = this.blushGraphics;
    if (!g) return;
    g.clear();
    if (cheek <= 0.01) return;

    const eyeDist = Math.hypot(eyeLeftCenter[0] - eyeRightCenter[0], eyeLeftCenter[1] - eyeRightCenter[1]);
    const rx = Math.max(12, eyeDist * 0.24);
    const ry = rx * 0.56;
    const dropY = eyeDist * 0.34;

    const centers: [number, number][] = [
      [eyeLeftCenter[0] + eyeDist * 0.05, eyeLeftCenter[1] + dropY],
      [eyeRightCenter[0] - eyeDist * 0.05, eyeRightCenter[1] + dropY],
    ];

    for (const [bx, by] of centers) {
      const turn = computeHeadTurnOffset(bx, by, faceCenterX, faceCenterY, faceRadius, headAngleX, headAngleY, 0.45);
      const tilted = computeHeadTilt(bx + turn.dx, by + turn.dy, headPivot[0], headPivot[1], headAngleZ);
      const fx = tilted.x + neckFollow.dx;
      const fy = tilted.y + neckFollow.dy + hopOffsetY;

      // Soft concentric ellipses for natural diffused blush
      g.ellipse(fx, fy, rx * 1.25, ry * 1.25).fill({ color: 0xf46b7d, alpha: cheek * 0.14 });
      g.ellipse(fx, fy, rx * 0.9, ry * 0.9).fill({ color: 0xf46b7d, alpha: cheek * 0.22 });
      g.ellipse(fx, fy, rx * 0.55, ry * 0.55).fill({ color: 0xf46b7d, alpha: cheek * 0.24 });
    }
  }

  private drawMeshWireframe(
    wire: Graphics,
    data: Float32Array,
    plane: MeshPlane,
    rx: number,
    ry: number,
  ): void {
    const idxBuf = plane.geometry.getIndex();
    if (!idxBuf) return;
    const indices = idxBuf.data;
    for (let i = 0; i < indices.length; i += 3) {
      const a = indices[i] * 2;
      const b = indices[i + 1] * 2;
      const c = indices[i + 2] * 2;
      wire
        .moveTo(rx + data[a], ry + data[a + 1])
        .lineTo(rx + data[b], ry + data[b + 1])
        .lineTo(rx + data[c], ry + data[c + 1])
        .lineTo(rx + data[a], ry + data[a + 1]);
    }
    wire.stroke({ color: 0x38bdf8, width: 1.5, alpha: 0.45 });
  }

  destroy(): void {
    this.destroyed = true;
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    if (this.app) {
      this.app.ticker.remove(this.onTick);
      this.unbindPointerEvents(this.app.canvas);
      this.clearScene();
      this.app.destroy(true);
      this.app = null;
    }
  }
}
