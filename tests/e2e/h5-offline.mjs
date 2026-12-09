// H5 离线只读缓存验证：首页整屏 + 报表页快照
//
// 做法：先在线加载拿到真实数字 → 用 Network.setBlockedURLs 拦掉 /api/* →
// 切走再切回触发 onPageShow → 断言①离线提示条出现 ②数字仍是离线前那份 ③localStorage 里有快照。
// 解除拦截后再刷新，断言提示条消失、控制台没有错误。
//
// 前置：后端 8000 + 发行产物 4180（node scripts/serve-dist.mjs）
// 用法：node tests/e2e/h5-offline.mjs [--base=...] [--port=9420]

import { join } from 'node:path'
import { attach, argValue, launchBrowser } from './lib/cdp.mjs'

const BASE = argValue(process.argv, 'base', 'http://127.0.0.1:4180')
const PORT = Number(argValue(process.argv, 'port', '9420'))
const USER = argValue(process.argv, 'user', process.env.E2E_USER || 'demo87431')
const PASS = argValue(process.argv, 'pass', process.env.E2E_PASS || '123456')

const profile = join(process.env.TEMP || '.', 'dango-e2e-profile-offline-' + PORT)
const browser = launchBrowser({ port: PORT, profile, url: BASE + '/' })
const failures = []
const record = []

function check(name, ok, detail) {
  record.push({ name, ok, detail })
  if (!ok) failures.push(name + (detail === undefined ? '' : ' → ' + JSON.stringify(detail)))
}

try {
  const page = await attach({ port: PORT })
  await page.enable()
  await page.wait(4000)

  // ---- 登录 ----
  await page.js('location.hash = "#/pages/mine/mine"')
  await page.wait(1500)
  const inputCount = await page.js('document.querySelectorAll("input").length')
  if (inputCount >= 2) {
    const boxes = JSON.parse(await page.js(
      'JSON.stringify(Array.from(document.querySelectorAll("input")).slice(0,2).map(function(i){var r=i.getBoundingClientRect();return [Math.round(r.left+r.width/2),Math.round(r.top+r.height/2)]}))',
    ))
    await page.clickAt(boxes[0][0], boxes[0][1])
    await page.send('Input.insertText', { text: USER })
    await page.clickAt(boxes[1][0], boxes[1][1])
    await page.send('Input.insertText', { text: PASS })
    await page.wait(300)
    const btn = await page.center('.login-btn', 0)
    if (btn) await page.clickAt(btn[0], btn[1])
    await page.wait(3000)
  }

  // ---- 在线：首页 ----
  await page.js('location.hash = "#/pages/index/index"')
  await page.wait(2500)
  const onlineHero = await page.js('(document.querySelector(".hero-num-home")||{}).innerText || ""')
  const onlineRows = await page.js('document.querySelectorAll(".tx-row, .tx-item").length')
  await page.js('window.scrollTo(0,0)')
  check('首页在线有金额', onlineHero !== '' && onlineHero.indexOf('NaN') < 0, onlineHero)
  check('首页在线有流水', onlineRows > 0, onlineRows)

  // ---- 在线：报表页（先拿一份数字） ----
  await page.js('location.hash = "#/pages/stats/stats"')
  await page.wait(2500)
  const onlineTotal = await page.js('(document.querySelector(".summary-amount")||{}).innerText || ""')
  check('报表在线有金额', onlineTotal !== '' && onlineTotal.indexOf('NaN') < 0, onlineTotal)

  const keys = await page.js('JSON.stringify(Object.keys(localStorage).filter(function(k){return k.indexOf("dango.cache")>=0}))')
  const cacheKeys = JSON.parse(keys || '[]')
  check('快照落进本地存储', cacheKeys.some((k) => k.indexOf('dango.cache.scope.') >= 0), cacheKeys.slice(0, 6))

  // ---- 断网：拦截所有 /api/* ----
  await page.send('Network.enable', {})
  await page.send('Network.setBlockedURLs', { urls: ['*/api/*'] })

  // 切走再切回首页，触发 onPageShow → load() 失败 → 还原快照
  await page.js('location.hash = "#/pages/list/list"')
  await page.wait(1200)
  await page.js('location.hash = "#/pages/index/index"')
  await page.wait(2200)
  const offlineHero = await page.js('(document.querySelector(".hero-num-home")||{}).innerText || ""')
  const offlineBar = await page.js('(document.querySelector(".offline-text")||{}).innerText || ""')
  check('首页离线出现缓存提示', offlineBar.indexOf('离线') >= 0, offlineBar || '(空)')
  check('首页离线仍是离线前那份金额', offlineHero === onlineHero, { online: onlineHero, offline: offlineHero })
  const offlineRows = await page.js('document.querySelectorAll(".tx-row, .tx-item").length')
  check('首页离线仍有流水', offlineRows > 0 && offlineRows === onlineRows, { online: onlineRows, offline: offlineRows })

  // ---- 断网：报表页 ----
  await page.js('location.hash = "#/pages/stats/stats"')
  await page.wait(2200)
  const offlineTotal = await page.js('(document.querySelector(".summary-amount")||{}).innerText || ""')
  const statsBar = await page.js('(document.querySelector(".offline-text")||{}).innerText || ""')
  check('报表离线出现缓存提示', statsBar.indexOf('离线') >= 0, statsBar || '(空)')
  check('报表离线金额与在线一致', offlineTotal === onlineTotal, { online: onlineTotal, offline: offlineTotal })

  // ---- 恢复网络：刷新后应回到在线态 ----
  await page.send('Network.setBlockedURLs', { urls: [] })
  await page.js('location.reload()')
  await page.wait(5000)
  await page.js('location.hash = "#/pages/index/index"')
  await page.wait(2500)
  const afterBar = await page.js('(document.querySelector(".offline-text")||{}).innerText || ""')
  const afterHero = await page.js('(document.querySelector(".hero-num-home")||{}).innerText || ""')
  check('恢复网络后提示条消失', afterBar === '', afterBar || '(空)')
  check('恢复网络后仍有金额', afterHero !== '' && afterHero.indexOf('NaN') < 0, afterHero)
  check('全程无 console 错误', page.errors.length === 0, page.errors.slice(0, 3))
} catch (error) {
  failures.push('执行异常: ' + (error && error.message ? error.message : String(error)))
} finally {
  browser.close()
}

console.log(JSON.stringify({ base: BASE, record, failures }, null, 2))
if (failures.length) {
  console.log('offline e2e FAILED: ' + failures.length + ' 项')
  process.exit(1)
}
console.log('offline e2e passed: ' + record.length + ' 项')
