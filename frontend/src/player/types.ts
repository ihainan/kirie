export type PartGroup = 'background' | 'body' | 'head';

export interface ModelPart {
  id: string;
  file: string;
  rect: [number, number, number, number];
  group: PartGroup;
  order: number;
  depth: number;
  variantOf: string | string[] | null;
}

export interface PhysicsConfig {
  stiffness: number;
  damping: number;
  gravity: number;
}

export interface KirieModel {
  format: 'kirie-model';
  version: number;
  canvas: {
    width: number;
    height: number;
  };
  parts: ModelPart[];
  keypoints: Record<string, [number, number]>;
  headBox: [number, number, number, number];
  physics: Record<string, PhysicsConfig>;
}

export interface PlayerParams {
  headAngleX: number; // -30..30
  headAngleY: number; // -30..30
  headAngleZ: number; // -30..30
  eyeOpenLeft: number; // 0..1 (expression may push up to 1.15)
  eyeOpenRight: number; // 0..1 (expression may push up to 1.15)
  brow: number; // -1..1
  mouthOpen: number; // 0..1
  cheek: number; // 0..1
  bodyX: number; // -10..10
  bodyZ: number; // -10..10
  breath: number; // 0..1
  physicsStrength: number; // 0..2
  hairSway: number; // 0..1
  wind: number; // 0..1
}

export type ParamKey = keyof PlayerParams;

export interface IdleConfig {
  pointerFollow: boolean;
  autoBlink: boolean;
  breathing: boolean;
  physics: boolean;
}

export type ExpressionId = 'neutral' | 'pouting' | 'shy' | 'wink' | 'surprised' | 'sleeping';

export type MotionId = 'nod' | 'head_tilt' | 'talk' | 'breeze' | 'hop';

export type BackgroundMode = 'dark' | 'light' | 'transparent' | 'model';

export interface HairSpringState {
  x: number;
  y: number;
  vx: number;
  vy: number;
}

export interface MotionSample {
  active: boolean;
  headAngleX?: number;
  headAngleY?: number;
  headAngleZ?: number;
  mouthOpen?: number;
  wind?: number;
  hopOffsetY?: number;
}

export const DEFAULT_PLAYER_PARAMS: PlayerParams = {
  headAngleX: 0,
  headAngleY: 0,
  headAngleZ: 0,
  eyeOpenLeft: 1,
  eyeOpenRight: 1,
  brow: 0,
  mouthOpen: 0,
  cheek: 0,
  bodyX: 0,
  bodyZ: 0,
  breath: 0,
  physicsStrength: 1,
  hairSway: 0.35,
  wind: 0,
};

export const DEFAULT_IDLE_CONFIG: IdleConfig = {
  pointerFollow: true,
  autoBlink: true,
  breathing: true,
  physics: true,
};
