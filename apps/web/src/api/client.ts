import type { paths } from "@/api/schema";

/** 与后端 /api/v1/health 的 200 响应类型保持一致（由 OpenAPI 类型生成文件推导）。 */
export type HealthResponse = paths["/api/v1/health"]["get"]["responses"]["200"]["content"]["application/json"];

/** 默认走同源相对路径：开发态由 Vite 代理 /api → 127.0.0.1:8000，生产态由 Nginx 反代到 api:8000。 */
export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? "";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1/health`, {
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "无法连接后端服务，请确认 API 已启动（默认 http://localhost:8000）。");
  }

  if (!response.ok) {
    throw new ApiError(response.status, `健康检查请求失败：HTTP ${response.status}`);
  }
  return (await response.json()) as HealthResponse;
}
