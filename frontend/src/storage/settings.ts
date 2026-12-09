import { detectBrowserLocale, type Locale } from '../i18n/messages.ts';

export interface KirieSettings {
  baseUrl: string;
  apiKey: string;
  imageModel: string;
  llmModel: string;
  locale: Locale;
}

const STORAGE_KEY = 'kirie.settings.v1';

export const DEFAULT_SETTINGS: KirieSettings = {
  baseUrl: 'https://generativelanguage.googleapis.com/v1beta',
  apiKey: '',
  imageModel: 'gemini-nano-banana-3',
  llmModel: 'gemini-4-neon',
  locale: detectBrowserLocale(),
};

export function loadSettings(): KirieSettings {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS, locale: detectBrowserLocale() };
    const parsed = JSON.parse(raw) as Partial<KirieSettings>;
    return {
      baseUrl: typeof parsed.baseUrl === 'string' && parsed.baseUrl.trim() ? parsed.baseUrl : DEFAULT_SETTINGS.baseUrl,
      apiKey: typeof parsed.apiKey === 'string' ? parsed.apiKey : '',
      imageModel:
        typeof parsed.imageModel === 'string' && parsed.imageModel.trim()
          ? parsed.imageModel
          : DEFAULT_SETTINGS.imageModel,
      llmModel:
        typeof parsed.llmModel === 'string' && parsed.llmModel.trim()
          ? parsed.llmModel
          : DEFAULT_SETTINGS.llmModel,
      locale: parsed.locale === 'zh' || parsed.locale === 'en' ? parsed.locale : detectBrowserLocale(),
    };
  } catch {
    return { ...DEFAULT_SETTINGS, locale: detectBrowserLocale() };
  }
}

export function saveSettings(settings: KirieSettings): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // Ignore storage quota errors
  }
}
