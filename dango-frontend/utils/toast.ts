// 统一 toast 入口。
// 为什么不直接在页面里调 uni.showToast：
// 当前 H5 运行时（uni-app x 蒸汽模式）在 duration 到期后不会收起 toast 弹层，
// 弹层会一直挂在屏幕中央，直到下一次 toast 把文字覆盖掉（真机小程序 / App 端正常）。
// 这里在 H5 分支按 duration 自己收尾，其余平台保持系统原生行为。

const DEFAULT_DURATION = 2000

// #ifdef H5
function toastNodes(): HTMLElement[] {
	return Array.from(document.querySelectorAll('.uni-sample-toast, .uni-toast')) as HTMLElement[]
}

// 弹层节点会被复用：显示前复位不透明度，保证这一次的 toast 一定能看见
function setToastVisible(visible: boolean): void {
	for (const el of toastNodes()) {
		el.style.opacity = visible ? '1' : '0'
		el.style.pointerEvents = 'none'
	}
}
// #endif

export function toast(title: string, icon: string = 'none', duration: number = DEFAULT_DURATION): void {
	// #ifdef H5
	setToastVisible(true)
	// #endif
	uni.showToast({ title, icon: icon as any, duration })
	// #ifdef H5
	setTimeout(() => {
		setToastVisible(false)
	}, duration + 150)
	// #endif
}
