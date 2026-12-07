import { createServer } from 'node:http'
import { createReadStream, existsSync, statSync } from 'node:fs'
import { extname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(fileURLToPath(new URL('./dist/', import.meta.url)))
const backend = process.env.VOYAGEMIND_BACKEND_URL ?? 'http://127.0.0.1:8000'
const contentTypes = new Map([
  ['.css', 'text/css; charset=utf-8'],
  ['.html', 'text/html; charset=utf-8'],
  ['.ico', 'image/x-icon'],
  ['.jpeg', 'image/jpeg'],
  ['.jpg', 'image/jpeg'],
  ['.js', 'text/javascript; charset=utf-8'],
  ['.json', 'application/json; charset=utf-8'],
  ['.png', 'image/png'],
  ['.svg', 'image/svg+xml'],
  ['.webp', 'image/webp'],
  ['.woff2', 'font/woff2'],
])

const server = createServer(async (request, response) => {
  const url = new URL(request.url ?? '/', 'http://localhost')
  if (url.pathname.startsWith('/api/')) {
    try {
      const headers = new Headers(request.headers)
      headers.delete('host')
      headers.delete('connection')
      const upstream = await fetch(new URL(`${url.pathname}${url.search}`, backend), {
        method: request.method,
        headers,
        body: ['GET', 'HEAD'].includes(request.method ?? 'GET') ? undefined : request,
        duplex: 'half',
      })
      response.writeHead(upstream.status, {
        'cache-control': upstream.headers.get('cache-control') ?? 'no-store',
        'content-type': upstream.headers.get('content-type') ?? 'application/json',
        ...(upstream.headers.get('x-request-id') ? { 'x-request-id': upstream.headers.get('x-request-id') } : {}),
      })
      if (upstream.body) {
        for await (const chunk of upstream.body) response.write(chunk)
      }
      response.end()
    } catch {
      response.writeHead(502, { 'content-type': 'application/json; charset=utf-8' })
      response.end(JSON.stringify({ detail: 'VoyageMind backend is unavailable.' }))
    }
    return
  }

  let decodedPath
  try {
    decodedPath = decodeURIComponent(url.pathname)
  } catch {
    response.writeHead(400).end()
    return
  }
  const candidate = resolve(root, `.${decodedPath}`)
  if (candidate !== root && !candidate.startsWith(`${root}${sep}`)) {
    response.writeHead(403).end()
    return
  }
  const file = existsSync(candidate) && statSync(candidate).isFile() ? candidate : resolve(root, 'index.html')
  if (!existsSync(file)) {
    response.writeHead(404).end()
    return
  }
  response.writeHead(200, {
    'content-type': contentTypes.get(extname(file)) ?? 'application/octet-stream',
    'x-content-type-options': 'nosniff',
    'referrer-policy': 'strict-origin-when-cross-origin',
    'cache-control': file.endsWith('index.html') ? 'no-cache' : 'public, max-age=31536000, immutable',
  })
  createReadStream(file).pipe(response)
})

const port = Number(process.env.VOYAGEMIND_FRONTEND_PORT ?? 4173)
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error('VOYAGEMIND_FRONTEND_PORT must be an integer between 1 and 65535.')
}
server.listen(port, '0.0.0.0')
