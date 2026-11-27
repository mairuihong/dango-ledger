/**
 * 团子账本 i18n 核心。
 *
 * 设计规则：只有本文件依赖 vue-i18n，页面只 import 窄接口
 * (t / tn / setLocale / getLocale / localeRef)，UTS 编译器不必理解
 * vue-i18n 的泛型类型。语言包放在 ./messages/*.json。
 */
import { ref } from 'vue'
import { createI18n } from 'vue-i18n'
import zhHans from './messages/zh-Hans.json'
import zhHant from './messages/zh-Hant.json'
import en from './messages/en.json'
import ja from './messages/ja.json'
import ko from './messages/ko.json'

export type Locale = 'zh-Hans' | 'zh-Hant' | 'en' | 'ja' | 'ko'

export const SOURCE_LOCALE: Locale = 'zh-Hans'
export const FALLBACK_LOCALE: Locale = 'en'
export const SUPPORTED_LOCALES: Locale[] = ['zh-Hans', 'zh-Hant', 'en', 'ja', 'ko']

const STORAGE_KEY = 'app.locale'

const i18n = createI18n({
  legacy: false,
  locale: SOURCE_LOCALE,
  fallbackLocale: FALLBACK_LOCALE,
  messages: {
    'zh-Hans': zhHans,
    'zh-Hant': zhHant,
    en,
    ja,
    ko
  },
  missingWarn: false,
  fallbackWarn: false
})

const globalI18n = i18n.global as unknown as {
t: (key: string, params?: Record<string, unknown>, plural?: number) => string
  locale: { value: string }
}

/** 语言标签的 display 名称，例如 localeName() 返回「简体中文 / English / 日本語」。 */
export function localeName(locale: Locale = getLocale()): string {
  return t('language.' + locale)
}

export function getLocale(): Locale {
  const value = globalI18n.locale.value
  return SUPPORTED_LOCALES.indexOf(value as Locale) >= 0 ? (value as Locale) : SOURCE_LOCALE
}

/** 响应式镜像：t()/tn() 首行读它，模板/computed 调用 t() 即建立依赖边。 */
export const localeRef = ref<Locale>(getLocale())

/** 从右到左书写的语言（阿拉伯语、波斯语、希伯来语、乌尔都语）：布局要镜像。 */
export function isRtl(locale: Locale = getLocale()): boolean {
  return locale === 'ar' || locale === 'fa' || locale === 'he' || locale === 'ur'
}

export function setLocale(locale: string): boolean {
  if (SUPPORTED_LOCALES.indexOf(locale as Locale) < 0) {
    return false
  }
  globalI18n.locale.value = locale
  localeRef.value = locale as Locale
  uni.setStorageSync(STORAGE_KEY, locale)
  return true
}

/** 启动时调用一次：把上次选择的语言接回来，未选过则用源语言。 */
export function initLocale(): Locale {
  const saved = uni.getStorageSync(STORAGE_KEY)
  if (typeof saved == 'string' && SUPPORTED_LOCALES.indexOf(saved as Locale) >= 0) {
    setLocale(saved as string)
  }
  return getLocale()
}

export function t(key: string, params?: Record<string, unknown>): string {
  const active = localeRef.value
  if (active == null) { /* 不可达，只是让 UTS 认这个读取 */ }
  return globalI18n.t(key, params ?? {})
}

/** 复数：语言包用 vue-i18n 的 "zero | one | many" 语法，例如 "{n} 笔" → "no items | {n} item | {n} items"。 */
export function tn(key: string, n: number, params?: Record<string, unknown>): string {
  const merged: Record<string, unknown> = {}
  if (params) {
    for (const k in params) {
      merged[k] = params[k]
    }
  }
  merged.n = n
  const active = localeRef.value
  if (active == null) { /* 不可达 */ }
  return globalI18n.t(key, merged, n)
}
