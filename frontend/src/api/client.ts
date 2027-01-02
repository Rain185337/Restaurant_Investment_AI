/** 类型安全 fetch 封装：统一中文错误解析、JSON 请求与 Blob 下载。 */
import type { ApiErrorPayload } from "@/types/api";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  code: string;
  status: number;
  hint?: string;
  field?: string;

  constructor(
    message: string,
    opts: { code?: string; status?: number; hint?: string; field?: string } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.code = opts.code || "INTERNAL_ERROR";
    this.status = opts.status ?? 0;
    this.hint = opts.hint;
    this.field = opts.field;
  }
}

export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  if (path.startsWith("/api/")) return path;
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE}${clean}`;
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  let payload: Partial<ApiErrorPayload> | null = null;
  let text = "";
  try {
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      payload = (await res.json()) as Partial<ApiErrorPayload>;
    } else {
      text = await res.text();
    }
  } catch {
    // ignore body parse failure
  }
  const err = payload?.error;
  if (err && typeof err.message === "string") {
    return new ApiError(err.message, {
      code: err.code,
      status: res.status,
      hint: err.hint,
      field: err.field,
    });
  }
  const fallback =
    text && text.length < 300
      ? text
      : `请求失败（HTTP ${res.status} ${res.statusText || ""}）`.trim();
  return new ApiError(fallback, {
    code: res.status === 404 ? "NOT_FOUND" : "INTERNAL_ERROR",
    status: res.status,
  });
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, signal, headers = {} } = options;
  const init: RequestInit = {
    method,
    signal,
    headers: {
      Accept: "application/json",
      ...headers,
    },
  };
  if (body !== undefined) {
    init.headers = {
      ...(init.headers as Record<string, string>),
      "Content-Type": "application/json",
    };
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(apiUrl(path), init);
  } catch (err) {
    if ((err as Error)?.name === "AbortError") throw err;
    throw new ApiError("无法连接后端服务，请确认 FastAPI 已启动（默认 http://127.0.0.1:8000）", {
      code: "NETWORK_ERROR",
    });
  }
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (res.status === 204) return undefined as T;
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

export const api = {
  get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: "GET", signal });
  },
  post<T>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: "POST", body, signal });
  },
  put<T>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: "PUT", body, signal });
  },
  del<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: "DELETE", body, signal });
  },
};

/** 解析 Content-Disposition 中的文件名（优先 RFC 5987 filename*）。 */
export function parseContentDisposition(header: string | null | undefined): string | null {
  if (!header) return null;
  const star = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i.exec(header);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      return star[1].trim();
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  if (plain?.[1]) {
    const raw = plain[1].trim();
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }
  return null;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  if (typeof document === "undefined" || typeof URL === "undefined") return;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface DownloadResult {
  filename: string;
  markdown: string;
}

/** POST 下载文本/Markdown 附件：解析中文文件名并触发浏览器下载。 */
export async function downloadPost(
  path: string,
  body: unknown,
  fallbackFilename = "download.md",
): Promise<DownloadResult> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/markdown, application/octet-stream",
      },
      body: JSON.stringify(body ?? {}),
    });
  } catch (err) {
    if ((err as Error)?.name === "AbortError") throw err;
    throw new ApiError("无法连接后端服务，请确认 FastAPI 已启动", { code: "NETWORK_ERROR" });
  }
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  const filename = parseContentDisposition(res.headers.get("content-disposition")) || fallbackFilename;
  const markdown = await res.text();
  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  triggerBlobDownload(blob, filename);
  return { filename, markdown };
}

/** 本地文本下载（用于纯前端导出）。 */
export function downloadText(filename: string, text: string, mime = "text/markdown;charset=utf-8"): void {
  triggerBlobDownload(new Blob([text], { type: mime }), filename);
}

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallthrough to legacy fallback
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}
