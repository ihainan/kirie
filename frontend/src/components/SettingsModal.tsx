import { useState } from 'react';

import { checkConnection, type ConnectionCheckResponse } from '../api/client.ts';
import type { Messages } from '../i18n/messages.ts';
import type { KirieSettings } from '../storage/settings.ts';

interface SettingsModalProps {
  open: boolean;
  settings: KirieSettings;
  t: Messages;
  onChange: (next: KirieSettings) => void;
  onClose: () => void;
}

export function SettingsModal({ open, settings, t, onChange, onClose }: SettingsModalProps) {
  const [draft, setDraft] = useState<KirieSettings>(settings);
  const [showKey, setShowKey] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionCheckResponse | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  if (!open) return null;

  const updateField = <K extends keyof KirieSettings>(key: K, value: KirieSettings[K]) => {
    const next = { ...draft, [key]: value };
    setDraft(next);
    onChange(next);
  };

  const handleTest = async () => {
    setTesting(true);
    setTestError(null);
    setTestResult(null);
    try {
      const result = await checkConnection({
        baseUrl: draft.baseUrl,
        apiKey: draft.apiKey,
        imageModel: draft.imageModel,
        llmModel: draft.llmModel,
      });
      setTestResult(result);
    } catch (err) {
      setTestError(err instanceof Error ? err.message : t.connectionFailed);
    } finally {
      setTesting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settings-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-panel">
        <div className="modal-header">
          <h2 id="settings-modal-title">{t.settingsTitle}</h2>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            {t.close}
          </button>
        </div>

        <p className="muted-text">{t.settingsHint}</p>

        <div className="form-grid">
          <label className="field">
            <span className="field-label">{t.baseUrl}</span>
            <input
              type="url"
              className="control"
              value={draft.baseUrl}
              onChange={(e) => updateField('baseUrl', e.target.value)}
              spellCheck={false}
            />
          </label>

          <label className="field">
            <span className="field-label">{t.apiKey}</span>
            <div className="control-row">
              <input
                type={showKey ? 'text' : 'password'}
                className="control control-grow"
                value={draft.apiKey}
                placeholder={t.apiKeyPlaceholder}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => updateField('apiKey', e.target.value)}
              />
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setShowKey((prev) => !prev)}
              >
                {showKey ? t.hideKey : t.showKey}
              </button>
            </div>
          </label>

          <label className="field">
            <span className="field-label">{t.imageModel}</span>
            <input
              type="text"
              className="control"
              value={draft.imageModel}
              onChange={(e) => updateField('imageModel', e.target.value)}
              spellCheck={false}
            />
          </label>

          <label className="field">
            <span className="field-label">{t.llmModel}</span>
            <input
              type="text"
              className="control"
              value={draft.llmModel}
              onChange={(e) => updateField('llmModel', e.target.value)}
              spellCheck={false}
            />
          </label>
        </div>

        <div className="modal-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={testing || !draft.apiKey.trim()}
            onClick={handleTest}
          >
            {testing ? t.testing : t.connectionTest}
          </button>
        </div>

        {testError && (
          <div className="notice notice-error" role="alert">
            {testError}
          </div>
        )}

        {testResult && (
          <div className="connection-result">
            <div className="notice notice-info">{t.connectionOk}</div>
            <div className="model-check-rows">
              <div className="model-check-row">
                <span>{t.imageModel}</span>
                <span className={testResult.imageModelExists ? 'text-ok' : 'text-warn'}>
                  {draft.imageModel}
                  {t.paren(testResult.imageModelExists ? t.modelFound : t.modelMissing)}
                </span>
              </div>
              <div className="model-check-row">
                <span>{t.llmModel}</span>
                <span className={testResult.llmModelExists ? 'text-ok' : 'text-warn'}>
                  {draft.llmModel}
                  {t.paren(testResult.llmModelExists ? t.modelFound : t.modelMissing)}
                </span>
              </div>
            </div>

            {testResult.models.length > 0 && (
              <div className="visible-models-section">
                <div className="field-label">
                  {t.visibleModels}
                  {t.paren(testResult.models.length)}
                </div>
                <ul className="visible-models-list">
                  {testResult.models.map((modelId) => (
                    <li key={modelId} className="visible-model-item">
                      <code>{modelId}</code>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
