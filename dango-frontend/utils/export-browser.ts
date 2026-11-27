// 浏览器端带鉴权头的文件下载。
// H5 下 uni.downloadFile 只给临时路径，uni.openDocument 在浏览器里没有实现，
// 用户点「导出数据」会毫无反应 —— 所以 H5 分支直接 fetch 成 Blob，再用 a[download] 触发下载。
// 其他平台仍走 api.uts 里的 uni.downloadFile + uni.openDocument。

export function downloadWithAuth(url: string, token: string, fileName: string): Promise<string> {
	// #ifdef H5
	return new Promise<string>((resolve, reject) => {
		const headers: Record<string, string> = {}
		if (token !== '') {
			headers.Authorization = 'Bearer ' + token
		}
		fetch(url, { method: 'GET', headers: headers })
			.then((res: Response) => {
				if (res.status < 200 || res.status >= 300) {
					throw new Error('export http ' + res.status.toString())
				}
				return res.blob()
			})
			.then((blob: Blob) => {
				const objectUrl = URL.createObjectURL(blob)
				const link = document.createElement('a')
				link.href = objectUrl
				link.download = fileName
				document.body.appendChild(link)
				link.click()
				document.body.removeChild(link)
				// 别急着 revoke：浏览器还没落盘就把 blob 释放掉，下载会被取消
				setTimeout(() => {
					URL.revokeObjectURL(objectUrl)
				}, 15000)
				resolve(fileName)
			})
			.catch((error: Error) => {
				reject(error)
			})
	})
	// #endif
	// #ifndef H5
	return Promise.reject(new Error('downloadWithAuth 仅用于 H5'))
	// #endif
}
