/** 访问令牌本地存取（localStorage）；独立小模块，避免 api.ts 与 store 循环依赖。 */

const TOKEN_KEY = "webtest.token";

export function getAccessToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setAccessToken(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* localStorage 不可用时仅保留内存态 */
  }
}
