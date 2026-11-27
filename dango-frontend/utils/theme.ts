/**
 * 团子账本主题核心：暗色模式 + 跟随系统。
 *
 * 设计规则与 i18n 相同：只有本文件碰系统 API 与 DOM，页面只 import
 * 窄接口（themeClass / themeMode / setMode / getMode / initTheme /
 * syncChrome），UTS 编译器不必理解 matchMedia 之类的东西。
 *
 * 颜色不在 TS 里算，全部交给 CSS 变量（App.uvue 的 .theme-light /
 * .theme-dark 两套同名变量），页面根节点挂 themeClass 即可整树换肤。
 */
import { computed, ref } from 'vue'

export type ThemeMode = 'auto' | 'light' | 'dark'

export const THEME_MODES: ThemeMode[] = ['auto', 'light', 'dark']

const STORAGE_KEY = 'app.themeMode'
const LIGHT_CANVAS = '#F4F7F5'
const DARK_CANVAS = '#0E1211'

/** 用户选择的模式：auto / light / dark。 */
const modeRef = ref<ThemeMode>('auto')

/** 操作系统是否深色（auto 模式下用它决定实际皮肤）。 */
const osDarkRef = ref<boolean>(false)

let osListenerId = -1
let watching = false
/** initTheme 是否已经跑过：themeClass 首次求值时兜底初始化，避免页面比 App.onLaunch 先渲染。 */
let ready = false

/** 当前选择（响应式）。 */
export const themeMode = computed((): ThemeMode => modeRef.value)

/** 实际是否为深色（auto 时跟随系统）。 */
export const isDark = computed((): boolean => {
  if (modeRef.value == 'dark') return true
  if (modeRef.value == 'light') return false
  return osDarkRef.value
})

/** 挂在页面根节点上的 class：theme-light / theme-dark。 */
export const themeClass = computed((): string => {
  ensureReady()
  return isDark.value ? 'theme-dark' : 'theme-light'
})

export function getMode(): ThemeMode {
  return modeRef.value
}

/** 读系统深浅色。H5 走 matchMedia，App/小程序走 getSystemInfoSync 的 osTheme。 */
function readOsDark(): boolean {
  // #ifdef H5
  try {
    if (typeof window != 'undefined' && window.matchMedia != null) {
      return window.matchMedia('(prefers-color-scheme: dark)').matches == true
    }
  } catch (e) { /* 降级到系统信息 */ }
  // #endif
  try {
    const info = uni.getSystemInfoSync()
    const systemInfo: any = info
    const osTheme: string = systemInfo.osTheme ?? systemInfo.theme ?? ''
    if (osTheme == 'dark') return true
    if (osTheme == 'light') return false
    const appTheme: string = systemInfo.appTheme ?? ''
    if (appTheme == 'dark') return true
  } catch (e) { /* 拿不到就当浅色 */ }
  return false
}

/** 订阅系统主题变化；auto 模式下变化即切换皮肤。 */
function watchOsTheme(): void {
  if (watching) return
  watching = true
  // #ifdef H5
  try {
    if (typeof window != 'undefined' && window.matchMedia != null) {
      const mql: any = window.matchMedia('(prefers-color-scheme: dark)')
      const handler = (event: any): void => {
        osDarkRef.value = event.matches == true
        syncChrome()
      }
      if (mql.addEventListener != null) {
        mql.addEventListener('change', handler)
      }
      return
    }
  } catch (e) { /* 降级到 uni 监听 */ }
  // #endif
  try {
    const onTheme: any = (uni as any).onOsThemeChange
    if (onTheme != null) {
      const id: number = onTheme((res: any): void => {
        osDarkRef.value = (res.osTheme ?? res.theme ?? '') == 'dark'
        syncChrome()
      })
      osListenerId = id
    }
  } catch (e) { /* 该平台不支持监听，退化为每次显示时刷新 */ }
    // 小程序端（微信基础库 2.11+）用 uni.onThemeChange：uni.onOsThemeChange 在 mp-weixin 上不存在
    try {
      const onThemeChange: any = (uni as any).onThemeChange
      if (onThemeChange != null) {
        const id2: number = onThemeChange((res: any): void => {
          osDarkRef.value = (res.theme ?? res.osTheme ?? '') == 'dark'
          syncChrome()
        })
        osListenerId = id2
      }
    } catch (e2) { /* 无监听能力时靠 refreshTheme 兜底 */ }
}

/** 让原生导航栏跟随皮肤。H5 额外同步 body 背景，避免页脚露出浅色。 */
export function syncChrome(): void {
  const dark = isDark.value
  try {
    // H5 上导航栏可能是原生页签，页面未就绪时会返回一个 reject 的 Promise，
    // try/catch 抓不到这种异步失败，所以显式给 fail 回调，避免控制台冒出 UniError。
    uni.setNavigationBarColor({
      frontColor: dark ? '#ffffff' : '#000000',
      backgroundColor: dark ? DARK_CANVAS : LIGHT_CANVAS,
      fail: (): void => {}
    } as any)
  } catch (e) { /* 平台不支持就保持 pages.json 的静态配色 */ }
  // #ifdef H5
  try {
    const dom: any = document
    if (dom != null) {
      const color = dark ? DARK_CANVAS : LIGHT_CANVAS
      if (dom.documentElement != null) dom.documentElement.style.backgroundColor = color
      if (dom.body != null) dom.body.style.backgroundColor = color
    }
  } catch (e) { /* 忽略 */ }
  // #endif
}

/** 切换模式：auto / light / dark，返回是否生效。 */
export function setMode(mode: string): boolean {
  if (THEME_MODES.indexOf(mode as ThemeMode) < 0) {
    return false
  }
  modeRef.value = mode as ThemeMode
  uni.setStorageSync(STORAGE_KEY, mode)
  syncChrome()
  return true
}

/** 启动时调用一次：接回上次选择、读系统主题、开始监听。 */
export function initTheme(): ThemeMode {
  ready = true
  const saved: string = uni.getStorageSync(STORAGE_KEY) as string
  if (typeof saved == 'string' && THEME_MODES.indexOf(saved as ThemeMode) >= 0) {
    modeRef.value = saved as ThemeMode
  }
  osDarkRef.value = readOsDark()
  watchOsTheme()
  syncChrome()
  return modeRef.value
}

/** App 层退出监听（目前不使用，留给将来设置页关闭开关时调）。 */
/** 尚未初始化时补跑一次；已初始化则什么都不做。 */
export function ensureReady(): void {
  if (ready) return
  initTheme()
}

/** 页面 onShow 调用：接回设置页刚改的模式，并刷新系统主题。 */
export function refreshTheme(): void {
  const saved: string = uni.getStorageSync(STORAGE_KEY) as string
  if (typeof saved == 'string' && THEME_MODES.indexOf(saved as ThemeMode) >= 0) {
    modeRef.value = saved as ThemeMode
  }
  osDarkRef.value = readOsDark()
  syncChrome()
}

export function stopWatch(): void {
  if (osListenerId >= 0) {
    try {
      (uni as any).offOsThemeChange(osListenerId)
    } catch (e) { /* 忽略 */ }
    osListenerId = -1
  }
}
