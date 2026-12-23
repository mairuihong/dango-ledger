#!/usr/bin/env node
/**
 * 前端单元测试（纯 node，无第三方依赖）。
 *
 * 目前覆盖记账键盘的算式引擎 utils/calc.uts：整数分、优先级、除零、百分比、重复运算。
 * .uts 不能直接被 node 加载，所以先把类型剥掉写成临时 .mts 再 import。
 *
 * 用法：node scripts/test-frontend.mjs
 */
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { fileURLToPath, pathToFileURL } from 'node:url'
// 与 check-frontend.mjs 一样动态探测：Node 22.13+ 才有 stripTypeScriptTypes。
let stripTypeScriptTypes = null
try {
  const nodeModule = await import('node:module')
  if (typeof nodeModule.stripTypeScriptTypes === 'function') stripTypeScriptTypes = nodeModule.stripTypeScriptTypes
} catch {
  stripTypeScriptTypes = null
}
if (!stripTypeScriptTypes) {
  console.log('Node ' + process.version + ' 不支持 stripTypeScriptTypes，需要 22.13+ 才能跑前端单测')
  process.exit(1)
}

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')

let failed = 0
let passed = 0
function check(name, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected)
  if (ok) passed++
  else {
    failed++
    console.log('  FAIL ' + name + '  实际 ' + JSON.stringify(actual) + ' 期望 ' + JSON.stringify(expected))
  }
}

/** 语言包桩：date.uts 依赖 @/i18n/index，node 里解析不了别名，换成等价最小实现。 */
const WEEK_STUB = ['一', '二', '三', '四', '五', '六', '日']
const MONTH_STUB = ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月']

const STUB_SOURCE = [
  "export function getLocale() { return globalThis.__dangoTestLocale || 'zh-Hans' }",
  "export function t(key, params) {",
  "  if (key === 'date.monthTitle') return params.year + '年' + params.month + '月'",
  "  if (key.startsWith('calendar.week')) return WEEK_STUB[parseInt(key.slice(13)) - 1]",
  "  if (key.startsWith('date.m')) return MONTH_STUB[parseInt(key.slice(6)) - 1]",
  "  return key",
  "}",
  "const WEEK_STUB = globalThis.__WEEK_STUB",
  "const MONTH_STUB = globalThis.__MONTH_STUB",
].join('\n')

/** api.uts 桩：offline.uts 只需要当前账本 id。 */
function stubApi(source) {
  if (!source.includes("'@/services/api.uts'")) return source
  return source.replace(
    /import \{[^}]*\} from '@\/services\/api\.uts'/m,
    // 空串是合法值（还没切过账本），只有 undefined 才当默认账本，否则离线分区测试失真
    "export function getCurrentLedgerId() { return globalThis.__dangoLedger === undefined ? 'L1' : globalThis.__dangoLedger }"
  )
}

/** session.uts 桩：offline.uts 只用 loadSession() 里的 username 做缓存分区。 */
function stubSession(source) {
  if (!source.includes("'@/utils/session.uts'")) return source
  return source.replace(
    /import \{[^}]*\} from '@\/utils\/session\.uts'/m,
    "function loadSession() { return { username: globalThis.__dangoUser || '' } }"
  )
}

function stubI18n(source) {
  if (!source.includes("'@/i18n/index'")) return source
  globalThis.__WEEK_STUB = WEEK_STUB
  globalThis.__MONTH_STUB = MONTH_STUB
  return source.replace(/import \{[^}]*\} from '@\/i18n\/index'/m, STUB_SOURCE)
}

async function loadUts(rel) {
  let source = fs.readFileSync(path.join(root, rel), 'utf8')
  source = stubSession(stubApi(stubI18n(source)))
  const js = stripTypeScriptTypes(source, { mode: 'strip' })
  const tmp = path.join(os.tmpdir(), 'dango-test-' + rel.replace(/[\\/]/g, '_') + '.mts')
  fs.writeFileSync(tmp, js, 'utf8')
  const mod = await import(pathToFileURL(tmp).href)
  fs.rmSync(tmp, { force: true })
  return mod
}

// 离线缓存用到的 uni 存储：node 里没有，用 Map 顶替
const storage = new Map()
globalThis.uni = {
  setStorageSync(key, value) {
    storage.set(key, value)
  },
  getStorageSync(key) {
    return storage.has(key) ? storage.get(key) : ''
  },
  removeStorageSync(key) {
    storage.delete(key)
  },
}

const calc = await loadUts('dango-frontend/utils/calc.uts')
const { applyOperator, evaluateFormula, percentOf, isOperatorKey, DIVIDE_BY_ZERO } = calc

// 基础四则（单位：分）
check('1.00 + 2.00', applyOperator(100, 200, '+'), 300)
check('5.00 − 3.20', applyOperator(500, 320, '−'), 180)
// 两个操作数都是「分」：2.50 × 4.00 = 10.00，10.00 ÷ 4.00 = 2.50
check('2.50 × 4.00', applyOperator(250, 400, '×'), 1000)
check('10.00 ÷ 4.00', applyOperator(1000, 400, '÷'), 250)
check('10.00 ÷ 3.00 四舍五入', applyOperator(1000, 300, '÷'), 333)
check('除零', applyOperator(1000, 0, '÷'), DIVIDE_BY_ZERO)
check('0.00 ÷ 0', applyOperator(0, 0, '÷'), DIVIDE_BY_ZERO)

// 优先级：12 + 3 × 2 = 18.00
check('12 + 3 × 2', evaluateFormula([1200, 300, 200], ['+', '×']), 1800)
check('12 × 3 + 2', evaluateFormula([1200, 300, 200], ['×', '+']), 3800)
check('100 ÷ 4 ÷ 5', evaluateFormula([10000, 400, 500], ['÷', '÷']), 500)
check('1 + 2 + 3', evaluateFormula([100, 200, 300], ['+', '+']), 600)
check('100 − 1 − 2', evaluateFormula([10000, 100, 200], ['−', '−']), 9700)
check('算式里除零', evaluateFormula([100, 3, 0], ['+', '÷']), DIVIDE_BY_ZERO)
check('先乘后除', evaluateFormula([200, 300, 400], ['×', '÷']), 150)

// 百分比：单独 10% → 0.10；算式里 200 + 10% → 200 + 20.00
check('单独 10%', percentOf(1000, 1000, false), 10)
check('算式里 200 的 10%', percentOf(1000, 20000, true), 2000)

// 运算符识别
check('识别 +', isOperatorKey('+'), true)
check('识别 ×', isOperatorKey('×'), true)
check('识别数字', isOperatorKey('7'), false)

// ---- 日期本地化：周起始日 / 表头轮转 / 空位 / 月份短名 ----
const dateUtils = await loadUts('dango-frontend/utils/date.uts')
const { firstDayOfWeek, orderedWeekdays, gridOffset, weekdayLabel, monthShort, firstWeekday, shiftDate } = dateUtils

check('zh-Hans 周一开头', firstDayOfWeek('zh-Hans'), 1)
check('en 周日开头', firstDayOfWeek('en'), 0)
check('zh-Hant 周日开头', firstDayOfWeek('zh-Hant'), 0)
check('ar 周六开头', firstDayOfWeek('ar'), 6)
check('zh-Hans 表头顺序', orderedWeekdays('zh-Hans'), ['一', '二', '三', '四', '五', '六', '日'])
check('en 表头顺序', orderedWeekdays('en'), ['日', '一', '二', '三', '四', '五', '六'])
check('2026-07 周一基首日', firstWeekday('2026-07'), 2)
check('2026-07 周一开头空位', gridOffset('2026-07', 'zh-Hans'), 2)
check('2026-07 周日开头空位', gridOffset('2026-07', 'en'), 3)
check('2026-11 周日开头空位', gridOffset('2026-11', 'en'), 0)
check('2026-11 周一开头空位', gridOffset('2026-11', 'zh-Hans'), 6)
check('2026-11-02 是周一', weekdayLabel('2026-11-02', 'zh-Hans'), '一')
check('2026-11-01 是周日', weekdayLabel('2026-11-01', 'zh-Hans'), '日')
check('月份短名 11', monthShort('2026-11'), '11月')
check('非法月份原样返回', monthShort('2026-13'), '2026-13')

// 记账页「今天 / 昨天」：跨月、跨年、闰日都要正确
check('昨天跨月', shiftDate('2026-12-01', -1), '2026-11-30')
check('昨天跨年', shiftDate('2027-01-01', -1), '2026-12-31')
check('昨天落在闰日', shiftDate('2028-03-01', -1), '2028-02-29')
check('今天不动', shiftDate('2026-11-27', 0), '2026-11-27')

// ---- 金额：字符串 ↔ 分，全整数运算，避免浮点误差 ----
function moneyError(input) {
  try {
    yuanToCents(input)
    return 'no-error'
  } catch (e) {
    return e.message
  }
}
const moneyUtils = await loadUts('dango-frontend/utils/money.uts')
const { yuanToCents, centsToInput, formatCents } = moneyUtils

check('12.50 → 1250 分', yuanToCents('12.50'), 1250)
check('12.5 → 1250 分', yuanToCents('12.5'), 1250)
check('0.07 → 7 分（浮点修正）', yuanToCents('0.07'), 7)
check('1.005 因二进制浮点取 100（与前端一致）', yuanToCents('1.005'), 100)
check('负金额', yuanToCents('-3.20'), -320)
check('前后空格', yuanToCents('  8.88  '), 888)
check('空串报错', moneyError(''), 'error.amountRequired')
check('非数字报错', moneyError('abc'), 'error.amountInvalid')
check('1250 → 12.50', centsToInput(1250), '12.50')
check('5 → 0.05', centsToInput(5), '0.05')
check('0 → 0.00', centsToInput(0), '0.00')
check('-1 → -0.01', centsToInput(-1), '-0.01')
check('格式化带货币符号', formatCents(-1250), '¥-12.50')
check('分 → 字符串 → 分 可逆', yuanToCents(centsToInput(35980)), 35980)

// ---- 分类名本地化：系统分类走 i18n_key，自定义分类用用户名字 ----
const categoryUtils = await loadUts('dango-frontend/utils/category.uts')
const { categoryLabel } = categoryUtils
check('系统分类走 key', categoryLabel({ i18n_key: 'food', name: '餐饮' }), 'category.food')
check('自定义分类用名字', categoryLabel({ i18n_key: '', name: '早餐' }), '早餐')
check('空名字回退未分类', categoryLabel({ i18n_key: '', name: '' }), 'category.uncategorized')
check('null 回退未分类', categoryLabel(null), 'category.uncategorized')

// ---- 月份辅助：跨年偏移、闰月天数、日期拼接、最近月份序列 ----
const { shiftMonth, daysInMonth, dayText, recentMonths, localMonth, localNoonIso, todayIso, monthTitle } = dateUtils
check('shiftMonth 跨年后退', shiftMonth('2026-01', -1), '2025-12')
check('shiftMonth 跨年前进', shiftMonth('2026-12', 1), '2027-01')
check('闰年 2 月 29 天', daysInMonth('2024-02'), 29)
check('平年 2 月 28 天', daysInMonth('2026-02'), 28)
check('dayText 补零', dayText('2026-11', 9), '2026-11-09')
check('recentMonths 长度', recentMonths(6).length, 6)
check('recentMonths 末位是本月', recentMonths(1)[0], localMonth())
check('localMonth 是 YYYY-MM', localMonth().length, 7)
check('todayIso 是 ISO 时间', /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(todayIso()), true)
check('localNoonIso 是 ISO 时间', /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(localNoonIso('2026-11-27')), true)
check('monthTitle 用语言包模板', monthTitle('2026-11'), '2026年11月')

// ---- 复数消息：en 必须是 zero|one|many 三段，中文不需要 ----
const enMsgs = JSON.parse(fs.readFileSync(path.join(root, 'dango-frontend/i18n/messages/en.json'), 'utf8'))
const zhMsgs = JSON.parse(fs.readFileSync(path.join(root, 'dango-frontend/i18n/messages/zh-Hans.json'), 'utf8'))
const enCount = enMsgs.accounts.accountCount
check('en 复数三段', enCount.split('|').length, 3)
check('en 复数带 {n}', enCount.includes('{n}'), true)
check('en 单数段', enCount.split('|')[1].trim(), '{n} account')
check('zh 无复数管道', zhMsgs.accounts.accountCount.includes('|'), false)
// ---- 离线页面快照：写读一致、账本隔离、坏数据兜底 ----
const offline = await loadUts('dango-frontend/utils/offline.uts')
globalThis.__dangoLedger = 'L1'
offline.saveScope('home', { overview: { expense: 1200 }, budget: 5000 })
const homeSnap = offline.readScope('home')
check('快照能读回', homeSnap.data.overview.expense, 1200)
check('快照盖了时间戳', typeof homeSnap.at, 'number')
check('没存过的 scope 返回 null', offline.readScope('stats.2026-12'), null)
globalThis.__dangoLedger = 'L2'
check('换账本读不到别人的快照', offline.readScope('home'), null)
globalThis.__dangoLedger = 'L1'
storage.set('dango.cache.scope.L1.broken', 'not json')
check('坏 JSON 退回 null', offline.readScope('broken'), null)
offline.clearScope('home')
check('清掉后读不到', offline.readScope('home'), null)
check('时间戳格式化 HH:mm', offline.cacheClock(new Date(2026, 11, 2, 9, 5).getTime()), '09:05')

// 没手动切过账本时 getCurrentLedgerId() 为空，分区要退回用户名，否则同设备换账号会串缓存
globalThis.__dangoLedger = ''
globalThis.__dangoUser = 'alice'
offline.saveScope('home', { overview: { expense: 999 } })
check('未切账本按用户名分区', offline.readScope('home') !== null, true)
globalThis.__dangoUser = 'bob'
check('换账号读不到上一个账号的快照', offline.readScope('home'), null)
globalThis.__dangoUser = ''
check('没有用户名时退回 anon 分区', offline.readScope('home'), null)

console.log('')
if (failed) {
  console.log('frontend tests FAILED: ' + failed + ' failed, ' + passed + ' passed')
  process.exit(1)
}
console.log('frontend tests passed: ' + passed + ' checks')
