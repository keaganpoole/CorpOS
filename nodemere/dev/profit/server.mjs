import { readFile } from 'node:fs/promises'
import path from 'node:path'

// Keep financial observations out of the site, Vite's module graph and its HTML cache.
export default function profitPreview() {
  return {
    name: 'local-profit-preview',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        if (!/^\/profit-and-loss\/?(?:\?|$)/.test(req.url)) return next()
        const local = ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress)
        const host = /^(localhost|127\.0\.0\.1|\[::1\]):5173$/.test(req.headers.host || '')
        res.setHeader('Cache-Control', 'private, no-store')
        res.setHeader('X-Frame-Options', 'DENY')
        res.setHeader('Referrer-Policy', 'no-referrer')
        res.setHeader('Cross-Origin-Resource-Policy', 'same-origin')
        if (
          !local ||
          !host ||
          req.method !== 'GET' ||
          req.headers.forwarded ||
          Object.keys(req.headers).some((k) => k.startsWith('x-forwarded-')) ||
          (req.headers.origin && req.headers.origin !== 'http://' + req.headers.host)
        ) {
          res.writeHead(404).end()
          return
        }
        let snapshot = null
        try {
          const dir = process.env.LOCALAPPDATA
          if (dir)
            snapshot = JSON.parse(
              await readFile(path.join(dir, 'Nodemere', 'profit-and-loss.json'), 'utf8'),
            )
        } catch {
          /* Public rate model still works without a private snapshot. */
        }
        try {
          const html = await server.transformIndexHtml(
            '/profit-and-loss',
            `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><link rel="icon" href="data:,"><title>Profit &amp; loss · Nodemere</title></head>
<body style="margin:0;background:#0b0b0b"><div id="ledger"></div>
<script type="application/json" id="snapshot">SNAPSHOT_DATA</script>
<script type="module" src="/dev/profit/Page.jsx"></script></body></html>`,
          )
          res.setHeader('Content-Type', 'text/html; charset=utf-8')
          res.end(html.replace('SNAPSHOT_DATA', () => JSON.stringify(snapshot).replaceAll('<', '\\u003c')))
        } catch (err) {
          next(err)
        }
      })
    },
  }
}
