// H5 布局体检：多视口 × 全部 21 个页面，采集横向溢出、文字裁剪、坏图、console 错误、
// 底栏几何与页面 padding-bottom，可选拍浅/深色对照图。
//
// 用法：node tests/e2e/h5-layout.mjs [--base=...] [--port=9401] [--user=...] [--pass=...]
//        [--shots=<dir>] [--json=<file>] [--sizes=390x844,360x740,820x1180] [--theme-shots]

import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { attach, argValue, launchBrowser } from './lib/cdp.mjs'

const BASE = argValue(process.argv, 'base', 'http://127.0.0.1:5173')
const PORT = Number(argValue(process.argv, 'port', '9401'))
const USER = argValue(process.argv, 'user', process.env.E2E_USER || 'demo87431')
const PASS = argValue(process.argv, 'pass', process.env.E2E_PASS || '123456')
const SHOTS = argValue(process.argv, 'shots', '')
const JSON_OUT = argValue(process.argv, 'json', '')
const THEME_SHOTS = process.argv.includes('--theme-shots')
const SIZES = argValue(process.argv, 'sizes', '390x844,360x740,820x1180')
  .split(',')
  .map((s) => s.split('x').map(Number))

const PAGES = [
  'index', 'list', 'stats', 'edit', 'accounts', 'categories', 'calendar', 'budget',
  'import', 'recurring', 'annual', 'trash', 'security', 'mine',
  'ledgers', 'splits', 'tags', 'notifications', 'templates', 'debts', 'goals', 'fx', 'audit', 'ai',
]

const DIAG = String.raw`(() => {
  const vw = innerWidth, vh = innerHeight;
  const doc = document.scrollingElement;
  const off = [];
  for (const el of document.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    if (getComputedStyle(el).position === 'fixed') continue;
    if (r.right > vw + 1.5 || r.left < -1.5) {
      off.push({ tag: el.tagName, cls: String(el.className).slice(0, 30), l: Math.round(r.left), r: Math.round(r.right) });
      if (off.length >= 5) break;
    }
  }
  const imgs = [];
  for (const i of document.images) {
    if (i.getAttribute('src') && i.complete && i.naturalWidth === 0) imgs.push(i.getAttribute('src').slice(-30));
  }
  const clip = [];
  for (const el of document.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    if (cs.overflow === 'visible' && cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
    if (!el.firstChild || el.firstChild.nodeType !== 3) continue;
    if (el.scrollWidth > el.clientWidth + 6 || el.scrollHeight > el.clientHeight + 8) {
      clip.push({ cls: String(el.className).slice(0, 30), sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight });
      if (clip.length >= 5) break;
    }
  }
  const dock = document.querySelector('[class*="tabbar-host"]');
  const pageRoot = document.querySelector('.page');
  let dockTop = null, dockH = null, padBottom = null;
  if (dock) { const r = dock.getBoundingClientRect(); dockTop = Math.round(r.top); dockH = Math.round(r.height); }
  if (pageRoot) padBottom = Math.round(parseFloat(getComputedStyle(pageRoot).paddingBottom));
  return JSON.stringify({ vw, vh, scrollW: doc.scrollWidth, scrollH: doc.scrollHeight, off, imgs, clip, dockTop, dockH, padBottom });
})()`

const profile = join(process.env.TEMP || '.', 'dango-e2e-layout-' + PORT)
const browser = launchBrowser({ port: PORT, profile, url: BASE + '/' })

try {
  const page = await attach({ port: PORT })
  await page.enable()

  async function goto(name) {
    await page.js('location.hash = "/pages/' + name + '/' + name + '"')
    await page.wait(1400)
    await page.js('window.scrollTo(0, 0)')
    await page.wait(200)
  }

  await page.viewport(SIZES[0][0], SIZES[0][1])
  await page.wait(4000)

  await goto('mine')
  const boxes = JSON.parse(await page.js(
    'JSON.stringify(Array.from(document.querySelectorAll("input")).map(function(i){var r=i.getBoundingClientRect();return [Math.round(r.left+r.width/2),Math.round(r.top+r.height/2)]}))',
  ))
  if (boxes.length >= 2) {
    await page.fillInputs([USER, PASS])
    await page.wait(300)
    const btn = await page.center('.btn-primary')
    await page.clickAt(btn[0], btn[1])
    // 首屏登录要等 token 落库 + 首页数据回填，轮询最多 8 秒
    // 登录成功后会自动跳回首页，因此判据是「密码框消失且页面出现账号名」
    let loggedIn = false
    for (let i = 0; i < 16 && !loggedIn; i++) {
      await page.wait(500)
      loggedIn = await page.js('document.querySelectorAll("input[type=password]").length === 0')
    }
    if (loggedIn) {
      // 登录成功会自动跳回首页，而首页不显示账号名，回「我的」才能确认身份
      await goto('mine')
      loggedIn = await page.js('document.body.innerText.indexOf(' + JSON.stringify(USER) + ') >= 0')
    }
    if (!loggedIn) console.log('提示：登录未完成，后续截图/体检是未登录态')
  }

  const report = []
  for (const name of PAGES) {
    for (const [w, h] of SIZES) {
      await page.viewport(w, h)
      page.errors.length = 0
      await goto(name)
      const d = JSON.parse((await page.js(DIAG)) || '{}')
      d.errors = page.errors.slice()
      d.page = name
      d.w = w
      d.h = h
      report.push(d)
      console.log(
        [name, w + 'x' + h, 'scrollW=' + d.scrollW, 'off=' + (d.off || []).length, 'clip=' + (d.clip || []).length, 'imgs=' + (d.imgs || []).length, 'err=' + d.errors.length].join(' '),
      )
    }
  }

  if (SHOTS || THEME_SHOTS) {
    await page.viewport(SIZES[0][0], SIZES[0][1])
    for (const name of PAGES) {
      await goto(name)
      await page.theme('theme-light')
      await page.shot(join(SHOTS || '.', 'light-' + name + '.png'))
      await page.theme('theme-dark')
      await page.shot(join(SHOTS || '.', 'dark-' + name + '.png'))
    }
  }

  if (JSON_OUT) writeFileSync(JSON_OUT, JSON.stringify(report, null, 1))

  const noisy = report.filter((r) => r.errors.length || (r.imgs || []).length)
  if (noisy.length) {
    console.log('\n[有问题视口]')
    for (const r of noisy) console.log('  - ' + r.page + ' ' + r.w + 'x' + r.h + ' errors=' + r.errors.join('; ') + ' imgs=' + (r.imgs || []).join(','))
  }
  console.log('\n体检完成：' + report.length + ' 条记录')
  page.close()
} finally {
  browser.close()
}
