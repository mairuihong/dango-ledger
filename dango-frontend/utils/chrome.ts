/**
 * 页面通用外观钩子：刷新主题变量 + 设置本地化导航栏标题。
 *
 * 只导出普通函数、不在这里注册生命周期 —— 同一个页面注册多个 onPageShow
 * 在 H5 / 小程序 / App 三端行为不一致，调用点必须留在页面自己的 onPageShow 里。
 */
import { refreshTheme } from './theme'
import { t } from '@/i18n/index'

export function useChrome(titleKey: string = ''): void {
  refreshTheme()
  if (titleKey == '') return
  try {
    uni.setNavigationBarTitle({
      title: t(titleKey),
      fail: (): void => {}
    } as any)
  } catch (e) { /* 平台不支持就保持 pages.json 的静态标题 */ }
}