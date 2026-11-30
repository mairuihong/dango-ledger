/**
 * 团子账本 i18n 核心。
 *
 * 设计规则：只有本文件依赖 vue-i18n，页面只 import 窄接口
 * (t / tn / setLocale / ensureLocale / getLocale / localeRef)，UTS 编译器不必理解
 * vue-i18n 的泛型类型。语言包放在 ./messages/*.json。
 *
 * 语言包加载策略：
 * - 源语言 zh-Hans 与兜底语言 en 永远静态打包，界面永远有中文兜底；
 * - H5 端 zh-Hant / ja / ko 走动态 import，切语言时才拉对应 chunk，首屏少带约 96 KB；
 * - 小程序 / App 用条件编译保留静态导入（这两端没有可靠的运行时 chunk 机制）。
 */
import { ref } from 'vue'
import { createI18n } from 'vue-i18n'
import zhHans from './messages/zh-Hans.json'
import en from './messages/en.json'
// #ifndef H5
import zhHant from './messages/zh-Hant.json'
import ja from './messages/ja.json'
import ko from './messages/ko.json'
// #endif

export type Locale = 'zh-Hans' | 'zh-Hant' | 'en' | 'ja' | 'ko'

export const SOURCE_LOCALE: Locale = 'zh-Hans'
export const FALLBACK_LOCALE: Locale = 'en'
export const SUPPORTED_LOCALES: Locale[] = ['zh-Hans', 'zh-Hant', 'en', 'ja', 'ko']

const STORAGE_KEY = 'app.locale'

const messages: Record<string, any> = {
	'zh-Hans': zhHans,
	en: en
}

// #ifndef H5
messages['zh-Hant'] = zhHant
messages['ja'] = ja
messages['ko'] = ko
// #endif

const i18n = createI18n({
	legacy: false,
	locale: SOURCE_LOCALE,
	fallbackLocale: FALLBACK_LOCALE,
	messages: messages as any,
	missingWarn: false,
	fallbackWarn: false
} as any)

const globalI18n = i18n.global as unknown as {
	t: (key: string, params?: Record<string, unknown>, plural?: number) => string
	locale: { value: string }
	setLocaleMessage: (locale: string, message: any) => void
}

function hasMessages(locale: Locale): boolean {
	return messages[locale] != null
}

// #ifdef H5
/** H5：按需拉取语言包 chunk，加载结果写回 messages 并注册给 vue-i18n。 */
function loadLocaleChunk(locale: Locale): Promise<void> {
	if (hasMessages(locale)) {
		return Promise.resolve()
	}
	return new Promise((resolve, reject) => {
		const onLoaded = (mod: any): void => {
			messages[locale] = mod != null && mod.default != null ? mod.default : mod
			resolve()
		}
		const onFailed = (error: any): void => {
			reject(error)
		}
		if (locale == 'zh-Hant') {
			import('./messages/zh-Hant.json').then(onLoaded).catch(onFailed)
			return
		}
		if (locale == 'ja') {
			import('./messages/ja.json').then(onLoaded).catch(onFailed)
			return
		}
		if (locale == 'ko') {
			import('./messages/ko.json').then(onLoaded).catch(onFailed)
			return
		}
		resolve()
	})
}
// #endif

// #ifndef H5
/** 小程序 / App：语言包已静态打包，无需再拉。 */
function loadLocaleChunk(locale: Locale): Promise<void> {
	return Promise.resolve()
}
// #endif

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
	// 语言包还没加载（H5 按需加载）：这次先不切，避免界面掉进英文兜底
	if (!hasMessages(locale as Locale)) {
		return false
	}
	globalI18n.locale.value = locale
	localeRef.value = locale as Locale
	uni.setStorageSync(STORAGE_KEY, locale)
	return true
}

/**
 * 切换语言并保证语言包已就位：包不在时先拉 chunk 再切。
 * 页面的语言选择器统一走这里，setLocale 留给「包一定已加载」的老调用方。
 */
export function ensureLocale(locale: string): Promise<boolean> {
	if (SUPPORTED_LOCALES.indexOf(locale as Locale) < 0) {
		return Promise.resolve(false)
	}
	const target = locale as Locale
	return loadLocaleChunk(target).then((): boolean => {
		if (hasMessages(target)) {
			globalI18n.setLocaleMessage(target, messages[target])
		}
		return setLocale(target)
	})
}

/** 启动时调用一次：把上次选择的语言接回来，未选过则用源语言。 */
export function initLocale(): Locale {
	const saved = uni.getStorageSync(STORAGE_KEY)
	if (typeof saved == 'string' && SUPPORTED_LOCALES.indexOf(saved as Locale) >= 0) {
		const target = saved as Locale
		if (hasMessages(target)) {
			setLocale(target)
			return getLocale()
		}
		// 语言包按需加载：先用源语言渲染，chunk 到了再切过去（不覆盖用户的选择）
		// 加载失败不能静默打断启动：语言包拿不到就继续用源语言，别让浏览器报 unhandledrejection
		ensureLocale(target).catch((_error: any) => {})
		return getLocale()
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
