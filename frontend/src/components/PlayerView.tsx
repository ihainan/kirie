import { useEffect, useRef, useState } from 'react';

import { getJob, jobExportZipUrl, regeneratePart, type DuplicateWarning } from '../api/client.ts';
import type { Messages } from '../i18n/messages.ts';
import {
  DEFAULT_IDLE_CONFIG,
  DEFAULT_PLAYER_PARAMS,
  KiriePlayer,
  type BackgroundMode,
  type ExpressionId,
  type IdleConfig,
  type KirieModel,
  type MotionId,
  type ParamKey,
  type PlayerParams,
} from '../player/index.ts';
import type { KirieSettings } from '../storage/settings.ts';

interface PlayerViewProps {
  modelUrl: string;
  title: string;
  jobId: string | null; // null for built-in demo
  settings: KirieSettings;
  t: Messages;
  onBack: () => void;
  onOpenSettings: () => void;
}

const EXPRESSIONS: ExpressionId[] = ['neutral', 'pouting', 'shy', 'wink', 'surprised', 'sleeping'];
const MOTIONS: MotionId[] = ['nod', 'head_tilt', 'talk', 'breeze', 'hop'];

const PARAM_SPECS: Array<{ key: ParamKey; min: number; max: number; step: number }> = [
  { key: 'headAngleX', min: -30, max: 30, step: 0.5 },
  { key: 'headAngleY', min: -30, max: 30, step: 0.5 },
  { key: 'headAngleZ', min: -30, max: 30, step: 0.5 },
  { key: 'eyeOpenLeft', min: 0, max: 1, step: 0.01 },
  { key: 'eyeOpenRight', min: 0, max: 1, step: 0.01 },
  { key: 'brow', min: -1, max: 1, step: 0.01 },
  { key: 'mouthOpen', min: 0, max: 1, step: 0.01 },
  { key: 'cheek', min: 0, max: 1, step: 0.01 },
  { key: 'bodyX', min: -10, max: 10, step: 0.25 },
  { key: 'bodyZ', min: -10, max: 10, step: 0.25 },
  { key: 'breath', min: 0, max: 1, step: 0.01 },
  { key: 'physicsStrength', min: 0, max: 2, step: 0.05 },
  { key: 'hairSway', min: 0, max: 1, step: 0.02 },
  { key: 'wind', min: 0, max: 1, step: 0.02 },
];

type RightTab = 'params' | 'parts';
type MobileTab = 'controls' | 'params' | 'parts';

export function PlayerView({
  modelUrl,
  title,
  jobId,
  settings,
  t,
  onBack,
  onOpenSettings,
}: PlayerViewProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const playerRef = useRef<KiriePlayer | null>(null);

  const [model, setModel] = useState<KirieModel | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [params, setParams] = useState<PlayerParams>({ ...DEFAULT_PLAYER_PARAMS });
  const [activeExpression, setActiveExpression] = useState<ExpressionId>('neutral');
  const [idle, setIdle] = useState<IdleConfig>({ ...DEFAULT_IDLE_CONFIG });
  const [showMesh, setShowMesh] = useState(false);
  const [bgMode, setBgMode] = useState<BackgroundMode>('dark');
  const [hiddenParts, setHiddenParts] = useState<Record<string, boolean>>({});
  const [regeneratingPart, setRegeneratingPart] = useState<string | null>(null);
  const [regenError, setRegenError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<DuplicateWarning[]>([]);
  const [rightTab, setRightTab] = useState<RightTab>('params');
  const [mobileTab, setMobileTab] = useState<MobileTab>('controls');

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    getJob(jobId)
      .then((rec) => {
        if (!cancelled) setWarnings(rec.warnings ?? []);
      })
      .catch(() => {
        // Ignore if job metadata cannot be loaded
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    setLoadError(null);
    const player = new KiriePlayer(host, {
      onModelLoaded: (loaded) => {
        setModel(loaded);
        setLoadError(null);
      },
      onError: (msg) => {
        setLoadError(msg);
      },
      onParamsChange: (next) => {
        setParams(next);
      },
    });
    playerRef.current = player;
    void player.load(modelUrl);

    return () => {
      player.destroy();
      playerRef.current = null;
    };
  }, [modelUrl]);

  const handleParamChange = (key: ParamKey, value: number) => {
    setParams((prev) => ({ ...prev, [key]: value }));
    playerRef.current?.setParam(key, value);
  };

  const handleResetParams = () => {
    setActiveExpression('neutral');
    setParams({ ...DEFAULT_PLAYER_PARAMS });
    playerRef.current?.resetParams();
  };

  const handleExpression = (expr: ExpressionId) => {
    setActiveExpression(expr);
    playerRef.current?.setExpression(expr);
  };

  const handleMotion = (motion: MotionId) => {
    playerRef.current?.triggerMotion(motion);
  };

  const toggleIdle = (key: keyof IdleConfig) => {
    setIdle((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      playerRef.current?.setIdleConfig(next);
      return next;
    });
  };

  const toggleMesh = () => {
    setShowMesh((prev) => {
      const next = !prev;
      playerRef.current?.setShowMesh(next);
      return next;
    });
  };

  const handleBackgroundChange = (mode: BackgroundMode) => {
    setBgMode(mode);
    playerRef.current?.setBackgroundMode(mode);
  };

  const togglePartVisible = (partId: string) => {
    setHiddenParts((prev) => {
      const currentlyHidden = Boolean(prev[partId]);
      const nextHidden = !currentlyHidden;
      playerRef.current?.setPartVisible(partId, !nextHidden);
      return { ...prev, [partId]: nextHidden };
    });
  };

  const handleRegeneratePart = async (partId: string) => {
    if (!jobId) return;
    if (!settings.apiKey.trim()) {
      setRegenError(t.errNeedApiKey);
      onOpenSettings();
      return;
    }
    setRegeneratingPart(partId);
    setRegenError(null);
    try {
      const res = await regeneratePart({
        jobId,
        partId,
        baseUrl: settings.baseUrl,
        apiKey: settings.apiKey,
        imageModel: settings.imageModel,
      });
      setWarnings(res.job.warnings ?? []);
      await playerRef.current?.load(modelUrl, String(Date.now()));
    } catch (err) {
      setRegenError(err instanceof Error ? err.message : 'Regeneration failed');
    } finally {
      setRegeneratingPart(null);
    }
  };

  const hasModelBackground = Boolean(model?.parts.some((p) => p.id === 'background'));

  const renderControlsContent = () => (
    <div className="panel-sections">
      <section className="panel-section">
        <h3>{t.expressions}</h3>
        <div className="choice-grid">
          {EXPRESSIONS.map((expr) => (
            <button
              key={expr}
              type="button"
              className={`choice-btn ${activeExpression === expr ? 'choice-btn-active' : ''}`}
              onClick={() => handleExpression(expr)}
            >
              {t.expressionNames[expr] ?? expr}
            </button>
          ))}
        </div>
      </section>

      <section className="panel-section">
        <h3>{t.motions}</h3>
        <div className="choice-grid">
          {MOTIONS.map((motion) => (
            <button
              key={motion}
              type="button"
              className="choice-btn"
              onClick={() => handleMotion(motion)}
            >
              {t.motionNames[motion] ?? motion}
            </button>
          ))}
        </div>
      </section>
    </div>
  );

  const renderParamsContent = () => (
    <div className="panel-section">
      <div className="panel-section-header">
        <h3>{t.parameters}</h3>
        <button type="button" className="btn btn-ghost btn-compact" onClick={handleResetParams}>
          {t.resetParams}
        </button>
      </div>
      <div className="sliders-list">
        {PARAM_SPECS.map((spec) => {
          const val = params[spec.key];
          return (
            <label key={spec.key} className="slider-row">
              <div className="slider-row-head">
                <span className="slider-label">{t.paramNames[spec.key] ?? spec.key}</span>
                <span className="slider-value">{val.toFixed(spec.step >= 0.25 ? 1 : 2)}</span>
              </div>
              <input
                type="range"
                min={spec.min}
                max={spec.max}
                step={spec.step}
                value={Math.min(spec.max, Math.max(spec.min, val))}
                onChange={(e) => handleParamChange(spec.key, Number(e.target.value))}
              />
            </label>
          );
        })}
      </div>
    </div>
  );

  const activeWarnings = jobId ? warnings : [];
  const warningsByPart = new Map<string, DuplicateWarning[]>();
  for (const w of activeWarnings) {
    const list = warningsByPart.get(w.part) ?? [];
    list.push(w);
    warningsByPart.set(w.part, list);
  }

  const renderPartsContent = () => (
    <div className="panel-section">
      <h3>{t.parts}</h3>
      {!jobId && <p className="muted-text">{t.demoNoRegen}</p>}
      {regenError && (
        <div className="notice notice-error" role="alert">
          {regenError}
        </div>
      )}
      <div className="parts-list">
        {(model?.parts ?? []).map((part) => {
          const isHidden = Boolean(hiddenParts[part.id]);
          const isRegen = regeneratingPart === part.id;
          const partWarnings = warningsByPart.get(part.id) ?? [];
          return (
            <div key={part.id} className={`part-row ${isHidden ? 'part-row-hidden' : ''}`}>
              <div className="part-row-top">
                <span className="part-row-name" title={part.id}>
                  {t.partNames[part.id] ?? part.id}
                </span>
                <div className="part-row-actions">
                  <button
                    type="button"
                    className="btn btn-ghost btn-compact"
                    onClick={() => togglePartVisible(part.id)}
                  >
                    {isHidden ? t.showPart : t.hidePart}
                  </button>
                  {jobId && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      disabled={regeneratingPart !== null}
                      onClick={() => handleRegeneratePart(part.id)}
                    >
                      {isRegen ? t.regenerating : t.regenerate}
                    </button>
                  )}
                </div>
              </div>
              {partWarnings.map((w, idx) => (
                <div
                  key={`${w.duplicatedPart}-${idx}`}
                  className={`part-row-warning ${w.fixed ? 'text-ok' : 'text-warn'}`}
                >
                  {t.duplicateNote(
                    t.partNames[w.duplicatedPart] ?? w.duplicatedPart,
                    Math.round(w.share * 100),
                    w.fixed,
                  )}
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );

  return (
    <div className="player-shell">
      <div className="player-toolbar">
        <div className="toolbar-group toolbar-primary">
          <button type="button" className="btn btn-secondary" onClick={onBack}>
            {t.backHome}
          </button>
          <span className="toolbar-title" title={title}>
            {title}
          </span>
          {jobId && (
            <a className="btn btn-primary toolbar-download-mobile" href={jobExportZipUrl(jobId)} download>
              {t.downloadModel}
            </a>
          )}
        </div>

        <div className="toolbar-group toolbar-controls">
          <button
            type="button"
            className={`toggle-btn ${idle.pointerFollow ? 'toggle-btn-active' : ''}`}
            aria-pressed={idle.pointerFollow}
            onClick={() => toggleIdle('pointerFollow')}
          >
            {t.pointerFollow}
          </button>
          <button
            type="button"
            className={`toggle-btn ${idle.autoBlink ? 'toggle-btn-active' : ''}`}
            aria-pressed={idle.autoBlink}
            onClick={() => toggleIdle('autoBlink')}
          >
            {t.autoBlink}
          </button>
          <button
            type="button"
            className={`toggle-btn ${idle.breathing ? 'toggle-btn-active' : ''}`}
            aria-pressed={idle.breathing}
            onClick={() => toggleIdle('breathing')}
          >
            {t.breathing}
          </button>
          <button
            type="button"
            className={`toggle-btn ${idle.physics ? 'toggle-btn-active' : ''}`}
            aria-pressed={idle.physics}
            onClick={() => toggleIdle('physics')}
          >
            {t.physics}
          </button>
          <button
            type="button"
            className={`toggle-btn ${showMesh ? 'toggle-btn-active' : ''}`}
            aria-pressed={showMesh}
            onClick={toggleMesh}
          >
            {t.showMesh}
          </button>

          <select
            aria-label={t.background}
            className="control select-control toolbar-bg-select"
            value={bgMode}
            onChange={(e) => handleBackgroundChange(e.target.value as BackgroundMode)}
          >
            <option value="dark">{t.bgDark}</option>
            <option value="light">{t.bgLight}</option>
            <option value="transparent">{t.bgTransparent}</option>
            {hasModelBackground && <option value="model">{t.bgModel}</option>}
          </select>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => playerRef.current?.resetView()}
          >
            {t.resetView}
          </button>

          {jobId && (
            <a className="btn btn-primary toolbar-download-desktop" href={jobExportZipUrl(jobId)} download>
              {t.downloadModel}
            </a>
          )}
        </div>
      </div>

      <div className="player-workspace">
        <aside className="side-panel side-panel-left">{renderControlsContent()}</aside>

        <section className="canvas-stage">
          <div ref={hostRef} className="canvas-host" />
          {loadError && (
            <div className="canvas-overlay-error" role="alert">
              {loadError}
            </div>
          )}
          <div className="canvas-hint">{t.canvasHint}</div>
        </section>

        <aside className="side-panel side-panel-right">
          <div className="panel-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={rightTab === 'params'}
              className={`tab-btn ${rightTab === 'params' ? 'tab-btn-active' : ''}`}
              onClick={() => setRightTab('params')}
            >
              {t.parameters}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={rightTab === 'parts'}
              className={`tab-btn ${rightTab === 'parts' ? 'tab-btn-active' : ''}`}
              onClick={() => setRightTab('parts')}
            >
              {t.parts}
            </button>
          </div>
          <div className="panel-scroll">
            {rightTab === 'params' ? renderParamsContent() : renderPartsContent()}
          </div>
        </aside>
      </div>

      {/* Mobile / portrait tabbed bottom sheet */}
      <div className="mobile-sheet">
        <div className="panel-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={mobileTab === 'controls'}
            className={`tab-btn ${mobileTab === 'controls' ? 'tab-btn-active' : ''}`}
            onClick={() => setMobileTab('controls')}
          >
            {t.tabControls}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mobileTab === 'params'}
            className={`tab-btn ${mobileTab === 'params' ? 'tab-btn-active' : ''}`}
            onClick={() => setMobileTab('params')}
          >
            {t.parameters}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mobileTab === 'parts'}
            className={`tab-btn ${mobileTab === 'parts' ? 'tab-btn-active' : ''}`}
            onClick={() => setMobileTab('parts')}
          >
            {t.parts}
          </button>
        </div>
        <div className="mobile-sheet-body">
          {mobileTab === 'controls' && renderControlsContent()}
          {mobileTab === 'params' && renderParamsContent()}
          {mobileTab === 'parts' && renderPartsContent()}
        </div>
      </div>
    </div>
  );
}
