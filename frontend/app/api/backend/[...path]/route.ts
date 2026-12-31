import { NextRequest } from 'next/server'

// Server-side proxy to the FastAPI backend, for hosts such as Vercel where the
// API runs elsewhere. It adds the API key on the server, so the key never reaches
// the browser. Enable it with NEXT_PUBLIC_API_URL=/api/backend plus the
// server-only BACKEND_URL and BACKEND_API_KEY.
export const dynamic = 'force-dynamic'
export const maxDuration = 300 // long enough for a streamed answer

// Only what the UI calls; /metrics, probes and /evaluate stay unreachable.
const ALLOWED = /^(upload|ask|ask\/stream|documents|documents\/[0-9a-f-]{36})$/i

async function proxy(req: NextRequest, { params }: { params: { path: string[] } }) {
  const base = process.env.BACKEND_URL?.replace(/\/+$/, '')
  if (!base) return Response.json({ detail: 'BACKEND_URL is not set.' }, { status: 503 })

  const path = params.path.join('/')
  if (!ALLOWED.test(path)) return Response.json({ detail: 'Not found.' }, { status: 404 })

  const headers = new Headers()
  const contentType = req.headers.get('content-type')
  if (contentType) headers.set('content-type', contentType)
  if (process.env.BACKEND_API_KEY) headers.set('x-api-key', process.env.BACKEND_API_KEY)

  const hasBody = req.method === 'POST'
  let upstream: Response
  try {
    upstream = await fetch(`${base}/v1/${path}`, {
      method: req.method,
      headers,
      body: hasBody ? req.body : undefined,
      cache: 'no-store',
      // Required by Node's fetch when the body is a stream.
      ...(hasBody ? { duplex: 'half' } : {}),
    } as RequestInit)
  } catch {
    return Response.json({ detail: 'Backend unreachable.' }, { status: 502 })
  }

  const out = new Headers({ 'cache-control': 'no-store' })
  for (const name of ['content-type', 'retry-after']) {
    const value = upstream.headers.get(name)
    if (value) out.set(name, value)
  }
  return new Response(upstream.body, { status: upstream.status, headers: out })
}

export { proxy as GET, proxy as POST, proxy as DELETE }
