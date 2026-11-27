#!/usr/bin/env node
/**
 * 产物治理：官方编译产物的「补丁 + 漂移检测」。
 *
 * 背景：HBuilderX 发行（cli.exe publish）要求登录，登录失效时无法重编译，
 * 历史上因此出现过手改 unpackage/dist 里的 minified 产物——源码与产物分叉，
 * 下次官方编译会把所有手工修改静默覆盖。这个脚本把手工修改收敛成
 * 三件确定、可回放的事，其余一律只报告、不代改：
 *
 *   1) appid 还原：HBuilderX 发行会把 manifest.json 的 mp-weixin.appid 写成 null，
 *      提交前必须还原成空串。
 *   2) API_BASE 指向：小程序/App 产物里的后端地址按 --api-base 写入。
 *   3) 请求超时保险：产物 services 的 uni.request 若没有 timeout，补 timeout:15e3，
 *      避免网络不通时按钮卡在「请稍候…」。
 *
 * 漂移检测：--stamp 记录源码指纹（每个源文件的 sha256），之后任何一次运行都会
 * 比对源码指纹，列出「已改源码但仍未重编译」的文件，明确提示需要重新发行。
 *
 * 用法：
 *   node scripts/patch-dist.mjs --fix-appid        # 只还原 appid
 *   node scripts/patch-dist.mjs                    # 还原 appid + 打补丁 + 报告漂移
 *   node scripts/patch-dist.mjs --api-base http://192.168.1.107:8000
 *   node scripts/patch-dist.mjs --stamp            # 官方编译完成后记录指纹
 *   node scripts/patch-dist.mjs --check            # 只校验（不改文件），缺补丁则退出码 1
 */
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const frontend = path.join(root, 'dango-frontend')
const distRoot = path.join(frontend, 'unpackage', 'dist', 'build')
const stampFile = path.join(distRoot, '.dango-build.json')
const mpDir = path.join(distRoot, 'mp-weixin')

const argv = process.argv.slice(2)
const has = (flag) => argv.includes(flag)
const valueOf = (flag, fallback = '') => {
  const i = argv.indexOf(flag)
  return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : fallback
}
const checkOnly = has('--check')
const onlyAppid = has('--fix-appid')

const report = { changed: [], skipped: [], missing: [], drift: [] }
const log = (kind, message) => {
  if (kind === 'changed') report.changed.push(message)
  else if (kind === 'skipped') report.skipped.push(message)
  else if (kind === 'missing') report.missing.push(message)
  else if (kind === 'drift') report.drift.push(message)
  console.log('  ' + kind.padEnd(8) + message)
}

// ---------- 1. manifest.json 的 appid 还原 ----------
const manifestPath = path.join(frontend, 'manifest.json')
if (fs.existsSync(manifestPath)) {
  const text = fs.readFileSync(manifestPath, 'utf8')
  // 只在 mp-weixin 段里找 appid: null，避免误改其他平台
  const re = /("mp-weixin"\s*:\s*\{[\s\S]*?"appid"\s*:\s*)null/
  if (re.test(text)) {
    if (checkOnly) log('missing', 'manifest.mp-weixin.appid 仍是 null')
    else {
      fs.writeFileSync(manifestPath, text.replace(re, '$1""'), 'utf8')
      log('changed', 'manifest.mp-weixin.appid: null -> ""')
    }
  } else log('skipped', 'manifest.mp-weixin.appid 无需还原')
} else log('missing', 'manifest.json 不存在：' + manifestPath)

// ---------- 2. 产物补丁 ----------
const apiBase = valueOf('--api-base', '')
if (!onlyAppid && fs.existsSync(mpDir)) {
  // 2.1 API_BASE
  const configPath = path.join(mpDir, 'config.js')
  if (fs.existsSync(configPath) && apiBase) {
    const text = fs.readFileSync(configPath, 'utf8')
    const re = /exports\.API_BASE\s*=\s*"[^"]*"/
    if (re.test(text)) {
      const next = text.replace(re, 'exports.API_BASE="' + apiBase + '"')
      if (next === text) log('skipped', 'mp-weixin API_BASE 已是 ' + apiBase)
      else if (checkOnly) log('missing', 'mp-weixin API_BASE 不是 ' + apiBase)
      else {
        fs.writeFileSync(configPath, next, 'utf8')
        log('changed', 'mp-weixin API_BASE -> ' + apiBase)
      }
    } else log('missing', 'mp-weixin/config.js 里找不到 exports.API_BASE')
  } else log('skipped', 'mp-weixin API_BASE 未指定 --api-base')

  // 2.2 uni.request 超时保险
  const apiPath = path.join(mpDir, 'services', 'api.js')
  if (fs.existsSync(apiPath)) {
    const text = fs.readFileSync(apiPath, 'utf8')
    const callIndex = text.indexOf('index.request({')
    if (callIndex < 0) log('missing', 'mp-weixin/services/api.js 里找不到 index.request 调用')
    else {
      const head = text.slice(callIndex, callIndex + 400)
      if (/timeout:/.test(head)) log('skipped', 'mp-weixin 请求已带 timeout')
      else {
        const successIndex = text.indexOf('success:', callIndex)
        if (successIndex < 0 || successIndex > callIndex + 400) log('missing', '找不到可插入 timeout 的位置')
        else if (checkOnly) log('missing', 'mp-weixin 请求缺 timeout')
        else {
          const next = text.slice(0, successIndex) + 'timeout:15e3,' + text.slice(successIndex)
          fs.writeFileSync(apiPath, next, 'utf8')
          log('changed', 'mp-weixin 请求补 timeout:15e3')
        }
      }
    }
  }
} else if (!fs.existsSync(mpDir)) log('skipped', '没有 mp-weixin 产物（尚未编译）')

// ---------- 3. 源码指纹与漂移报告 ----------
const SOURCE_GLOBS = [
  'App.uvue',
  'config.uts',
  'manifest.json',
  'pages.json',
  'main.uts',
  'components',
  'pages',
  'services',
  'stores',
  'utils',
  'i18n'
]

function walk(target, acc = []) {
  const full = path.join(frontend, target)
  if (!fs.existsSync(full)) return acc
  const stat = fs.statSync(full)
  if (stat.isDirectory()) {
    for (const entry of fs.readdirSync(full, { withFileTypes: true })) {
      if (['node_modules', 'unpackage'].includes(entry.name)) continue
      walk(path.join(target, entry.name), acc)
    }
  } else {
    acc.push(target.replace(/\\/g, '/'))
  }
  return acc
}

const sources = SOURCE_GLOBS.flatMap((g) => walk(g)).sort()
const hashOf = (rel) => crypto.createHash('sha256').update(fs.readFileSync(path.join(frontend, rel)).toString('utf8')).digest('hex').slice(0, 16)
const current = {}
for (const rel of sources) current[rel] = hashOf(rel)

if (has('--stamp')) {
  if (!fs.existsSync(distRoot)) {
    console.log('  missing  ' + distRoot + ' 不存在，先编译再 stamp')
    process.exit(1)
  }
  fs.writeFileSync(
    stampFile,
    JSON.stringify({ stampedAt: new Date().toISOString(), sourceCount: sources.length, sources: current }, null, 2) + '\n',
    'utf8'
  )
  console.log('  changed  记录源码指纹 ' + sources.length + ' 个文件 -> ' + path.relative(root, stampFile))
} else if (fs.existsSync(stampFile)) {
  let stamp = null
  try {
    stamp = JSON.parse(fs.readFileSync(stampFile, 'utf8'))
  } catch (e) {
    log('drift', '指纹文件损坏：' + e.message)
  }
  if (stamp && stamp.sources) {
    const previous = stamp.sources
    const modified = sources.filter((rel) => previous[rel] && previous[rel] !== current[rel])
    const added = sources.filter((rel) => !previous[rel])
    const removed = Object.keys(previous).filter((rel) => sources.indexOf(rel) < 0)
    if (modified.length || added.length || removed.length) {
      log('drift', '源码比产物新，需要重新发行（HBuilderX 发行 web / mp-weixin / app-android）')
      if (modified.length) log('drift', '  已改：' + modified.slice(0, 8).join(', ') + (modified.length > 8 ? ' …共 ' + modified.length + ' 个' : ''))
      if (added.length) log('drift', '  新增：' + added.slice(0, 8).join(', '))
      if (removed.length) log('drift', '  删除：' + removed.slice(0, 8).join(', '))
      log('drift', '  产物指纹时间：' + stamp.stampedAt)
    } else log('skipped', '产物与源码指纹一致（' + stamp.stampedAt + '）')
  }
} else if (fs.existsSync(distRoot)) {
  log('drift', '没有指纹记录：先编译一次，再执行 --stamp 建立基线')
}

// ---------- 汇总 ----------
console.log('')
if (report.missing.length) {
  console.log('patch-dist 有 ' + report.missing.length + ' 项未完成')
  if (checkOnly) process.exit(1)
}
if (report.changed.length) console.log('已修改 ' + report.changed.length + ' 处，请确认后一起提交（产物本身在 .gitignore 里）')
if (report.drift.length) console.log('注意：' + report.drift[0])
console.log('patch-dist done')
