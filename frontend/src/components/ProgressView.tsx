import { useEffect, useState } from 'react';

import {
  getJob,
  regeneratePart,
  type DuplicateWarning,
  type JobPartRecord,
  type JobRecord,
  type JobStepRecord,
} from '../api/client.ts';
import type { Messages } from '../i18n/messages.ts';
import type { KirieSettings } from '../storage/settings.ts';

const STEP_SEQUENCE = ['normalize', 'analyze', 'head_crop', 'generate_parts', 'place', 'export'];

interface ProgressViewProps {
  jobId: string;
  settings: KirieSettings;
  t: Messages;
  onJobDone: (job: JobRecord) => void;
  onBack: () => void;
  onOpenSettings: () => void;
}

function formatElapsed(ms?: number): string {
  if (ms === undefined || ms === null) return '';
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function ProgressView({
  jobId,
  settings,
  t,
  onJobDone,
  onBack,
  onOpenSettings,
}: ProgressViewProps) {
  const [job, setJob] = useState<JobRecord | null>(null);
  const [retryingPart, setRetryingPart] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [thumbVersion, setThumbVersion] = useState(0);

  useEffect(() => {
    let closed = false;
    let source: EventSource | null = null;

    // Fetch initial snapshot so UI populates even if EventSource is unavailable or slow
    getJob(jobId)
      .then((rec) => {
        if (!closed) setJob(rec);
      })
      .catch(() => {
        // SSE will handle or error
      });

    if (typeof EventSource !== 'undefined') {
      source = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);

      const applyStep = (
        prev: JobRecord | null,
        stepName: string,
        patch: Partial<JobStepRecord>,
      ): JobRecord | null => {
        if (!prev) return prev;
        const steps = [...prev.steps];
        const idx = steps.findIndex((s) => s.name === stepName);
        if (idx >= 0) {
          steps[idx] = { ...steps[idx], ...patch };
        } else {
          steps.push({ name: stepName, status: 'running', ...patch });
        }
        return { ...prev, steps };
      };

      const applyPart = (
        prev: JobRecord | null,
        partId: string,
        patch: JobPartRecord,
      ): JobRecord | null => {
        if (!prev) return prev;
        return {
          ...prev,
          parts: {
            ...prev.parts,
            [partId]: patch,
          },
        };
      };

      source.addEventListener('snapshot', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as JobRecord;
        setJob(data);
      });

      source.addEventListener('step_started', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as { step: string; parts?: string[] };
        setJob((prev) => {
          const updated = applyStep(prev, data.step, { status: 'running' });
          if (updated && data.step === 'generate_parts' && data.parts) {
            const parts = { ...updated.parts };
            for (const pid of data.parts) {
              if (!parts[pid]) parts[pid] = { status: 'pending', error: null, thumbnailUrl: null };
            }
            return { ...updated, status: 'running', parts };
          }
          return updated ? { ...updated, status: 'running' } : updated;
        });
      });

      source.addEventListener('step_finished', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as {
          step: string;
          elapsedMs?: number;
          detail?: string;
        };
        setJob((prev) =>
          applyStep(prev, data.step, {
            status: 'done',
            elapsedMs: data.elapsedMs,
            detail: data.detail,
          }),
        );
      });

      source.addEventListener('part_started', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as { part: string };
        setJob((prev) => applyPart(prev, data.part, { status: 'running', error: null, thumbnailUrl: null }));
      });

      source.addEventListener('part_finished', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as {
          part: string;
          elapsedMs?: number;
          opaquePixels?: number;
          thumbnailUrl?: string;
        };
        setJob((prev) =>
          applyPart(prev, data.part, {
            status: 'done',
            error: null,
            elapsedMs: data.elapsedMs,
            opaquePixels: data.opaquePixels,
            thumbnailUrl: data.thumbnailUrl ?? null,
          }),
        );
      });

      source.addEventListener('part_failed', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as { part: string; error?: string };
        setJob((prev) =>
          applyPart(prev, data.part, {
            status: 'failed',
            error: data.error || 'Failed',
            thumbnailUrl: null,
          }),
        );
      });

      source.addEventListener('duplicate_warnings', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as { warnings?: DuplicateWarning[] };
        setJob((prev) => (prev ? { ...prev, warnings: data.warnings ?? [] } : prev));
      });

      source.addEventListener('job_done', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as JobRecord;
        setJob(data);
        source?.close();
        onJobDone(data);
      });

      source.addEventListener('job_failed', (ev) => {
        const data = JSON.parse((ev as MessageEvent).data) as JobRecord;
        setJob(data);
        source?.close();
      });
    }

    return () => {
      closed = true;
      source?.close();
    };
  }, [jobId, onJobDone]);

  const handleRetryPart = async (partId: string) => {
    if (!settings.apiKey.trim()) {
      setRetryError(t.errNeedApiKey);
      onOpenSettings();
      return;
    }
    setRetryingPart(partId);
    setRetryError(null);
    try {
      const res = await regeneratePart({
        jobId,
        partId,
        baseUrl: settings.baseUrl,
        apiKey: settings.apiKey,
        imageModel: settings.imageModel,
      });
      setJob(res.job);
      setThumbVersion((v) => v + 1);
    } catch (err) {
      setRetryError(err instanceof Error ? err.message : 'Regeneration failed');
    } finally {
      setRetryingPart(null);
    }
  };

  const stepMap = new Map<string, JobStepRecord>();
  for (const s of job?.steps ?? []) {
    stepMap.set(s.name, s);
  }

  const partEntries = Object.entries(job?.parts ?? {});
  const warnings = job?.warnings ?? [];
  const warningsByPart = new Map<string, DuplicateWarning[]>();
  for (const w of warnings) {
    const list = warningsByPart.get(w.part) ?? [];
    list.push(w);
    warningsByPart.set(w.part, list);
  }

  return (
    <main className="progress-main">
      <div className="progress-header">
        <div>
          <h1>{t.progressTitle}</h1>
          {job?.filename && <p className="muted-text">{job.filename}</p>}
        </div>
        <div className="control-row">
          {job?.status === 'done' && job.hasModel && (
            <button type="button" className="btn btn-primary" onClick={() => onJobDone(job)}>
              {t.openPlayer}
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={onBack}>
            {t.backHome}
          </button>
        </div>
      </div>

      {job?.nonRiggableReason && (
        <div className="notice notice-error" role="alert">
          <div className="notice-title">{t.nonRiggableTitle}</div>
          <div>{job.nonRiggableReason}</div>
          <div className="muted-text">{t.nonRiggableHint}</div>
        </div>
      )}

      {job?.status === 'failed' && !job.nonRiggableReason && (
        <div className="notice notice-error" role="alert">
          <div className="notice-title">{t.jobFailedTitle}</div>
          <div>{job.error}</div>
        </div>
      )}

      {retryError && (
        <div className="notice notice-error" role="alert">
          {retryError}
        </div>
      )}

      {warnings.length > 0 && (
        <section className="card-block" aria-label={t.warningsHeading}>
          <h2>{t.warningsHeading}</h2>
          <ul className="warnings-list">
            {warnings.map((w, idx) => {
              const partLabel = t.partNames[w.part] ?? w.part;
              const dupLabel = t.partNames[w.duplicatedPart] ?? w.duplicatedPart;
              const pct = Math.round(w.share * 100);
              return (
                <li key={`${w.part}-${w.duplicatedPart}-${idx}`} className="warning-item">
                  <span>{partLabel}</span>
                  <span className={w.fixed ? 'text-ok' : 'text-warn'}>
                    {t.duplicateNote(dupLabel, pct, w.fixed)}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <section className="card-block">
        <h2>{t.stepsHeading}</h2>
        <ol className="steps-list">
          {STEP_SEQUENCE.map((name) => {
            const rec = stepMap.get(name);
            const status = rec?.status ?? 'pending';
            return (
              <li key={name} className={`step-row step-${status}`}>
                <div className="step-main">
                  <span className="step-name">{t.stepNames[name] ?? name}</span>
                  {rec?.detail && <span className="step-detail">{rec.detail}</span>}
                </div>
                <div className="step-meta">
                  {rec?.elapsedMs !== undefined && <span>{formatElapsed(rec.elapsedMs)}</span>}
                  <span className="step-state">{t.statusNames[status] ?? status}</span>
                </div>
              </li>
            );
          })}
        </ol>
      </section>

      {partEntries.length > 0 && (
        <section className="card-block">
          <h2>{t.partsProgressHeading}</h2>
          <div className="part-thumbs-grid">
            {partEntries.map(([partId, info]) => (
              <div key={partId} className={`part-thumb-card part-state-${info.status}`}>
                <div className="part-thumb-box">
                  {info.thumbnailUrl ? (
                    <img
                      src={`${info.thumbnailUrl}?v=${thumbVersion}`}
                      alt={t.partNames[partId] ?? partId}
                      className="part-thumb-img"
                    />
                  ) : (
                    <span className="muted-text">{t.statusNames[info.status] ?? info.status}</span>
                  )}
                </div>
                <div className="part-thumb-footer">
                  <span className="part-thumb-name">{t.partNames[partId] ?? partId}</span>
                  {info.elapsedMs !== undefined && (
                    <span className="muted-text">{formatElapsed(info.elapsedMs)}</span>
                  )}
                </div>
                {info.error && (
                  <div className="part-thumb-error">
                    <span>{info.error}</span>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={retryingPart === partId}
                      onClick={() => handleRetryPart(partId)}
                    >
                      {retryingPart === partId ? t.regenerating : t.retry}
                    </button>
                  </div>
                )}
                {(warningsByPart.get(partId) ?? []).map((w, idx) => (
                  <div
                    key={`${w.duplicatedPart}-${idx}`}
                    className={`part-thumb-warning ${w.fixed ? 'text-ok' : 'text-warn'}`}
                  >
                    {t.duplicateNote(
                      t.partNames[w.duplicatedPart] ?? w.duplicatedPart,
                      Math.round(w.share * 100),
                      w.fixed,
                    )}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
