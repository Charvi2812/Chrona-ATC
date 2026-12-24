import { NextResponse } from 'next/server';

export const maxDuration = 120;
const backendUrl = process.env.FASTAPI_URL || 'http://127.0.0.1:8000';

async function proxy(request, { params }) {
  const { path } = await params;
  if (path.some(item=>!/^[a-z0-9_-]+$/i.test(item))) return new Response(null,{status:400});
  const url = `${backendUrl}/api/${path.join('/')}${new URL(request.url).search}`;
  const headers = new Headers();
  if (path.join('/')==='email/gmail/connect') {
    // Next may normalize the loopback request URL. Keep the browser's actual
    // localhost / 127.0.0.1 origin so the callback can read that tab's session.
    const host=request.headers.get('host') || '';
    const site=/^(localhost|127\.0\.0\.1):\d+$/.test(host) ? 'http://'+host : new URL(request.url).origin;
    headers.set('x-chrona-site',site);
  }
  for (const key of ['authorization','x-chrona-device','content-type','origin']) {
    if (request.headers.has(key)) headers.set(key,request.headers.get(key));
  }
  try {
    const hasBody = !['GET', 'HEAD'].includes(request.method);
    const upstream = await fetch(url, { redirect:'manual', method: request.method, headers, signal: path.join('/') === 'assistant/presence' ? request.signal : undefined, body: hasBody ? await request.arrayBuffer() : undefined, cache: 'no-store' });
    if (path.join('/') === 'assistant/presence' && upstream.ok) {
      return new Response(upstream.body, { headers: {
        'Content-Type': 'application/x-ndjson', 'Cache-Control': 'no-store, no-transform',
        'X-Accel-Buffering': 'no', 'Content-Encoding': 'identity'
      } });
    }
    if (path.join('/')==='email/gmail/callback') {
      if (upstream.status===303) return new Response(null,{status:303,headers:{Location:upstream.headers.get('location'),'Cache-Control':'no-store'}});
      return new Response(upstream.body,{status:upstream.status,headers:{'Content-Type':'text/html','Cache-Control':'no-store'}});
    }
    const raw = await upstream.text();
    try { return NextResponse.json(JSON.parse(raw), { status: upstream.status }); }
    catch { return NextResponse.json({ error: 'Chrona backend returned an invalid response. Please try again.' }, { status: 502 }); }
  } catch {
    return NextResponse.json({ error: 'Chrona backend is offline. Please try again shortly.' }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
