import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

const TOKEN_KEY = "kobai.token";

/** トークンはタブごと（sessionStorage）。別タブで別アカウントにログインできる。 */
export const tokenStore = {
  get: (): string | null => {
    try {
      return sessionStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set: (t: string) => {
    try {
      sessionStorage.setItem(TOKEN_KEY, t);
    } catch {
      /* プライベートモードなど：このタブの間だけメモリで持つ */
    }
  },
  clear: () => {
    try {
      sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      /* noop */
    }
  },
};

/** API のエラー。detail は FastAPI が返す日本語のメッセージ。 */
export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

const auth: Middleware = {
  onRequest({ request }) {
    const t = tokenStore.get();
    if (t) request.headers.set("Authorization", `Bearer ${t}`);
    return request;
  },
  async onResponse({ response, request }) {
    if (response.ok) return response;
    let message = `通信に失敗しました（${response.status}）`;
    try {
      const body = await response.clone().json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      /* 本文が JSON でない */
    }
    if (response.status === 401 && !request.url.endsWith("/api/auth/login")) onUnauthorized();
    throw new ApiError(response.status, message);
  },
};

export const api = createClient<paths>({ baseUrl: "" });
api.use(auth);

/** openapi-fetch の結果から data を取り出す（エラーは middleware で例外になっている）。 */
export function unwrap<T>(r: { data?: T }): T {
  if (r.data === undefined) throw new ApiError(0, "応答が空です");
  return r.data;
}
