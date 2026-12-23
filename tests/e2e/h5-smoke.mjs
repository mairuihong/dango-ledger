// H5 逐页冒烟：登录后遍历全部 7 个页面，检查
//   1) 该页没有 console error / 未捕获异常
//   2) 关键文案出现（说明接口数据真的渲染出来了）
//   3) 没有 NaN / undefined 这类解析失败的痕迹
//
// 前置：后端在 8000 跑着、H5 dev server 在 5173 跑着（cli launch web --project dango-frontend）
// 用法：node tests/e2e/h5-smoke.mjs [--base=http://127.0.0.1:5173] [--port=9400] [--user=...] [--pass=...] [--no-login] [--shots=<dir>]

import { join } from 'node:path'
import { attach, argValue, launchBrowser } from './lib/cdp.mjs'

const BASE = argValue(process.argv, 'base', 'http://127.0.0.1:5173')
const PORT = Number(argValue(process.argv, 'port', '9400'))
const USER = argValue(process.argv, 'user', process.env.E2E_USER || 'test')
const PASS = argValue(process.argv, 'pass', process.env.E2E_PASS || '123456')
const NO_LOGIN = process.argv.includes('--no-login')
const SHOTS = argValue(process.argv, 'shots', '')

const SPECS = [
  // 首页是启动页：本月概览 + 每日柱状图
  { name: 'index', path: '/pages/index/index', expect: ['本月支出'], loginOnly: ['日均支出'] },
  { name: 'list', path: '/pages/list/list', expect: ['账单'], loginOnly: ['回收站'] },
  { name: 'stats', path: '/pages/stats/stats', expect: ['报表', '日历'], loginOnly: ['大类', '小类'] },
  { name: 'edit', path: '/pages/edit/edit', expect: ['支出', '收入', '转账'] },
  { name: 'accounts', path: '/pages/accounts/accounts', expect: ['资产'] },
  { name: 'categories', path: '/pages/categories/categories', expect: ['分类'] },
  { name: 'budget', path: '/pages/budget/budget', expect: ['预算'] },
  // 账单明细：无筛选，只有范围内流水；空范围只留合计卡和空态
  { name: 'bills', path: '/pages/bills/bills', expect: ['支出合计'], loginOnly: ['收入合计'] },
  { name: 'mine', path: '/pages/mine/mine', expect: ['团子账本'] },
  // 账号安全已独立成页：改密码 + 绑定/修改邮箱
  { name: 'security', path: '/pages/security/security', expect: ['修改密码'], loginOnly: ['当前邮箱'] },
  // 邮箱注册：第一步发码；第二步没带中间态时应显示过期兜底
  { name: 'email', path: '/pages/email/email', expect: ['邮箱注册'] },
  { name: 'email-setup', path: '/pages/email-setup/email-setup', expect: ['验证已过期'] },
]

const BAD_MARKERS = ['¥NaN', 'NaN.NaN', 'undefined']

const profile = join(process.env.TEMP || '.', 'dango-e2e-profile-' + PORT)
const browser = launchBrowser({ port: PORT, profile, url: BASE + '/' })
const failures = []

try {
  const page = await attach({ port: PORT })
  await page.enable()

  async function visit(path, { settle = 1800 } = {}) {
    page.errors.length = 0
    await page.js('location.hash = ' + JSON.stringify(path))
    await page.wait(settle)
    await page.js('window.scrollTo(0, 0)')
  }

  await page.wait(4000)
  await page.send('Page.navigate', { url: BASE + '/' })
  await page.wait(2000)

  if (!NO_LOGIN) {
    await visit('/pages/mine/mine', { settle: 1200 })
    // 已登录时「我的」页没有账号密码输入框，直接跳过登录步骤
    const inputCount = await page.js('document.querySelectorAll("input").length')
    if (inputCount >= 2) {
      const boxes = JSON.parse(await page.js(
        'JSON.stringify(Array.from(document.querySelectorAll("input")).map(function(i){var r=i.getBoundingClientRect();return [Math.round(r.left+r.width/2),Math.round(r.top+r.height/2)]}))',
      ))
      await page.clickAt(boxes[0][0], boxes[0][1])
      await page.send('Input.insertText', { text: USER })
      await page.clickAt(boxes[1][0], boxes[1][1])
      await page.send('Input.insertText', { text: PASS })
      await page.wait(300)
      const btn = await page.center('.btn-primary')
      await page.clickAt(btn[0], btn[1])
      await page.wait(2500)
    }
    const loggedIn = await page.js('document.querySelectorAll("input").length < 2')
    if (!loggedIn) failures.push('登录失败：' + USER)
  }

  for (const spec of SPECS) {
    await visit(spec.path)
    const text = await page.js('document.body.innerText')
    const body = (text || '').replace(/\s+/g, ' ')
    const errors = page.errors.slice()

    for (const word of spec.expect) {
      if (!body.includes(word)) failures.push(spec.name + '：缺少文案「' + word + '」')
    }
    if (!NO_LOGIN) {
      for (const word of spec.loginOnly || []) {
        if (!body.includes(word)) failures.push(spec.name + '：登录态下缺少「' + word + '」')
      }
    }
    for (const marker of BAD_MARKERS) {
      if (body.includes(marker)) failures.push(spec.name + '：出现异常标记 ' + marker)
    }
    for (const e of errors) failures.push(spec.name + '：' + e)
    if (SHOTS) await page.shot(join(SHOTS, spec.name + '.png'))

    console.log((errors.length ? 'FAIL ' : 'ok   ') + spec.name + '  ' + body.slice(0, 90))
  }

  page.close()
} finally {
  browser.close()
}

if (failures.length) {
  console.log('\n[失败项]')
  for (const f of failures) console.log('  - ' + f)
  process.exitCode = 1
} else {
  console.log('\n全部页面通过冒烟检查：' + SPECS.length + ' 页')
}