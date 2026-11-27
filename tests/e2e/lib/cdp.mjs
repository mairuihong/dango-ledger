// H5 端 e2e 用的最小 CDP 客户端：拉起 Edge 无头实例、连上页面、提供 eval/click/screenshot。
// 只依赖 Node 内置能力（fetch + WebSocket），不需要 npm 安装。

import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

const EDGE_CANDIDATES = [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
]

export function findEdge() {
  const fromEnv = process.env.EDGE_PATH
  if (fromEnv && existsSync(fromEnv)) return fromEnv
  const hit = EDGE_CANDIDATES.find((p) => existsSync(p))
  if (!hit) throw new Error('找不到 Edge，可设置环境变量 EDGE_PATH 指向浏览器可执行文件')
  return hit
}

/** 拉起无头 Edge，返回 { child, close } */
export function launchBrowser({ port, profile, url = 'about:blank', width = 430, height = 930 }) {
  const child = spawn(
    findEdge(),
    [
      '--headless=new',
      '--remote-debugging-port=' + port,
      '--user-data-dir=' + profile,
      '--no-first-run',
      '--no-default-browser-check',
      // 关掉扩展：否则会多出 AdGuard 欢迎页之类的 target，attach 会连错页面
      '--disable-extensions',
      '--disable-component-extensions-with-background-pages',
      '--disable-gpu',
      '--window-size=' + width + ',' + height,
      url,
    ],
    { stdio: 'ignore' },
  )
  return { child, close: () => child.kill() }
}

async function listTargets(port) {
  const res = await fetch('http://127.0.0.1:' + port + '/json/list')
  return res.json()
}

/** 等页面 target 出现并连上，返回会话对象 */
export async function attach({ port, timeoutMs = 30000 }) {
  const deadline = Date.now() + timeoutMs
  let page = null
  while (Date.now() < deadline) {
    try {
      const list = await listTargets(port)
      // 只认普通网页：跳过 chrome-extension:// 的后台页，多个时取最后打开的
      const pages = list.filter((t) => t.type === 'page' && !t.url.startsWith('chrome-extension://'))
      page = pages[pages.length - 1]
      if (page && page.webSocketDebuggerUrl) break
      page = null
    } catch {
      // 端口还没起来，继续等
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  if (!page) throw new Error('等不到调试端口 ' + port + ' 上的页面')

  const ws = new WebSocket(page.webSocketDebuggerUrl)
  await new Promise((r) => ws.addEventListener('open', r, { once: true }))

  let seq = 0
  const pending = new Map()
  const errors = []

  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg)
      pending.delete(msg.id)
      return
    }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      errors.push('console: ' + msg.params.args.map((a) => (a.value === undefined ? a.description || '' : a.value)).join(' ').slice(0, 200))
    } else if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails
      errors.push('exception: ' + ((d.exception || {}).description || d.text).split('\n')[0].slice(0, 200))
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
      errors.push('log: ' + msg.params.entry.text.slice(0, 200))
    }
  })

  function send(method, params) {
    const id = ++seq
    ws.send(JSON.stringify({ id, method, params: params || {} }))
    return new Promise((resolve, reject) => {
      pending.set(id, (m) => (m.error ? reject(new Error(method + ': ' + JSON.stringify(m.error))) : resolve(m.result)))
    })
  }

  const wait = (ms) => new Promise((r) => setTimeout(r, ms))

  async function js(expression) {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, userGesture: true })
    if (r.exceptionDetails) throw new Error('页面内执行出错: ' + (r.exceptionDetails.exception || {}).description)
    return r.result ? r.result.value : undefined
  }

  async function clickAt(x, y) {
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 })
  }

  async function shot(file) {
    const r = await send('Page.captureScreenshot', { format: 'png' })
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, Buffer.from(r.data, 'base64'))
  }

  async function center(selector, index = 0) {
    const expr =
      'JSON.stringify((function(){var el=document.querySelectorAll(' +
      JSON.stringify(selector) +
      ')[' +
      index +
      '];if(!el)return null;var r=el.getBoundingClientRect();return [Math.round(r.left+r.width/2),Math.round(r.top+r.height/2)]})())'
    const value = await js(expr)
    return value ? JSON.parse(value) : null
  }

  /** 改视口尺寸（mobile:false 在 H5 下最稳，mobile:true 容易让截图挂住） */
  async function viewport(width, height, scale = 1) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: scale, mobile: false })
    await wait(400)
  }

  /** 直接换根节点主题 class：比走设置页快，用来拍浅色/深色对照图 */
  async function theme(name) {
    await js(
      '(() => { const r = document.querySelector(".page"); if (!r) return "no-root"; r.classList.remove("theme-light", "theme-dark"); r.classList.add(' +
        JSON.stringify(name) +
        '); return r.className })()',
    )
    await wait(350)
  }

  /** 直接给前 N 个 input 填值：比逐个点焦点 + insertText 稳，不受视口坐标影响 */
  async function fillInputs(values) {
    const expr =
      '(function(){ var vals = ' +
      JSON.stringify(values) +
      '; var els = document.querySelectorAll("input"); for (var i = 0; i < els.length && i < vals.length; i++) { if (vals[i] === null) continue; var el = els[i]; el.focus(); el.value = vals[i]; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); } return els.length })()'
    return js(expr)
  }

  async function enable() {
    await send('Runtime.enable')
    await send('Log.enable')
    await send('Page.enable')
  }

  return { send, js, clickAt, shot, center, viewport, theme, fillInputs, wait, enable, errors, close: () => ws.close() }
}

export function argValue(argv, name, fallback) {
  const eq = argv.find((a) => a.startsWith('--' + name + '='))
  if (eq) return eq.slice(name.length + 3)
  const idx = argv.indexOf('--' + name)
  if (idx >= 0 && argv[idx + 1]) return argv[idx + 1]
  return fallback
}

export { join }
