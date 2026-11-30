import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import {
  resolveInitialLocale,
  syncDocumentLang,
  type UiLocale,
} from "./utils/localePrefs";

async function loadLocaleBundle(locale: UiLocale) {
  if (locale === "zh") {
    return (await import("./locales/zh.json")).default;
  }
  return (await import("./locales/en.json")).default;
}

export type { UiLocale } from "./utils/localePrefs";
export { resolveInitialLocale, syncDocumentLang } from "./utils/localePrefs";

let started = false;

export async function initI18n(): Promise<UiLocale> {
  const locale = resolveInitialLocale();
  if (!i18n.isInitialized) {
    await i18n.use(initReactI18next).init({
      lng: locale,
      fallbackLng: "en",
      resources: {},
      interpolation: { escapeValue: false },
      returnNull: false,
    });
  }
  await ensureLocaleBundle(locale);
  syncDocumentLang(locale);
  started = true;
  return locale;
}

export async function ensureLocaleBundle(locale: UiLocale): Promise<void> {
  if (!i18n.hasResourceBundle(locale, "translation")) {
    const bundle = await loadLocaleBundle(locale);
    i18n.addResourceBundle(locale, "translation", bundle, true, true);
  }
}

export function i18nReady(): boolean {
  return started && i18n.isInitialized;
}

export default i18n;
