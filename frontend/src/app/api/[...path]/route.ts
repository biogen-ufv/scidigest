import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8531";
const SAFE_SEGMENT = /^[A-Za-z0-9_.~-]+$/;
const MAX_BODY_BYTES = 64 * 1024;

async function proxyRequest(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await context.params;
  // Only forward plain path segments: blocks "..", encoded slashes, etc. from reaching
  // backend routes outside /api (e.g. /docs) via URL normalization.
  if (!path.length || path.some((seg) => !SAFE_SEGMENT.test(seg) || seg === "." || seg === "..")) {
    return NextResponse.json({ detail: "Caminho inválido." }, { status: 400 });
  }
  const targetUrl = new URL(`/api/${path.map(encodeURIComponent).join("/")}`, BACKEND_URL);
  targetUrl.search = request.nextUrl.search;

  const headers = new Headers();
  // Preserve the client IP for backend rate limiting.
  const forwardedFor = request.headers.get("x-forwarded-for");
  const realIp = request.headers.get("x-real-ip");
  const clientIp = forwardedFor?.split(",").pop()?.trim() || realIp || "";
  if (clientIp) {
    headers.set("x-forwarded-for", clientIp);
  }
  const contentType = request.headers.get("content-type");
  if (contentType) {
    headers.set("content-type", contentType);
  }
  headers.set("accept", request.headers.get("accept") || "application/json");

  const init: RequestInit = {
    method: request.method,
    headers,
    cache: "no-store",
  };

  if (request.method !== "GET" && request.method !== "HEAD") {
    const body = await request.text();
    if (body.length > MAX_BODY_BYTES) {
      return NextResponse.json({ detail: "Corpo da requisição muito grande." }, { status: 413 });
    }
    if (body) {
      init.body = body;
    }
  }

  try {
    const upstream = await fetch(targetUrl.toString(), init);
    if (upstream.status === 204) {
      return new NextResponse(null, { status: 204 });
    }
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: {
        "content-type": upstream.headers.get("content-type") || "application/json",
      },
    });
  } catch (error) {
    console.error("Backend proxy error:", error);
    return NextResponse.json({ detail: "Erro ao conectar com o backend." }, { status: 502 });
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const PUT = proxyRequest;
export const DELETE = proxyRequest;
