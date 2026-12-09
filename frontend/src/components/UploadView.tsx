import { useEffect, useRef, useState } from 'react';

import type { JobRecord } from '../api/client.ts';
import type { Messages } from '../i18n/messages.ts';

const ALLOWED_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp']);
const MAX_BYTES = 20 * 1024 * 1024;

interface UploadViewProps {
  t: Messages;
  hasApiKey: boolean;
  jobs: JobRecord[];
  uploading: boolean;
  error: string | null;
  onSelectFile: (file: File) => void;
  onTryDemo: () => void;
  onOpenSettings: () => void;
  onOpenJob: (job: JobRecord) => void;
  onDeleteJob: (jobId: string) => void;
}

function formatTimestamp(iso: string, locale: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(locale, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function UploadView({
  t,
  hasApiKey,
  jobs,
  uploading,
  error,
  onSelectFile,
  onTryDemo,
  onOpenSettings,
  onOpenJob,
  onDeleteJob,
}: UploadViewProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const validateAndSubmit = (file: File | null | undefined) => {
    if (!file) return;
    setLocalError(null);
    if (file.type && !ALLOWED_TYPES.has(file.type)) {
      setLocalError(t.errFileType);
      return;
    }
    if (file.size > MAX_BYTES) {
      setLocalError(t.errFileSize);
      return;
    }
    if (!hasApiKey) {
      setLocalError(t.errNeedApiKey);
      onOpenSettings();
      return;
    }
    onSelectFile(file);
  };

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.startsWith('image/')) {
          const file = item.getAsFile();
          if (file) {
            e.preventDefault();
            validateAndSubmit(file);
            return;
          }
        }
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  });

  const statusLabel = (status: JobRecord['status']): string => {
    switch (status) {
      case 'queued':
        return t.statusQueued;
      case 'running':
        return t.statusRunning;
      case 'done':
        return t.statusDone;
      case 'failed':
        return t.statusFailed;
    }
  };

  const displayError = localError || error;

  return (
    <main className="home-main">
      <section className="home-hero">
        <h1>{t.uploadTitle}</h1>
        {!hasApiKey && (
          <div className="notice notice-info home-notice">
            <span>{t.missingApiKeyHint}</span>
            <button type="button" className="btn btn-secondary" onClick={onOpenSettings}>
              {t.settings}
            </button>
          </div>
        )}

        <div
          className={`dropzone ${dragging ? 'dropzone-active' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            validateAndSubmit(e.dataTransfer.files?.[0]);
          }}
        >
          <p className="dropzone-prompt">{t.uploadPrompt}</p>
          <p className="muted-text">{t.uploadDetail}</p>
          <div className="dropzone-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploading ? t.loading : t.chooseFile}
            </button>
            <button type="button" className="btn btn-secondary" onClick={onTryDemo}>
              {t.tryDemo}
            </button>
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            onChange={(e) => {
              validateAndSubmit(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
        </div>

        {displayError && (
          <div className="notice notice-error" role="alert">
            {displayError}
          </div>
        )}
      </section>

      <section className="jobs-section">
        <h2>{t.recentJobs}</h2>
        {jobs.length === 0 ? (
          <p className="muted-text">{t.noRecentJobs}</p>
        ) : (
          <div className="jobs-list">
            {jobs.map((job) => (
              <div key={job.id} className="job-row">
                <div className="job-row-info">
                  <div className="job-filename" title={job.filename}>
                    {job.filename}
                  </div>
                  <div className="job-meta">
                    <span>{statusLabel(job.status)}</span>
                    <span>{formatTimestamp(job.createdAt, t.dateLocale)}</span>
                  </div>
                </div>
                <div className="job-row-actions">
                  <button type="button" className="btn btn-secondary" onClick={() => onOpenJob(job)}>
                    {job.status === 'done' && job.hasModel ? t.openPlayer : t.viewProgress}
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    onClick={() => onDeleteJob(job.id)}
                  >
                    {t.delete}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
