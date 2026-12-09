// H5 逐页冒烟：登录后遍历全部 21 个页面，检查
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
const USER = argValue(process.argv, 'user', process.env.E2E_USER || 'demo87431')
const PASS = argValue(process.argv, 'pass', process.env.E2E_PASS || '123456')
const NO_LOGIN = process.argv.includes('--no-login')
const SHOTS = argValue(process.argv, 'shots', '')

const SPECS = [
  { name: 'index', path: '/pages/index/index', expect: ['团子账本'], loginOnly: ['本月支出'] },
  { name: 'list', path: '/pages/list/list', expect: ['月账单'], loginOnly: ['搜索'] },
  { name: 'stats', path: '/pages/stats/stats', expect: ['支出报表'], loginOnly: ['分类排行'] },
  { name: 'edit', path: '/pages/edit/edit', expect: ['支出', '收入', '转账'] },
  { name: 'accounts', path: '/pages/accounts/accounts', expect: ['资产'] },
  { name: 'categories', path: '/pages/categories/categories', expect: ['分类'] },
  { name: 'calendar', path: '/pages/calendar/calendar', expect: ['日历'] },
  { name: 'budget', path: '/pages/budget/budget', expect: ['预算'] },
  { name: 'import', path: '/pages/import/import', expect: ['导入'] },
  { name: 'recurring', path: '/pages/recurring/recurring', expect: ['周期'] },
  { name: 'annual', path: '/pages/annual/annual', expect: ['年度'] },
  { name: 'trash', path: '/pages/trash/trash', expect: ['回收站'] },
  { name: 'security', path: '/pages/security/security', expect: ['账号'] },
  { name: 'mine', path: '/pages/mine/mine', expect: ['团子账本'] },
  // P3 新增页面：分账/模板/债务/目标/外币/标签/账本
  { name: 'ledgers', path: '/pages/ledgers/ledgers', expect: ['当前账本'], loginOnly: ['新建账本'] },
  { name: 'splits', path: '/pages/splits/splits', expect: ['待结算合计'], loginOnly: ['按人汇总'] },
  { name: 'tags', path: '/pages/tags/tags', expect: ['标签库'] },
  { name: 'notifications', path: '/pages/notifications/notifications', expect: ['只看未读'], loginOnly: ['全部已读'] },
  { name: 'templates', path: '/pages/templates/templates', expect: ['记账模板'] },
  { name: 'debts', path: '/pages/debts/debts', expect: ['待收', '待还'] },
  { name: 'goals', path: '/pages/goals/goals', expect: ['新建储蓄目标'] },
  { name: 'fx', path: '/pages/fx/fx', expect: ['汇率', '基准币种'] },
  // P1：操作审计（owner/admin 可见）
  { name: 'audit', path: '/pages/audit/audit', expect: ['操作记录'] },
  // AI 记账：模型配置页
  { name: 'ai', path: '/pages/ai/ai', expect: ['AI 记账'], loginOnly: ['模型配置'] },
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
