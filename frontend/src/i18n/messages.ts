export type Locale = 'en' | 'zh';

export interface Messages {
  appTitle: string;
  backHome: string;
  settings: string;
  languageSwitch: string;
  close: string;
  save: string;
  cancel: string;
  delete: string;
  retry: string;
  loading: string;

  // Settings
  settingsTitle: string;
  settingsHint: string;
  baseUrl: string;
  apiKey: string;
  apiKeyPlaceholder: string;
  showKey: string;
  hideKey: string;
  imageModel: string;
  llmModel: string;
  connectionTest: string;
  testing: string;
  connectionOk: string;
  connectionFailed: string;
  visibleModels: string;
  modelFound: string;
  modelMissing: string;
  missingApiKeyHint: string;

  // Home / Upload
  uploadTitle: string;
  uploadPrompt: string;
  uploadDetail: string;
  chooseFile: string;
  tryDemo: string;
  recentJobs: string;
  noRecentJobs: string;
  openPlayer: string;
  viewProgress: string;
  errFileType: string;
  errFileSize: string;
  errNeedApiKey: string;
  statusQueued: string;
  statusRunning: string;
  statusDone: string;
  statusFailed: string;

  // Progress
  progressTitle: string;
  stepsHeading: string;
  partsProgressHeading: string;
  warningsHeading: string;
  duplicateNote: (duplicated: string, pct: number, fixed: boolean) => string;
  statusNames: Record<string, string>;
  paren: (inner: string | number) => string;
  dateLocale: string;
  nonRiggableTitle: string;
  nonRiggableHint: string;
  jobFailedTitle: string;
  regenerating: string;
  stepNames: Record<string, string>;

  // Player
  demoTitle: string;
  expressions: string;
  motions: string;
  parameters: string;
  parts: string;
  tabControls: string;
  pointerFollow: string;
  autoBlink: string;
  breathing: string;
  physics: string;
  showMesh: string;
  background: string;
  bgDark: string;
  bgLight: string;
  bgTransparent: string;
  bgModel: string;
  resetView: string;
  resetParams: string;
  downloadModel: string;
  regenerate: string;
  showPart: string;
  hidePart: string;
  canvasHint: string;
  demoNoRegen: string;

  expressionNames: Record<string, string>;
  motionNames: Record<string, string>;
  paramNames: Record<string, string>;
  partNames: Record<string, string>;
}

const EN: Messages = {
  appTitle: 'Kirie',
  backHome: 'Back',
  settings: 'Settings',
  languageSwitch: '中文',
  close: 'Close',
  save: 'Save',
  cancel: 'Cancel',
  delete: 'Delete',
  retry: 'Retry',
  loading: 'Loading...',

  settingsTitle: 'API Settings',
  settingsHint: 'Stored in this browser only. Sent per request and never written to the server.',
  baseUrl: 'Base URL',
  apiKey: 'API Key',
  apiKeyPlaceholder: 'Enter Gemini-compatible API key',
  showKey: 'Show',
  hideKey: 'Hide',
  imageModel: 'Image model',
  llmModel: 'Analysis model',
  connectionTest: 'Test connection',
  testing: 'Testing...',
  connectionOk: 'Connection succeeded.',
  connectionFailed: 'Connection failed.',
  visibleModels: 'Visible models',
  modelFound: 'Available',
  modelMissing: 'Not listed',
  missingApiKeyHint: 'Add an API key in Settings to rig new illustrations, or open the built-in demo.',

  uploadTitle: 'Turn an illustration into an animated puppet',
  uploadPrompt: 'Drop a character image here, paste from clipboard, or choose a file',
  uploadDetail: 'Front or near-front anime character. PNG, JPEG, or WebP up to 20 MB.',
  chooseFile: 'Choose image',
  tryDemo: 'Try the demo',
  recentJobs: 'Recent jobs',
  noRecentJobs: 'No recent jobs yet.',
  openPlayer: 'Open',
  viewProgress: 'View',
  errFileType: 'Unsupported image format. Choose a PNG, JPEG, or WebP file.',
  errFileSize: 'Image exceeds 20 MB. Choose a smaller file.',
  errNeedApiKey: 'Enter your API key in Settings before uploading an image.',
  statusQueued: 'Queued',
  statusRunning: 'Running',
  statusDone: 'Ready',
  statusFailed: 'Failed',

  progressTitle: 'Rigging progress',
  stepsHeading: 'Pipeline steps',
  partsProgressHeading: 'Generated parts',
  warningsHeading: 'Layer overlap warnings',
  duplicateNote: (duplicated, pct, fixed) =>
    fixed
      ? `Contained a copy of ${duplicated} (${pct}% overlap); regenerated automatically`
      : `Contains a copy of ${duplicated} (${pct}% overlap); try regenerating this part`,
  paren: (inner) => ` (${inner})`,
  dateLocale: 'en-US',
  statusNames: { pending: 'Waiting', running: 'Running', done: 'Done', failed: 'Failed', skipped: 'Skipped' },
  nonRiggableTitle: 'Image cannot be rigged',
  nonRiggableHint: 'Stopped before image generation so no image quota was spent. Try a front-facing illustration.',
  jobFailedTitle: 'Job failed',
  regenerating: 'Regenerating...',
  stepNames: {
    normalize: 'Normalize & key color',
    analyze: 'Analyze character',
    head_crop: 'Crop head region',
    generate_parts: 'Generate & key parts',
    place: 'Align & split eyes',
    export: 'Recompose & export model',
  },

  demoTitle: 'Built-in demo',
  expressions: 'Expressions',
  motions: 'Motions',
  parameters: 'Parameters',
  parts: 'Parts',
  tabControls: 'Expressions',
  pointerFollow: 'Gaze',
  autoBlink: 'Blink',
  breathing: 'Breath',
  physics: 'Physics',
  showMesh: 'Mesh',
  background: 'Background',
  bgDark: 'Dark',
  bgLight: 'Light',
  bgTransparent: 'Transparent',
  bgModel: 'Model scene',
  resetView: 'Reset view',
  resetParams: 'Reset',
  downloadModel: 'Download model',
  regenerate: 'Regenerate',
  showPart: 'Show',
  hidePart: 'Hide',
  canvasHint: 'Click: hop · Drag: gaze · Right-drag: move · Wheel: zoom',
  demoNoRegen: 'Built-in demo parts are read-only.',

  expressionNames: {
    neutral: 'Neutral',
    pouting: 'Pouting',
    shy: 'Shy',
    wink: 'Wink',
    surprised: 'Surprised',
    sleeping: 'Sleeping',
  },
  motionNames: {
    nod: 'Nod',
    head_tilt: 'Head tilt',
    talk: 'Talk',
    breeze: 'Breeze',
    hop: 'Hop',
  },
  paramNames: {
    headAngleX: 'Head X',
    headAngleY: 'Head Y',
    headAngleZ: 'Head Z',
    eyeOpenLeft: 'Eye open L',
    eyeOpenRight: 'Eye open R',
    brow: 'Brow',
    mouthOpen: 'Mouth open',
    cheek: 'Cheek blush',
    bodyX: 'Body lean X',
    bodyZ: 'Body twist Z',
    breath: 'Breath',
    physicsStrength: 'Physics strength',
    hairSway: 'Hair sway',
    wind: 'Wind',
  },
  partNames: {
    background: 'Background',
    back_object: 'Back object',
    hair_tail_left: 'Hair tail L',
    hair_tail_right: 'Hair tail R',
    ponytail: 'Ponytail',
    back_hair: 'Back hair',
    body: 'Body',
    face_base: 'Face base',
    eye_left: 'Eye L',
    eye_right: 'Eye R',
    eyes_closed: 'Eyes closed',
    brows: 'Brows',
    mouth: 'Mouth',
    mouth_open: 'Mouth open',
    glasses: 'Glasses',
    front_hair: 'Front hair',
    headwear: 'Headwear',
    front_object: 'Front object',
    eyes: 'Eyes',
  },
};

const ZH: Messages = {
  appTitle: 'Kirie',
  backHome: '返回',
  settings: '设置',
  languageSwitch: 'EN',
  close: '关闭',
  save: '保存',
  cancel: '取消',
  delete: '删除',
  retry: '重新生成',
  loading: '加载中…',

  settingsTitle: '接口设置',
  settingsHint: '配置仅保存在当前浏览器中，请求时随头发送，不会写入服务端磁盘或日志。',
  baseUrl: '接口地址',
  apiKey: 'API 密钥',
  apiKeyPlaceholder: '输入兼容 Gemini 的 API 密钥',
  showKey: '显示',
  hideKey: '隐藏',
  imageModel: '图像模型',
  llmModel: '分析模型',
  connectionTest: '连接测试',
  testing: '测试中…',
  connectionOk: '连接成功。',
  connectionFailed: '连接失败。',
  visibleModels: '可用模型列表',
  modelFound: '可用',
  modelMissing: '未在列表中',
  missingApiKeyHint: '在设置中填写 API 密钥即可上传新立绘，或直接打开内置示例体验。',

  uploadTitle: '将单张角色立绘转换为可交互的动态模型',
  uploadPrompt: '拖拽立绘到此处、粘贴剪贴板图片，或点击选择文件',
  uploadDetail: '适用于正面或微侧面二次元立绘，支持 PNG、JPEG、WebP，大小不超过 20 MB。',
  chooseFile: '选择图片',
  tryDemo: '试用示例',
  recentJobs: '最近任务',
  noRecentJobs: '暂无历史任务。',
  openPlayer: '打开',
  viewProgress: '查看',
  errFileType: '不支持的图片格式，请上传 PNG、JPEG 或 WebP 文件。',
  errFileSize: '图片超过 20 MB 上限，请选择更小的文件。',
  errNeedApiKey: '请先在设置中填写 API 密钥，再上传图片。',
  statusQueued: '排队中',
  statusRunning: '生成中',
  statusDone: '已完成',
  statusFailed: '失败',

  progressTitle: '制作进度',
  stepsHeading: '流水线步骤',
  partsProgressHeading: '部件生成进度',
  warningsHeading: '图层重叠警告',
  duplicateNote: (duplicated, pct, fixed) =>
    fixed
      ? `曾混入${duplicated}的内容（重叠 ${pct}%），已自动重新生成`
      : `混入了${duplicated}的内容（重叠 ${pct}%），建议重新生成该部件`,
  paren: (inner) => `（${inner}）`,
  dateLocale: 'zh-CN',
  statusNames: { pending: '等待中', running: '进行中', done: '完成', failed: '失败', skipped: '已跳过' },
  nonRiggableTitle: '该图片无法自动绑定',
  nonRiggableHint: '已在图像生成前中止，未消耗生图额度，请更换正面角色立绘重试。',
  jobFailedTitle: '任务失败',
  regenerating: '重新生成中…',
  stepNames: {
    normalize: '规范化与选定抠像色',
    analyze: '结构分析',
    head_crop: '头部放大裁切',
    generate_parts: '分层生成与抠像',
    place: '对齐与双眼拆分',
    export: '重组校验与导出模型',
  },

  demoTitle: '内置示例',
  expressions: '表情',
  motions: '动作',
  parameters: '参数',
  parts: '部件',
  tabControls: '表情',
  pointerFollow: '视线',
  autoBlink: '自动眨眼',
  breathing: '呼吸',
  physics: '物理',
  showMesh: '网格',
  background: '背景',
  bgDark: '深色',
  bgLight: '浅色',
  bgTransparent: '透明棋盘',
  bgModel: '模型背景',
  resetView: '重置视角',
  resetParams: '重置',
  downloadModel: '下载模型',
  regenerate: '重新生成',
  showPart: '显示',
  hidePart: '隐藏',
  canvasHint: '点击：跳跃；左键拖动：视线跟随；右键拖动：移动；滚轮：缩放',
  demoNoRegen: '内置示例部件不可重新生成。',

  expressionNames: {
    neutral: '默认',
    pouting: '嘟嘴',
    shy: '害羞',
    wink: '眨眼',
    surprised: '惊讶',
    sleeping: '入睡',
  },
  motionNames: {
    nod: '点头',
    head_tilt: '歪头',
    talk: '说话',
    breeze: '微风',
    hop: '跳跃',
  },
  paramNames: {
    headAngleX: '头部偏转 X',
    headAngleY: '头部俯仰 Y',
    headAngleZ: '头部倾斜 Z',
    eyeOpenLeft: '左眼开合',
    eyeOpenRight: '右眼开合',
    brow: '眉毛高度',
    mouthOpen: '张嘴幅度',
    cheek: '脸红',
    bodyX: '身体倾斜 X',
    bodyZ: '身体扭转 Z',
    breath: '呼吸',
    physicsStrength: '物理强度',
    hairSway: '发丝摆动',
    wind: '风力',
  },
  partNames: {
    background: '背景',
    back_object: '后景道具',
    hair_tail_left: '左发尾',
    hair_tail_right: '右发尾',
    ponytail: '马尾',
    back_hair: '后发',
    body: '身体',
    face_base: '脸底',
    eye_left: '左眼',
    eye_right: '右眼',
    eyes_closed: '闭眼',
    brows: '眉毛',
    mouth: '嘴部',
    mouth_open: '张嘴',
    glasses: '眼镜',
    front_hair: '前发',
    headwear: '头饰',
    front_object: '前景物件',
    eyes: '双眼',
  },
};

export const MESSAGES: Record<Locale, Messages> = { en: EN, zh: ZH };

export function detectBrowserLocale(): Locale {
  if (typeof navigator !== 'undefined' && navigator.language) {
    if (navigator.language.toLowerCase().startsWith('zh')) {
      return 'zh';
    }
  }
  return 'en';
}
