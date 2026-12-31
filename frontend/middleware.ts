import { NextRequest, NextResponse } from 'next/server'

// Optional shared password for a public deployment (HTTP Basic auth, any user
// name). Without it, anyone who finds the URL can spend the backend's LLM quota
// and see uploaded documents.
export function middleware(req: NextRequest) {
  const password = process.env.SITE_PASSWORD
  if (!password) return NextResponse.next()

  const [scheme, encoded] = (req.headers.get('authorization') ?? '').split(' ')
  if (scheme === 'Basic' && encoded) {
    try {
      const decoded = atob(encoded)
      if (decoded.slice(decoded.indexOf(':') + 1) === password) return NextResponse.next()
    } catch {
      // not valid base64: fall through to the challenge
    }
  }
  return new NextResponse('Authentication required', {
    status: 401,
    headers: { 'WWW-Authenticate': 'Basic realm="Document Intelligence"' },
  })
}

export const config = { matcher: ['/((?!_next/static|favicon.ico).*)'] }
