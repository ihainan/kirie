import { useCallback, useEffect, useState } from 'react';

import { createJob, deleteJob, jobModelUrl, listJobs, type JobRecord } from './api/client.ts';
import { PlayerView } from './components/PlayerView.tsx';
import { ProgressView } from './components/ProgressView.tsx';
import { SettingsModal } from './components/SettingsModal.tsx';
import { UploadView } from './components/UploadView.tsx';
import { MESSAGES } from './i18n/messages.ts';
import { loadSettings, saveSettings, type KirieSettings } from './storage/settings.ts';

type ViewState =
  | { kind: 'home' }
  | { kind: 'progress'; jobId: string }
  | { kind: 'player'; modelUrl: string; title: string; jobId: string | null };

export function App() {
  const [settings, setSettings] = useState<KirieSettings>(() => loadSettings());
  const [view, setView] = useState<ViewState>({ kind: 'home' });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const t = MESSAGES[settings.locale];

  useEffect(() => {
    document.documentElement.lang = settings.locale === 'zh' ? 'zh-CN' : 'en';
  }, [settings.locale]);

  useEffect(() => {
    if (view.kind !== 'home') return;
    let cancelled = false;
    listJobs()
      .then((list) => {
        if (!cancelled) setJobs(list);
      })
      .catch(() => {
        // Backend might be offline when viewing demo
      });
    return () => {
      cancelled = true;
    };
  }, [view.kind]);

  const updateSettings = (next: KirieSettings) => {
    setSettings(next);
    saveSettings(next);
  };

  const toggleLocale = () => {
    const nextLocale = settings.locale === 'zh' ? 'en' : 'zh';
    updateSettings({ ...settings, locale: nextLocale });
  };

  const handleSelectFile = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const { id } = await createJob({
        file,
        baseUrl: settings.baseUrl,
        apiKey: settings.apiKey,
        imageModel: settings.imageModel,
        llmModel: settings.llmModel,
      });
      setView({ kind: 'progress', jobId: id });
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const handleTryDemo = () => {
    setView({
      kind: 'player',
      modelUrl: '/demo/model.json',
      title: t.demoTitle,
      jobId: null,
    });
  };

  const handleOpenJob = (job: JobRecord) => {
    if (job.status === 'done' && job.hasModel) {
      setView({
        kind: 'player',
        modelUrl: jobModelUrl(job.id),
        title: job.filename || job.id,
        jobId: job.id,
      });
    } else {
      setView({ kind: 'progress', jobId: job.id });
    }
  };

  const handleDeleteJob = async (jobId: string) => {
    try {
      await deleteJob(jobId);
      setJobs((prev) => prev.filter((j) => j.id !== jobId));
    } catch {
      // ignore
    }
  };

  const handleJobDone = useCallback((job: JobRecord) => {
    setView({
      kind: 'player',
      modelUrl: jobModelUrl(job.id),
      title: job.filename || job.id,
      jobId: job.id,
    });
  }, []);

  const handleBackHome = useCallback(() => {
    setUploadError(null);
    setView({ kind: 'home' });
  }, []);

  return (
    <div className={`app-root ${view.kind === 'player' ? 'app-root-player' : ''}`}>
      <header className="app-header">
        <button type="button" className="brand-btn" onClick={handleBackHome}>
          {t.appTitle}
        </button>
        <div className="header-actions">
          <button type="button" className="btn btn-ghost" onClick={toggleLocale}>
            {t.languageSwitch}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setSettingsOpen(true)}>
            {t.settings}
          </button>
        </div>
      </header>

      {view.kind === 'home' && (
        <UploadView
          t={t}
          hasApiKey={Boolean(settings.apiKey.trim())}
          jobs={jobs}
          uploading={uploading}
          error={uploadError}
          onSelectFile={handleSelectFile}
          onTryDemo={handleTryDemo}
          onOpenSettings={() => setSettingsOpen(true)}
          onOpenJob={handleOpenJob}
          onDeleteJob={handleDeleteJob}
        />
      )}

      {view.kind === 'progress' && (
        <ProgressView
          jobId={view.jobId}
          settings={settings}
          t={t}
          onJobDone={handleJobDone}
          onBack={handleBackHome}
          onOpenSettings={() => setSettingsOpen(true)}
        />
      )}

      {view.kind === 'player' && (
        <PlayerView
          modelUrl={view.modelUrl}
          title={view.jobId === null ? t.demoTitle : view.title}
          jobId={view.jobId}
          settings={settings}
          t={t}
          onBack={handleBackHome}
          onOpenSettings={() => setSettingsOpen(true)}
        />
      )}

      {settingsOpen && (
        <SettingsModal
          open={settingsOpen}
          settings={settings}
          t={t}
          onChange={updateSettings}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </div>
  );
}

export default App;
