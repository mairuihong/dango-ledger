/**
 * 网络状态：只在内存里记，不落盘（与「前端不持久化业务数据」一致）。
 * 页面/组件通过 onNetworkChange 订阅，不需要轮询。
 */

type NetworkListener = (online: boolean) => void

let online = true
let started = false
const listeners: NetworkListener[] = []

export function isOnline(): boolean {
	return online
}

export function onNetworkChange(callback: NetworkListener): () => void {
	listeners.push(callback)
	callback(online)
	return (): void => {
		const index = listeners.indexOf(callback)
		if (index >= 0) {
			listeners.splice(index, 1)
		}
	}
}

function publish(value: boolean): void {
	if (value == online) {
		return
	}
	online = value
	for (let i = 0; i < listeners.length; i++) {
		listeners[i](value)
	}
}

/** 手动标记（例如 request 失败后怀疑断网）：由页面决定是否调用。 */
export function markOffline(): void {
	publish(false)
}

export function markOnline(): void {
	publish(true)
}

/** 应用启动时调用一次即可；重复调用会被忽略。 */
export function startNetworkWatch(): void {
	if (started) {
		return
	}
	started = true
	try {
		uni.getNetworkType({
			success: (res: any) => {
				publish(res.networkType != 'none')
			}
		})
		uni.onNetworkStatusChange((res: any) => {
			publish(res.isConnected == true)
		})
	} catch (error) {
		// 平台不支持时保持「在线」，不阻塞记账
	}
}
