// 把 H5 发行产物当静态站点跑起来，供 tests/e2e 的脚本巡检。
//
// 用法：
//   node scripts/serve-dist.mjs                       # 端口 4180，指向 unpackage/dist/build/web
//   node scripts/serve-dist.mjs --port 4181
//   node scripts/serve-dist.mjs --dir <产物目录>
//
// 说明：
//   - 只做静态托管 + SPA 回退（找不到的路径回 index.html），不做反代；
//   - H5 的 API_BASE 默认取 location.hostname + 8000，所以后端仍需跑在 8000；
//   - 产物里 .dango-build.json 是 patch-dist 的指纹文件，不影响托管。

import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repo = path.resolve(here, '..')

function argOf(name, fallback) {
  const i = process.argv.indexOf('--' + name)
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback
}

const root = path.resolve(argOf('dir', path.join(repo, 'dango-frontend', 'unpackage', 'dist', 'build', 'web')))
const port = Number(argOf('port', '4180'))

if (!fs.existsSync(path.join(root, 'index.html'))) {
  console.error('找不到 H5 产物：' + root)
  console.error('先在 HBuilderX 里 发行 -> 网站-PC/手机，或跑 scripts\\publish.cmd -Platforms web')
  process.exit(1)
}

const types = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
}

http
  .createServer((req, res) => {
    const raw = decodeURIComponent((req.url || '/').split('?')[0])
    let file = path.join(root, raw)
    if (!file.startsWith(root)) {
      res.writeHead(403)
      res.end('forbidden')
      return
    }
    if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(root, 'index.html')
    res.writeHead(200, {
      'Content-Type': types[path.extname(file).toLowerCase()] || 'application/octet-stream',
      'Cache-Control': 'no-store',
    })
    fs.createReadStream(file).pipe(res)
  })
  .listen(port, '127.0.0.1', () => {
    console.log('H5 产物：' + root)
    console.log('本地地址：http://127.0.0.1:' + port + '（后端需在 8000）')
  })
