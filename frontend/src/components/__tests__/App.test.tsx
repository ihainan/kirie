import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import App from '../../App.tsx';
import { PlayerView } from '../PlayerView.tsx';
import { ProgressView } from '../ProgressView.tsx';
import { MESSAGES } from '../../i18n/messages.ts';
import { DEFAULT_SETTINGS } from '../../storage/settings.ts';

// Mock KiriePlayer so jsdom does not attempt WebGL initialization
vi.mock('../../player/index.ts', async () => {
  const actual = await vi.importActual<typeof import('../../player/index.ts')>('../../player/index.ts');
  class MockKiriePlayer {
    constructor(_host: HTMLElement, callbacks?: { onModelLoaded?: (m: unknown) => void }) {
      queueMicrotask(() => {
        callbacks?.onModelLoaded?.({
          format: 'kirie-model',
          version: 1,
          canvas: { width: 1536, height: 2048 },
          parts: [
            {
              id: 'front_hair',
              file: 'parts/front_hair.png',
              rect: [516, 138, 504, 655],
              group: 'head',
              order: 13,
              depth: 0.8,
              variantOf: null,
            },
          ],
          keypoints: {},
          headBox: [491, 139, 1044, 788],
          physics: {},
        });
      });
    }
    async load() {}
    setParam() {}
    resetParams() {}
    setExpression() {}
    triggerMotion() {}
    setIdleConfig() {}
    setPartVisible() {}
    setShowMesh() {}
    setBackgroundMode() {}
    resetView() {}
    destroy() {}
  }
  return {
    ...actual,
    KiriePlayer: MockKiriePlayer,
  };
});

describe('Kirie frontend', () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === '/api/jobs') {
          return new Response(JSON.stringify([]), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        if (url === '/api/connection/check') {
          return new Response(
            JSON.stringify({
              ok: true,
              models: ['gemini-4-neon', 'gemini-nano-banana-3'],
              imageModel: 'gemini-nano-banana-3',
              llmModel: 'gemini-4-neon',
              imageModelExists: true,
              llmModelExists: true,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          );
        }
        return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
      }),
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('stores settings in localStorage and runs connection test', async () => {
    render(<App />);

    fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
    const keyInput = screen.getByPlaceholderText('Enter Gemini-compatible API key') as HTMLInputElement;
    expect(keyInput.type).toBe('password');

    fireEvent.change(keyInput, { target: { value: 'test-secret-123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show' }));
    expect(keyInput.type).toBe('text');

    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByText('Connection succeeded.')).toBeTruthy();
    });
    expect(screen.getByText('gemini-nano-banana-3')).toBeTruthy();

    const stored = JSON.parse(window.localStorage.getItem('kirie.settings.v1') || '{}');
    expect(stored.apiKey).toBe('test-secret-123');
  });

  it('switches to Simplified Chinese with required terminology and opens demo without a key', async () => {
    render(<App />);

    // Switch to Chinese
    fireEvent.click(screen.getByRole('button', { name: '中文' }));
    expect(screen.getAllByRole('button', { name: '设置' }).length).toBeGreaterThan(0);

    // Verify required Chinese terms exist in dictionary
    const zh = MESSAGES.zh;
    expect(zh.parts).toBe('部件');
    expect(zh.parameters).toBe('参数');
    expect(zh.expressions).toBe('表情');
    expect(zh.motions).toBe('动作');
    expect(zh.physics).toBe('物理');
    expect(zh.breathing).toBe('呼吸');
    expect(zh.pointerFollow).toBe('视线');
    expect(zh.settings).toBe('设置');
    expect(zh.connectionTest).toBe('连接测试');
    expect(zh.regenerate).toBe('重新生成');
    expect(zh.downloadModel).toBe('下载模型');

    // Open demo without API key
    fireEvent.click(screen.getByRole('button', { name: '试用示例' }));
    await waitFor(() => {
      expect(screen.getByText('内置示例')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: '视线' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '呼吸' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '物理' })).toBeTruthy();
  });

  it('renders progress view non-riggable reason and per-part failure retry', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        return new Response(
          JSON.stringify({
            id: 'job_test_1',
            status: 'failed',
            filename: 'char.png',
            createdAt: '2026-12-09T00:00:00Z',
            updatedAt: '2026-12-09T00:00:01Z',
            baseUrl: 'https://example.test',
            imageModel: 'gemini-nano-banana-3',
            llmModel: 'gemini-4-neon',
            error: 'Character is facing away.',
            nonRiggableReason: 'Character is facing away.',
            steps: [{ name: 'analyze', status: 'done', elapsedMs: 650, detail: 'Character is facing away.' }],
            parts: {
              brows: { status: 'failed', error: 'No image returned', thumbnailUrl: null },
            },
            score: null,
            analysisSummary: null,
            hasModel: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }),
    );

    render(
      <ProgressView
        jobId="job_test_1"
        settings={{ ...DEFAULT_SETTINGS, locale: 'en' }}
        t={MESSAGES.en}
        onJobDone={vi.fn()}
        onBack={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Image cannot be rigged')).toBeTruthy();
    });
    expect(screen.getAllByText('Character is facing away.').length).toBeGreaterThan(0);
    expect(screen.getByText('No image returned')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeTruthy();
  });

  it('displays duplicate warnings in progress view and player part list, and keeps single-line mobile tab labels', async () => {
    // Verify single-line tab labels in both English and Simplified Chinese
    expect(MESSAGES.en.tabControls).toBe('Expressions');
    expect(MESSAGES.zh.tabControls).toBe('表情');

    const warnings = [
      { part: 'front_hair', duplicatedPart: 'headwear', share: 0.77, afterShare: 0.04, fixed: true },
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        return new Response(
          JSON.stringify({
            id: 'job_warn_1',
            status: 'done',
            filename: 'hoodie.png',
            createdAt: '2026-12-09T00:00:00Z',
            updatedAt: '2026-12-09T00:00:05Z',
            baseUrl: 'https://example.test',
            imageModel: 'gemini-nano-banana-3',
            llmModel: 'gemini-4-neon',
            error: null,
            nonRiggableReason: null,
            steps: [],
            parts: {
              front_hair: { status: 'done', error: null, thumbnailUrl: '/api/jobs/job_warn_1/thumbnails/front_hair' },
            },
            warnings,
            score: null,
            analysisSummary: null,
            hasModel: true,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }),
    );

    const { unmount } = render(
      <ProgressView
        jobId="job_warn_1"
        settings={{ ...DEFAULT_SETTINGS, locale: 'en' }}
        t={MESSAGES.en}
        onJobDone={vi.fn()}
        onBack={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Layer overlap warnings')).toBeTruthy();
    });
    expect(screen.getAllByText(/regenerated automatically/).length).toBeGreaterThan(0);
    unmount();

    render(
      <PlayerView
        modelUrl="/api/jobs/job_warn_1/model/model.json"
        title="hoodie.png"
        jobId="job_warn_1"
        settings={{ ...DEFAULT_SETTINGS, locale: 'en' }}
        t={MESSAGES.en}
        onBack={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );

    // Open Parts tab and confirm warning appears on the part row
    const partsTabs = screen.getAllByRole('tab', { name: 'Parts' });
    fireEvent.click(partsTabs[0]);
    await waitFor(() => {
      expect(screen.getByText(/copy of Headwear \(77% overlap\)/)).toBeTruthy();
    });
    // Verify toolbar controls including background selector and reset view are rendered
    expect(screen.getByRole('combobox', { name: 'Background' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Reset view' })).toBeTruthy();
  });
});
