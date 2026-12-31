// @vitest-environment node
import { NextRequest } from 'next/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { GET, POST } from '@/app/api/backend/[...path]/route'
import { middleware } from '@/middleware'

const call = (handler: typeof GET, path: string, init?: ConstructorParameters<typeof NextRequest>[1]) =>
  handler(new NextRequest(`http://site.test/api/backend/${path}`, init), {
    params: { path: path.split('/') },
  })

describe('backend proxy', () => {
  const upstream = vi.fn()

  beforeEach(() => {
    vi.stubEnv('BACKEND_URL', 'https://backend.test/')
    vi.stubEnv('BACKEND_API_KEY', 'server-secret')
    vi.stubGlobal('fetch', upstream)
    upstream.mockResolvedValue(
      new Response('data: hi\n\n', { headers: { 'content-type': 'text/event-stream' } })
    )
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    upstream.mockReset()
  })

  it('forwards to /v1 with the server-side key and streams the reply', async () => {
    const res = await call(POST, 'ask/stream', {
      method: 'POST',
      body: '{}',
      headers: { 'content-type': 'application/json', 'x-api-key': 'from-browser' },
    })
    const [url, init] = upstream.mock.calls[0]
    expect(url).toBe('https://backend.test/v1/ask/stream')
    expect(init.headers.get('x-api-key')).toBe('server-secret')
    expect(res.headers.get('content-type')).toBe('text/event-stream')
    expect(await res.text()).toBe('data: hi\n\n')
  })

  it.each(['metrics', 'evaluate', 'documents/../metrics', 'readyz'])('rejects %s', async (path) => {
    expect((await call(GET, path)).status).toBe(404)
    expect(upstream).not.toHaveBeenCalled()
  })

  it('answers 502 when the backend is unreachable', async () => {
    upstream.mockRejectedValue(new Error('ECONNREFUSED'))
    expect((await call(GET, 'documents')).status).toBe(502)
  })

  it('answers 503 when not configured', async () => {
    vi.stubEnv('BACKEND_URL', '')
    expect((await call(GET, 'documents')).status).toBe(503)
  })
})

describe('site password', () => {
  afterEach(() => vi.unstubAllEnvs())

  const visit = (authorization?: string) =>
    middleware(new NextRequest('http://site.test/', { headers: authorization ? { authorization } : {} }))

  it('is off unless SITE_PASSWORD is set', () => {
    expect(visit().status).toBe(200)
  })

  it('requires the password when set', () => {
    vi.stubEnv('SITE_PASSWORD', 'open-sesame')
    expect(visit().status).toBe(401)
    expect(visit(`Basic ${btoa('me:wrong')}`).status).toBe(401)
    expect(visit(`Basic ${btoa('me:open-sesame')}`).status).toBe(200)
  })
})
