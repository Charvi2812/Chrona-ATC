import { NextResponse } from 'next/server';

const backendUrl = process.env.FASTAPI_URL || 'http://127.0.0.1:8000';

async function proxy(request, { params }) {
  const { path } = await params;
  const url = `${backendUrl}/api/${path.join('/')}${new URL(request.url).search}`;
  const headers = new Headers(request.headers);
  headers.delete('host');
  try {
    const hasBody = !['GET', 'HEAD'].includes(request.method);
    const upstream = await fetch(url, { method: request.method, headers, body: hasBody ? await request.arrayBuffer() : undefined, cache: 'no-store' });
    const raw = await upstream.text();
    try { return NextResponse.json(JSON.parse(raw), { status: upstream.status }); }
    catch { return NextResponse.json({ error: 'Chrona backend returned an invalid response. Restart the FastAPI server and try again.' }, { status: 502 }); }
  } catch {
    return NextResponse.json({ error: 'Chrona backend is offline. Start backend-python/main.py and try again.' }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
