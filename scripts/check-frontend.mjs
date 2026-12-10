#!/usr/bin/env node
/**
 * 前端静态检查（跨平台，CI 用）。
 *
 * 覆盖 check.ps1 里原本用 PowerShell 做的 manifest / pages / 页面文件检查，
 * 并补上 i18n 语言包对齐、.uvue <script setup> 语法、模板硬编码中文告警。
 * 不产出编译结果：真正编译仍由 HBuilderX（发行）完成。
 *
 * 用法：
 *   node scripts/check-frontend.mjs            # 全量检查
 *   node scripts/check-frontend.mjs --quiet    # 只输出错误
 */
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { fileURLToPath } from 'node:url'
import { execFileSync } from 'node:child_process'

// stripTypeScriptTypes 是 Node 22.13+ / 23 才有的内置能力，Node 20 上直接 import 会
// 抛 "does not provide an export named"。这里动态探测：拿不到就跳过 uvue 语法检查，
// 让流水线给出可读提示，而不是一行 SyntaxError 直接挂掉。
let stripTypeScriptTypes = null
try {
  const nodeModule = await import('node:module')
  if (typeof nodeModule.stripTypeScriptTypes === 'function') stripTypeScriptTypes = nodeModule.stripTypeScriptTypes
} catch {
  stripTypeScriptTypes = null
}

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const frontend = path.join(root, 'dango-frontend')

const errors = []
const warnings = []
const quiet = process.argv.includes('--quiet')

function ok(label, detail = '') {
  if (!quiet) console.log('  ok   ' + label + (detail ? '  ' + detail : ''))
}
function fail(label, detail) {
  errors.push(label + (detail ? '  ' + detail : ''))
  console.log('  FAIL ' + label + (detail ? '  ' + detail : ''))
}
function warn(label, detail) {
  warnings.push(label + (detail ? '  ' + detail : ''))
  if (!quiet) console.log('  WARN ' + label + (detail ? '  ' + detail : ''))
}
function read(rel) {
  return fs.readFileSync(path.join(frontend, rel), 'utf8')
}
function section(name) {
  if (!quiet) console.log('\n[' + name + ']')
}

// ---------- 1. manifest ----------
section('manifest')
let manifestText = ''
try {
  manifestText = read('manifest.json')
} catch (e) {
  fail('manifest.json 可读', e.message)
}
if (manifestText) {
  if (!/"uni-app-x"\s*:\s*\{/.test(manifestText)) fail('manifest 缺少 uni-app-x 段')
  else if (!/"vapor"\s*:\s*true/.test(manifestText)) fail('manifest 未开启 vapor 蒸汽模式')
  else ok('uni-app x 蒸汽模式')

  // HBuilderX 发行会把 mp-weixin.appid 写成 null，必须还原成空串再提交
  if (/"mp-weixin"\s*:\s*\{[\s\S]*?"appid"\s*:\s*null/.test(manifestText)) {
    fail('manifest.mp-weixin.appid 被发行改成了 null', '用 node scripts/patch-dist.mjs --fix-appid 还原')
  } else ok('mp-weixin.appid 形态正常')
}

// ---------- 2. pages ----------
section('pages')
let pages = null
try {
  pages = JSON.parse(read('pages.json').replace(/^\uFEFF/, ''))
  ok('pages.json 可解析')
} catch (e) {
  fail('pages.json 可解析', e.message)
}
let pageCount = 0
if (pages && Array.isArray(pages.pages)) {
  for (const page of pages.pages) {
    pageCount++
    const file = path.join(frontend, page.path + '.uvue')
    if (!fs.existsSync(file)) fail('页面文件缺失', page.path + '.uvue')
  }
  ok('页面文件齐全', pageCount + ' 个页面')
}

// ---------- 3. i18n ----------
section('i18n')
const messagesDir = path.join(frontend, 'i18n', 'messages')
const localeFiles = fs.existsSync(messagesDir)
  ? fs.readdirSync(messagesDir).filter((n) => n.endsWith('.json')).sort()
  : []
let indexSource = ''
try {
  indexSource = read(path.join('i18n', 'index.ts'))
} catch (e) {
  fail('i18n/index.ts 可读', e.message)
}
let declared = []
const declaredMatch = /SUPPORTED_LOCALES[^=]*=\s*\[([^\]]+)\]/.exec(indexSource)
if (declaredMatch) {
  declared = declaredMatch[1].split(',').map((s) => s.trim().replace(/['"]/g, '')).filter(Boolean)
}
if (!declared.length) fail('SUPPORTED_LOCALES 可解析')
else {
  const filesAsLocale = localeFiles.map((n) => n.replace(/\.json$/, ''))
  const missingFile = declared.filter((l) => filesAsLocale.indexOf(l) < 0)
  const extraFile = filesAsLocale.filter((l) => declared.indexOf(l) < 0)
  if (missingFile.length) fail('语言包缺失', missingFile.join(','))
  else if (extraFile.length) fail('语言包未被 SUPPORTED_LOCALES 引用', extraFile.join(','))
  else ok('语言包与 SUPPORTED_LOCALES 一致', declared.join(' / '))
}

function flatten(obj, prefix = '', out = {}) {
  for (const key of Object.keys(obj)) {
    const value = obj[key]
    const full = prefix ? prefix + '.' + key : key
    if (value && typeof value === 'object' && !Array.isArray(value)) flatten(value, full, out)
    else out[full] = value
  }
  return out
}
const tokens = (text) => {
  const set = new Set()
  const re = /\{([a-zA-Z0-9_]+)(?:\s*[|,][^}]*)?\}/g
  let m
  while ((m = re.exec(String(text)))) set.add(m[1])
  return set
}
const flatByLocale = {}
for (const locale of declared) {
  const file = path.join(messagesDir, locale + '.json')
  if (!fs.existsSync(file)) continue
  try {
    flatByLocale[locale] = flatten(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch (e) {
    fail('语言包 JSON 不合法', locale + '.json: ' + e.message)
  }
}
const locales = Object.keys(flatByLocale)
if (locales.length > 1) {
  const base = locales[0]
  const baseKeys = Object.keys(flatByLocale[base])
  for (const locale of locales.slice(1)) {
    const keys = Object.keys(flatByLocale[locale])
    const missing = baseKeys.filter((k) => keys.indexOf(k) < 0)
    const extra = keys.filter((k) => baseKeys.indexOf(k) < 0)
    if (missing.length) fail(locale + ' 缺 key', missing.slice(0, 8).join(', ') + (missing.length > 8 ? ' ...' : ''))
    if (extra.length) fail(locale + ' 多 key', extra.slice(0, 8).join(', ') + (extra.length > 8 ? ' ...' : ''))
  }
  // 占位符一致性：同一个 key 在每种语言里必须引用同一组 {name}
  let tokenMismatch = 0
  for (const key of baseKeys) {
    const expected = tokens(flatByLocale[base][key])
    for (const locale of locales.slice(1)) {
      const value = flatByLocale[locale][key]
      if (value === undefined) continue
      const actual = tokens(value)
      const diff = [...expected].filter((t) => !actual.has(t)).concat([...actual].filter((t) => !expected.has(t)))
      if (diff.length) {
        tokenMismatch++
        if (tokenMismatch <= 5) fail('占位符不一致', locale + ' ' + key + ' → ' + diff.join(','))
      }
    }
  }
  if (!tokenMismatch) ok('占位符一致', baseKeys.length + ' key × ' + locales.length + ' 语言')
}

// ---------- 4. .uvue <script setup> 语法 ----------
section('uvue script')
function uvueFiles(dir, acc = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === 'unpackage') continue
      uvueFiles(full, acc)
    } else if (entry.name.endsWith('.uvue')) acc.push(full)
  }
  return acc
}
const uvues = fs.existsSync(frontend) ? uvueFiles(frontend) : []
let scriptChecked = 0
const tmpFiles = []
if (uvues.length && !stripTypeScriptTypes) {
  warn('跳过 uvue script 语法检查', 'Node ' + process.version + ' 没有 stripTypeScriptTypes（需要 22.13+）')
}
for (const file of uvues) {
  if (!stripTypeScriptTypes) break
  const source = fs.readFileSync(file, 'utf8')
  const m = /<script[^>]*>([\s\S]*?)<\/script>/.exec(source)
  if (!m) continue
  const rel = path.relative(root, file).replace(/\\/g, '/')
  const body = m[1]
  let js = body
  try {
    js = stripTypeScriptTypes(body, { mode: 'strip' })
  } catch (e) {
    fail('类型剥离失败', rel + ': ' + e.message.split('\n')[0])
    continue
  }
  const tmp = path.join(os.tmpdir(), 'dango-uvue-' + (tmpFiles.length + 1) + '.mjs')
  fs.writeFileSync(tmp, js, 'utf8')
  tmpFiles.push(tmp)
  try {
    execFileSync(process.execPath, ['--check', tmp], { stdio: 'pipe' })
    scriptChecked++
  } catch (e) {
    const out = String(e.stderr || e.stdout || e.message)
    fail('script 语法错误', rel + ' → ' + out.split('\n').filter(Boolean).slice(0, 3).join(' | '))
  }
}
for (const tmp of tmpFiles) fs.rmSync(tmp, { force: true })
if (!stripTypeScriptTypes) {
  // 上面已经 warn 过，这里不再输出一条看似通过的 ok。
} else if (!errors.length || scriptChecked) ok('script 语法可解析', scriptChecked + ' 个 .uvue')

// ---------- 5. 模板硬编码中文（告警） ----------
section('模板硬编码')
const CJK = /[\u4e00-\u9fff]/
let cjkHits = 0
for (const file of uvues) {
  const source = fs.readFileSync(file, 'utf8')
  const m = /<template>([\s\S]*?)<\/template>/.exec(source)
  if (!m) continue
  const rel = path.relative(root, file).replace(/\\/g, '/')
  const startLine = source.slice(0, m.index + m[0].indexOf('>') + 1).split('\n').length - 1
  // 去掉多行 HTML 注释（换成等量的换行，行号不偏移）再扫
  const body = m[1].replace(/<!--[\s\S]*?-->/g, (block) => block.replace(/[^\n]/g, ''))
  const lines = body.split('\n')
  lines.forEach((line, i) => {
    if (line.indexOf('{{') >= 0 || line.trim().startsWith('<!--')) return
    if (!CJK.test(line)) return
    // 去掉 {{ }} 表达式后再判一次
    const stripped = line.replace(/\{\{[\s\S]*?\}\}/g, '')
    if (!CJK.test(stripped)) return
    cjkHits++
    if (cjkHits <= 10) warn('模板里出现中文字面量', rel + ':' + (startLine + i) + '  ' + line.trim().slice(0, 60))
  })
}
if (cjkHits > 10) warn('仍有中文字面量', '共 ' + cjkHits + ' 处（前 10 处已列出）')
else if (cjkHits === 0) ok('模板无中文字面量')

// ---------- 6. 关键 CSS 契约（P1-4 / P1-5 / P1-6 的验收点） ----------
section('关键 CSS 契约')
const tabbar = path.join(frontend, 'components/DangoTabBar.uvue')
const editPage = path.join(frontend, 'pages/edit/edit.uvue')
const editPageSource = fs.existsSync(editPage) ? fs.readFileSync(editPage, 'utf8') : ''
const appSource = read('App.uvue')
const contract = (label, file, needle, hint) => {
  const source = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : ''
  if (source.indexOf(needle) >= 0) ok(label, hint)
  else fail(label, hint + '（缺 ' + needle + '）')
}
contract('底栏吃底部安全区', tabbar, 'env(safe-area-inset-bottom)', 'padding-bottom 用 max(env(...) - 11px, 10px)')
contract('底栏吃左右安全区', tabbar, 'env(safe-area-inset-left)', '横屏刘海机型不压 tab')
contract('底栏左侧间距兜底 24rpx', tabbar, 'max(24rpx,', '无安全区机型也不贴边')
contract('底栏胶囊 min-height', tabbar, 'min-height: 116rpx', '字体放大时胶囊可撑高')
contract('底栏 tab 项 min-height', tabbar, 'min-height: 96rpx', '触控热区 ≥ 96rpx')
contract('横屏收窄胶囊', tabbar, 'max-width: 680rpx', '平板/横放手机不拉满')
contract('RTL 镜像', tabbar, 'flex-direction: row-reverse', 'ar/fa/he/ur 从右往左')
contract('玻璃态背景', tabbar, 'backdrop-filter: blur(28px)', '磨砂底板（App 端 backdrop-filter 只接受 none|blur()，不能用 saturate 组合值）')
contract('加号不被裁剪', tabbar, 'overflow: visible', 'wrap 与 host 都放开裁剪')
contract('键盘键命中 84rpx', editPage, 'height: 84rpx', '≈44px @393 宽')
contract('键盘加百分号键', editPage, 'keypad-pct', '四则运算 + %')
contract('键盘按键有按压反馈', editPage, 'hover-class="key-hover"', '触控可见反馈')
const tabHover = (fs.readFileSync(tabbar, 'utf8').match(/hover-class="tab-item-hover"/g) || []).length
if (tabHover >= 4) ok('四个 tab 都有按压态', tabHover + ' 处')
else fail('tab 按压态不足', '只有 ' + tabHover + ' 处，应为 4')
const zh = path.join(frontend, 'i18n/messages/zh-Hans.json')
contract('键盘除零提示有文案', zh, '"divideByZero"', 'edit.divideByZero')

// 横滑行容器必须放开裁剪：uni-app x 的 view 默认 overflow: hidden，
// 行内 flex 子元素会被裁掉，scroll-view 拿不到溢出宽度（表现为「内容超宽却滑不动」）。
const hscrollRows = ['tag-chips', 'suggest-row', 'sub-chips']
const missingOverflow = []
for (const cls of hscrollRows) {
  const m = editPageSource.match(new RegExp('\\.' + cls + ' \\{([^}]*)\\}'))
  if (!m) { missingOverflow.push(cls + '(无样式)'); continue }
  if (!/overflow:\s*visible/.test(m[1])) missingOverflow.push(cls)
}
if (missingOverflow.length === 0) ok('横滑行容器放开裁剪', hscrollRows.join(' / ') + ' 都有 overflow: visible')
else fail('横滑行容器被裁剪', missingOverflow.join(', ') + ' 缺 overflow: visible（横滑会滑不动）')

// 能滑 ≠ 看得出能滑：横滑行右缘要有渐隐、分类区要露第三行 + 底部渐隐。
// 渐隐层用 --surface 同色渐变，内容不溢出时与卡片同色、等于隐形，不需要运行时测量。
const fadeRule = editPageSource.match(/.hscroll-fade \{([^}]*)\}/)
if (!fadeRule) fail('横滑行缺右缘渐隐', '.hscroll-fade 未定义（看不出还能滑）')
else if (!/pointer-events:\s*none/.test(fadeRule[1]) || !/linear-gradient/.test(fadeRule[1])) {
  fail('横滑渐隐层写法不全', '.hscroll-fade 需要 pointer-events: none + linear-gradient')
} else ok('横滑行右缘有渐隐', 'pointer-events: none + linear-gradient')
if (!/\.cat-fade \{/.test(editPageSource)) fail('分类区缺底部渐隐', '.cat-fade 未定义')
else ok('分类区底部有渐隐', '第三整行 + 第四行探头 + 渐隐')

// 分类卡可视高度必须和内部纵向滚动容器一致，否则第三行会被外层再裁一刀。
const catBoxH = editPageSource.match(/\.cat-box \{([^}]*)\}/)
const catScrollH = editPageSource.match(/\.cat-vscroll \{([^}]*)\}/)
const heightOf = (block) => {
  const hit = block && block[1].match(/height:\s*(\d+)rpx/)
  return hit ? Number(hit[1]) : 0
}
if (heightOf(catBoxH) === 0 || heightOf(catBoxH) !== heightOf(catScrollH)) {
  fail('分类卡高度与滚动容器不一致', '.cat-box / .cat-vscroll 需同高，否则整行被外层裁掉')
} else ok('分类卡与滚动容器同高', heightOf(catBoxH) + 'rpx')
// 键盘展开时分类区必须让位，否则日期/币种/账户与备注全被键盘挡在屏幕外。
const keysRule = editPageSource.match(/\.edit-keys \.cat-box[^{]*\{([^}]*)\}/)
if (!keysRule) fail('键盘展开时分类区不让位', '缺 .edit-keys .cat-box 收窄规则')
else if (heightOf([null, keysRule[1]]) >= heightOf(catBoxH)) fail('键盘展开时分类区没变矮', '.edit-keys .cat-box 应小于 .cat-box')
else ok('键盘展开时分类区让位', heightOf([null, keysRule[1]]) + 'rpx < ' + heightOf(catBoxH) + 'rpx')

// 首屏总预算：键盘展开后 chips 行必须整行站在键盘上方，靠这三处让位，缺一处就会压掉半行。
const aiEntry = editPageSource.match(/class="tiny cat-ai"/)
if (!aiEntry) {
  fail('AI 入口又变回整行条', 'AI 入口必须放在分类卡表头（.cat-ai），不许独占一行挤首屏')
} else if (/.ai-collapsed \{/.test(editPageSource)) {
  fail('AI 折叠条样式残留', '.ai-collapsed 已废弃，入口在表头，样式应删除')
} else if (!/\.edit-keys \.chips \{/.test(editPageSource) || !/\.edit-keys \.sub-block \{/.test(editPageSource)) {
  fail('键盘展开时首屏没继续让位', '缺 .edit-keys .chips / .edit-keys .sub-block 收紧规则')
} else if (!/\.edit-keys \.sub-head \{[^}]*display:\s*none/.test(editPageSource)) {
  fail('键盘展开时细分块标题不让位', '.edit-keys .sub-head 需 display: none，否则备注框被键盘压住')
} else if (!/\.edit-keys \.note-hscroll \{[^}]*display:\s*none/.test(editPageSource) || !/class="hscroll note-hscroll"/.test(editPageSource)) {
  fail('键盘展开时常用备注 chips 半截露头', '备注 chips 要单独挂 .note-hscroll 并键盘态 display: none，别把细分块 hscroll 一起藏掉')
} else ok('首屏给 chips 行让位', 'AI 入口在表头 + 键盘态收紧 + 备注 chips 收走')

// 容器的底和它内部横向滚动渐隐必须同色：白渐隐压在有色底上会啃出一个白方块。
const tintedFades = [[/\.sub-block \{([^}]*)\}/, /\.sub-block \.hscroll-fade \{([^}]*)\}/, '细分带']]
for (const [bgRe, fadeRe, label] of tintedFades) {
  const bg = bgRe.exec(editPageSource)
  const fade = fadeRe.exec(editPageSource)
  const bgVar = bg && /background-color:\s*var\((--[a-z0-9-]+)\)/.exec(bg[1])
  const grads = fade && /linear-gradient\(([^;]*)\)/.exec(fade[1])
  const vars = grads ? [...grads[1].matchAll(/var\((--[a-z0-9-]+)\)/g)] : []
  const fadeEnd = vars.length ? [null, vars[vars.length - 1][1]] : null
  if (!bg || !fade) fail(label + '缺底色或渐隐规则', label + '需同时定义 background-color 与内部 .hscroll-fade')
  else if (!bgVar || !fadeEnd || bgVar[1] !== fadeEnd[1]) fail(label + '渐隐颜色与底色不一致', label + '底色 ' + (bgVar ? bgVar[1] : '?') + ' 与渐隐末端 ' + (fadeEnd ? fadeEnd[1] : '?') + ' 必须同色，否则白方块切入色带')
  else ok(label + '渐隐与底色同色', bgVar[1])
}

// 长金额（¥ 777777777.00）不能把键盘头部撑成两行：金额必须单行 + 按长度降字号。
const amountRule = editPageSource.match(/\.keypad-amount \{([^}]*)\}/)
if (!amountRule || !/white-space:\s*nowrap/.test(amountRule[1])) {
  fail('键盘金额会换行', '.keypad-amount 缺 white-space: nowrap')
} else if (!/:style="'font-size:' \+ amountFontSize/.test(editPageSource) || !/const amountFontSize = computed/.test(editPageSource)) {
  fail('键盘金额无自适应字号', '模板需绑定 amountFontSize，脚本需定义该 computed')
} else ok('键盘金额单行自适应', 'nowrap + 按长度降字号')

// 保存按钮必须有「未就绪」观感，不能金额为 0 也满色可点。
if (!/\.key-save-off \{/.test(editPageSource) || !/const canSubmit = computed/.test(editPageSource)) {
  fail('保存按钮缺未就绪态', '.key-save-off 样式 + canSubmit 计算都要有')
} else if (!/:class="[^"]*canSubmit[^"]*key-save-off/.test(editPageSource)) {
  fail('保存按钮未绑定未就绪态', '模板需按 canSubmit 切 key-save-off')
} else ok('保存按钮有未就绪态', 'canSubmit → key-save-off')

// 触控热区：文本型小按钮靠纵向 padding 撑到 44px，不能是 4rpx 的贴字热区。
const tapTargets = [
  { cls: 'sub-only', min: 12 },
  { cls: 'note-setting', min: 12 },
  { cls: 'tag-add', min: 12 },
]
const thinTap = tapTargets.filter((item) => {
  const block = editPageSource.match(new RegExp('\\.' + item.cls + ' \\{([^}]*)\\}'))
  const pad = block && block[1].match(/padding:\s*(\d+)rpx/)
  return !pad || Number(pad[1]) < item.min
})
if (thinTap.length === 0) ok('文本小按钮热区达标', tapTargets.map((i) => i.cls).join(' / ') + ' 纵向 padding ≥ 12rpx')
else fail('文本小按钮热区偏小', thinTap.map((i) => i.cls).join(', ') + ' 纵向 padding < 12rpx')
// 滑到尽头渐隐会挡住最后一枚 chip，必须按运行时的滚动位置收掉。
const endHide = [
  { label: '分类区', re: /v-if="!catAtEnd"/, hint: '分类区底部渐隐未按 catAtEnd 收掉' },
  {
    label: '横滑三行',
    re: /v-if="!subAtEnd"[\s\S]*?v-if="!suggestAtEnd"[\s\S]*?v-if="!tagAtEnd"/,
    hint: '横滑渐隐未按 atEnd 收掉',
  },
  { label: '测量', re: /uni\.createSelectorQuery\(\)/, hint: '缺 createSelectorQuery 测量可视宽' },
  { label: '滚动判定', re: /e\.detail\.scrollLeft \+ viewW >= e\.detail\.scrollWidth - \d+/, hint: '缺 scrollLeft+viewW>=scrollWidth 判定' },
]
for (const item of endHide) {
  if (!item.re.test(editPageSource)) fail('渐隐到尽头不收', item.hint)
}
if (endHide.every((item) => item.re.test(editPageSource))) ok('渐隐随滚动到尽头收掉', 'catAtEnd / sub/suggest/tagAtEnd + createSelectorQuery 测量')
for (const cls of ['--surface-0', '--surface-2-0']) {
  const themed = ['theme-light', 'theme-dark'].every((theme) => {
    const m = appSource.match(new RegExp('\\.' + theme + ' \\{([^}]*)\\}', 's'))
    return m && m[1].includes(cls)
  })
  if (!themed) fail('渐隐色变量缺主题', cls + ' 必须在 .theme-light / .theme-dark 都有')
  else ok('渐隐色变量双主题齐全', cls)
}

// ---------- 6.2 toast 统一入口 ----------
// H5 运行时（uni-app x 蒸汽模式）的 uni.showToast 不会在 duration 到期后收起弹层，
// 所有 toast 必须走 utils/toast.ts（H5 分支自己收尾），页面里不许再直调 uni.showToast。
section('toast 统一入口')
const toastUtil = path.join(frontend, 'utils/toast.ts')
contract('toast 工具存在', toastUtil, 'export function toast', '页面统一走 @/utils/toast')
contract('H5 分支按 duration 收尾', toastUtil, 'setToastVisible(false)', 'showToast 弹层不会自动消失')
const rawToast = []
for (const file of uvues) {
  if (fs.readFileSync(file, 'utf8').indexOf('uni.showToast(') >= 0) rawToast.push(path.basename(file))
}
if (rawToast.length === 0) ok('页面未直接调 uni.showToast', '统一入口 toast()')
else fail('页面绕过 toast 工具', rawToast.join(', '))

// ---------- 6.5 引用一致性：文案 key / 后端错误码 / api 方法 ----------
section('引用一致性')
const zhFlat = flatByLocale['zh-Hans'] || flatByLocale[locales[0]] || {}
const sourceFiles = []
for (const file of uvues) sourceFiles.push(file)
const utilsDir = path.join(frontend, 'utils')
if (fs.existsSync(utilsDir)) {
  for (const entry of fs.readdirSync(utilsDir)) {
    if (entry.endsWith('.uts') || entry.endsWith('.ts')) sourceFiles.push(path.join(utilsDir, entry))
  }
}
let missingKeys = 0
let keyRefs = 0
for (const file of sourceFiles) {
  const source = fs.readFileSync(file, 'utf8')
  const re = /\bt\('([A-Za-z0-9_.-]+)'\s*([+,)])/g
  let m
  while ((m = re.exec(source))) {
    if (m[2] === '+' || m[1].endsWith('.')) continue
    keyRefs++
    if (Object.prototype.hasOwnProperty.call(zhFlat, m[1])) continue
    missingKeys++
    if (missingKeys <= 8) fail('文案 key 未定义', path.relative(root, file).replace(/\\/g, '/') + ' → ' + m[1])
  }
}
if (!missingKeys) ok('文案 key 都有定义', keyRefs + ' 处 t(...) 字面量')

// 反向检查：语言包里定义了、但全项目没人引用的 key。死文案只会让 5 份语言包
// 一起变胖，也让「这个词到底用在哪」变成考古。动态拼接的前缀不算。
const DYNAMIC_PREFIXES = ['nav.', 'language.', 'tag.', 'category.', 'error.', 'date.', 'import.format.']
const referencedKeys = new Set()
for (const file of sourceFiles) {
  const source = fs.readFileSync(file, 'utf8')
  for (const m of source.matchAll(/\b(?:t|tn)\(\s*'([A-Za-z0-9_.-]+)'/g)) referencedKeys.add(m[1])
}
const deadKeys = Object.keys(zhFlat).filter(
  (k) => !referencedKeys.has(k) && !DYNAMIC_PREFIXES.some((prefix) => k.startsWith(prefix)),
)
if (deadKeys.length) warn('语言包有未引用的 key', deadKeys.length + ' 个：' + deadKeys.slice(0, 6).join(', ') + (deadKeys.length > 6 ? ' ...' : ''))
else ok('语言包没有多余 key', Object.keys(zhFlat).length + ' key 全部被引用')

// 后端错误码必须在语言包里有一一对应的 error.<code>
const errorsPy = fs.existsSync(path.join(root, 'dango-backend/app/errors.py'))
  ? fs.readFileSync(path.join(root, 'dango-backend/app/errors.py'), 'utf8')
  : ''
const backendCodes = new Set()
for (const m of errorsPy.matchAll(/AppError\(\s*"([a-zA-Z0-9_.-]+)"/g)) backendCodes.add(m[1])
for (const file of fs.existsSync(path.join(root, 'dango-backend/app/routers'))
  ? fs.readdirSync(path.join(root, 'dango-backend/app/routers'))
  : []) {
  if (!file.endsWith('.py')) continue
  const src = fs.readFileSync(path.join(root, 'dango-backend/app/routers', file), 'utf8')
  for (const m of src.matchAll(/AppError\(\s*"([a-zA-Z0-9_.-]+)"/g)) backendCodes.add(m[1])
}
const missingCodes = [...backendCodes].filter((code) => !Object.prototype.hasOwnProperty.call(zhFlat, 'error.' + code))
if (!backendCodes.size) warn('未解析到后端错误码', '检查 errors.py 的 AppError 写法')
else if (missingCodes.length) fail('后端错误码缺文案', missingCodes.join(', '))
else ok('后端错误码都有 error.<code> 文案', backendCodes.size + ' 个')

// api.uts 里声明的方法必须存在，页面调用的 api.group.method 不能写错名字
const apiSource = read(path.join('services', 'api.uts'))
const apiMethods = new Set()
for (const m of apiSource.matchAll(/^\t\t(?:async\s+)?([A-Za-z][A-Za-z0-9_]*)[<(]/gm)) apiMethods.add(m[1])
const apiGroups = new Set()
for (const m of apiSource.matchAll(/^\t([A-Za-z][A-Za-z0-9_]*):\s*\{/gm)) apiGroups.add(m[1])
let badCalls = 0
for (const file of uvues) {
  const source = fs.readFileSync(file, 'utf8')
  for (const m of source.matchAll(/\bapi\.([A-Za-z][A-Za-z0-9_]*)\.([A-Za-z][A-Za-z0-9_]*)/g)) {
    if (!apiGroups.has(m[1]) || !apiMethods.has(m[2])) {
      badCalls++
      if (badCalls <= 8) fail('调用了不存在的接口', path.relative(root, file).replace(/\\/g, '/') + ' → api.' + m[1] + '.' + m[2])
    }
  }
}
if (!badCalls) ok('页面调用的 api 方法都存在', apiGroups.size + ' 组接口')

// 页面数量与 pages.json 一致（新增页面必须同时注册）
const pageTuples = (pages && Array.isArray(pages.pages) ? pages.pages : []).map((p) => p.path)
const pagesOnDisk = uvues
  .map((f) => path.relative(frontend, f).replace(/\\/g, '/').replace(/.uvue$/, ''))
  .filter((p) => p.startsWith('pages/'))
const unregistered = pagesOnDisk.filter((p) => pageTuples.indexOf(p) < 0)
if (unregistered.length) fail('页面未注册到 pages.json', unregistered.join(', '))
else ok('页面注册齐全', pageTuples.length + ' 个')

// 静态资源引用必须存在。底栏图标这类 /static/*.png 写错文件名时，小程序端只会静默
// 不显示（image 组件空着），H5 也不报错 —— 只能在这里拦。真实踩过：manifest 把
// stats.png 改名 report.png 后，DangoTabBar 仍指 stats.png，报表 tab 图标消失。
const assetRefs = []
for (const file of uvues) {
  const source = fs.readFileSync(file, 'utf8')
  for (const m of source.matchAll(/['"](\/static\/[A-Za-z0-9_.\/-]+\.(?:png|jpg|jpeg|svg|gif|webp))['"]/g)) {
    assetRefs.push({ file, asset: m[1] })
  }
}
const missingAssets = assetRefs.filter((ref) => !fs.existsSync(path.join(frontend, ref.asset)))
if (missingAssets.length) {
  for (const ref of missingAssets.slice(0, 8)) {
    fail('静态资源不存在', path.relative(root, ref.file).replace(/\\/g, '/') + ' → ' + ref.asset)
  }
} else ok('静态资源引用都存在', assetRefs.length + ' 处 /static/ 引用')

// ---------- 7. 包体预算（P2-7） ----------
section('包体预算')
const distBuild = path.join(frontend, 'unpackage/dist/build')
function dirKb(target) {
  let bytes = 0
  const stack = [target]
  while (stack.length) {
    const current = stack.pop()
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name)
      if (entry.isDirectory()) stack.push(full)
      else bytes += fs.statSync(full).size
    }
  }
  return bytes / 1024
}
// 微信小程序主包 2MB 是平台硬限；H5/App 给 6MB 的宽松预算，超了说明有大资源漏进来
const budgets = [
  { target: 'mp-weixin', limit: 2048, why: '微信主包 2MB 硬限' },
  { target: 'web', limit: 6144, why: 'H5 首屏资源预算' },
  { target: 'app-android', limit: 6144, why: 'App 资源包预算' }
]
for (const item of budgets) {
  const target = path.join(distBuild, item.target)
  if (!fs.existsSync(target)) {
    ok(item.target + ' 体积', '未编译，跳过（发行后回归）')
    continue
  }
  const kb = dirKb(target)
  const shown = kb.toFixed(1) + ' KB / ' + item.limit + ' KB'
  if (kb > item.limit) fail(item.target + ' 超出预算', shown)
  else if (kb > item.limit * 0.8) warn(item.target + ' 接近预算', shown)
  else ok(item.target + ' 体积', shown)
}
// 语言包按语言统计：单语言超过 50KB 说明文案失控，需要拆分或懒加载。
// 阈值取 50KB：993 key 的中文/英文在 34KB 左右，日语与韩语因为 JSON 里全是多字节字符、
// 又没有压缩，天然要比英文大 12~14KB；52KB 以上才是真的该拆了。
const MESSAGE_BUDGET_KB = 50
const messageFiles = fs.readdirSync(path.join(frontend, 'i18n/messages')).filter((f) => f.endsWith('.json'))
let messageTotal = 0
for (const file of messageFiles) {
  const kb = fs.statSync(path.join(frontend, 'i18n/messages', file)).size / 1024
  messageTotal += kb
  if (kb > MESSAGE_BUDGET_KB) fail(file + ' 体积超标', kb.toFixed(1) + ' KB > ' + MESSAGE_BUDGET_KB + ' KB')
  else if (kb > MESSAGE_BUDGET_KB * 0.9) warn(file + ' 接近预算', kb.toFixed(1) + ' KB / ' + MESSAGE_BUDGET_KB + ' KB')
}
ok('语言包总量', messageFiles.length + ' 种语言 ' + messageTotal.toFixed(1) + ' KB（每语言 ≤ ' + MESSAGE_BUDGET_KB + ' KB）')

// ---------- 8. UTS 关键字与常见笔误 ----------
// HBuilderX 只把这些当 warning，运行到对应页面才炸；这些坑都在 P1 开发中真实踩过：
//   : bool → UTS 的布尔类型是 boolean（警告 Cannot find name 'bool'）
//   oast(...) → 少打一个 t，页面一进来就 ReferenceError
section('uts 关键字 / 笔误')
function collectSources(dir, acc = []) {
  if (!fs.existsSync(dir)) return acc
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === 'unpackage') continue
      collectSources(full, acc)
    } else if (/\.(uvue|uts|ts)$/.test(entry.name)) acc.push(full)
  }
  return acc
}
const typoRules = [
  { re: /:\s*bool\b/, why: 'UTS 布尔类型写成 bool，应为 boolean' },
  { re: /\boast\(/, why: '少打一个 t：oast(...) 应为 toast(...)' }
]
let typoCount = 0
for (const file of collectSources(frontend)) {
  const lines = fs.readFileSync(file, 'utf8').split('\n')
  lines.forEach((line, index) => {
    if (line.trim().startsWith('//')) return
    for (const rule of typoRules) {
      if (rule.re.test(line)) {
        typoCount++
        if (typoCount <= 8) {
          fail('UTS 笔误', path.relative(root, file).replace(/\\/g, '/') + ':' + (index + 1) + '  ' + rule.why)
        }
      }
    }
  })
}
if (!typoCount) ok('没有 bool / oast 之类笔误')

// ---------- 8.5 PowerShell 脚本编码（BOM） ----------
// scripts\*.ps1 由 powershell.exe（5.1）执行，按 ANSI 读文件：含中文却不带 UTF-8 BOM 会
// 变乱码并直接语法报错（Unexpected token），publish.ps1 真实踩过。
section('powershell 编码')
const psDir = path.join(root, 'scripts')
let psBad = 0
for (const name of fs.existsSync(psDir) ? fs.readdirSync(psDir) : []) {
  if (!/\.ps1$/i.test(name)) continue
  const buf = fs.readFileSync(path.join(psDir, name))
  const hasBom = buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf
  const hasNonAscii = buf.some((b) => b > 0x7f)
  if (hasNonAscii && !hasBom) {
    psBad++
    fail('PowerShell 编码', 'scripts/' + name + ' 含中文但没有 UTF-8 BOM，powershell.exe 会按 ANSI 读成乱码')
  }
}
if (!psBad) ok('含中文的 .ps1 都带 UTF-8 BOM')

// ---------- 9. 交互契约（体检结论固化，防回归） ----------
// 这些不是「代码能不能跑」的问题，而是「用起来顺不顺」的问题，运行时不报错、
// 只能靠静态检查拦住：改样式改回去、新页面忘了挂主题、空态又手写一行灰字。
section('交互契约')
const relOf = (file) => path.relative(frontend, file).split(path.sep).join('/')
const pageFiles = uvues.filter((file) => relOf(file).startsWith('pages/'))

// ① 每个页面根节点挂 themeClass：漏一页，切深色/主题色时这一页仍是旧配色
let noTheme = 0
for (const file of pageFiles) {
  if (!fs.readFileSync(file, 'utf8').includes('themeClass')) {
    noTheme++
    fail('页面缺 themeClass', relOf(file))
  }
}
if (!noTheme) ok('所有页面挂 themeClass', pageFiles.length + ' 页')

// ② 字号只允许 13 档：之前散成 23 档（18/21/23/25/27…）视觉上毫无层级
const FONT_SIZES = new Set(['20', '22', '24', '26', '28', '30', '32', '36', '40', '44', '56', '60', '76'])
let offScale = 0
for (const file of uvues) {
  const lines = fs.readFileSync(file, 'utf8').split('\n')
  lines.forEach((line, index) => {
    for (const m of line.matchAll(/font-size:\s*([\d.]+)rpx/g)) {
      if (FONT_SIZES.has(m[1])) continue
      offScale++
      if (offScale <= 8) fail('字号不在白名单', relOf(file) + ':' + (index + 1) + '  ' + m[1] + 'rpx')
    }
  })
}
if (!offScale) ok('字号只用白名单档位', FONT_SIZES.size + ' 档')

// ③ 四个 tab 页必须支持下拉刷新：列表页只能靠下拉才知道数据变了
const TAB_PAGES = ['pages/index/index', 'pages/list/list', 'pages/stats/stats', 'pages/mine/mine']
let noPull = 0
for (const tab of TAB_PAGES) {
  const entry = (pages && Array.isArray(pages.pages) ? pages.pages : []).find((p) => p.path === tab)
  if (!entry) continue
  const style = entry.style || {}
  if (style.enablePullDownRefresh !== true) {
    noPull++
    fail('tab 页缺下拉刷新', tab)
  }
}
if (!noPull) ok('tab 页都能下拉刷新', TAB_PAGES.length + ' 个')

// ④ 编辑页必须拦返回：填了一半按返回直接丢数据，是最容易被投诉的坑
const editSource = fs.existsSync(path.join(frontend, 'pages/edit/edit.uvue'))
  ? read('pages/edit/edit.uvue')
  : ''
if (!editSource) warn('编辑页不存在', '跳过返回拦截检查')
else if (!editSource.includes('onBackPress')) fail('编辑页缺返回拦截', '改了一半返回会丢数据')
else ok('编辑页拦返回', '有改动时二次确认')

// ⑤ 空态统一走 EmptyState 组件，页面里不许再手写一行灰字
let handEmpty = 0
for (const file of pageFiles) {
  if (fs.readFileSync(file, 'utf8').includes('class="empty"')) {
    handEmpty++
    fail('空态未用组件', relOf(file) + ' → 改用 <empty-state>')
  }
}
if (!handEmpty) ok('空态统一组件', 'EmptyState.uvue')
// ⑥ 页面外观统一走 useChrome：原来 20 个页面各写一遍 refreshTheme() + setNavigationBarTitle()，
// 改标题逻辑就得改 20 处；工具里不注册生命周期，避免多 onPageShow 在三端行为不一致
let bareChrome = 0
for (const file of pageFiles) {
  const source = fs.readFileSync(file, 'utf8')
  if (relOf(file).includes('/mine/')) continue // 我的页要按登录态动态标题，单独处理
  if (source.includes('uni.setNavigationBarTitle') && !source.includes('useChrome(')) {
    bareChrome++
    fail('页面未走 useChrome', relOf(file))
  }
}
if (!bareChrome) ok('页面外观走 useChrome', '主题 + 本地化标题统一入口')

// ⑦ e2e 体检脚本必须覆盖全部页面：新增页面只注册 pages.json、没加进 e2e 清单，
// 冒烟和布局体检会静默漏掉这一页，直到线上才发现它根本没渲染。
const e2eDir = path.join(root, 'tests/e2e')
function e2eNames(file, pattern) {
  const target = path.join(e2eDir, file)
  if (!fs.existsSync(target)) return null
  const source = fs.readFileSync(target, 'utf8')
  const found = new Set()
  const start = source.indexOf(pattern.open)
  if (start < 0) return found
  const slice = source.slice(start, source.indexOf(pattern.close, start))
  for (const m of slice.matchAll(pattern.name)) found.add(m[1])
  return found
}
const smokeNames = e2eNames('h5-smoke.mjs', { open: 'const SPECS = [', close: '\n]', name: /name:\s*'([^']+)'/g })
const layoutNames = e2eNames('h5-layout.mjs', { open: 'const PAGES = [', close: ']', name: /'([^']+)'/g })
let e2eGap = 0
for (const [label, names] of [['h5-smoke.mjs', smokeNames], ['h5-layout.mjs', layoutNames]]) {
  if (names === null) {
    warn('e2e 脚本缺失', label + ' 不在仓库里')
    continue
  }
  const missing = pageTuples
    .map((p) => p.split('/')[1])
    .filter((name) => name && !names.has(name))
  if (missing.length) {
    e2eGap += missing.length
    fail('e2e 未覆盖页面', label + ' 缺少 ' + missing.join(', '))
  }
}
if (!e2eGap) ok('e2e 覆盖全部页面', pageTuples.length + ' 页 × 冒烟 + 布局')

// ---------- 汇总 ----------
console.log('')
if (warnings.length) console.log('warnings: ' + warnings.length)
if (errors.length) {
  console.log('frontend checks FAILED (' + errors.length + ')')
  for (const e of errors) console.log('  - ' + e)
  process.exit(1)
}
console.log('frontend checks passed' + (warnings.length ? ' (with ' + warnings.length + ' warnings)' : ''))
