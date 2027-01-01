import type { components } from "@/api/schema";

export type Schemas = components["schemas"];

export type WorkspaceSummary = Schemas["WorkspaceSummary"];
export type WorkspaceDetail = Schemas["WorkspaceDetail"];
export type WorkspaceListResponse = Schemas["WorkspaceListResponse"];
export type MetaSummaryOut = Schemas["MetaSummaryOut"];
export type MetaDictionaryOut = Schemas["MetaDictionaryOut"];
export type ItemSummary = Schemas["ItemSummary"];
export type ItemSearchOut = Schemas["ItemSearchOut"];
export type ItemDetailOut = Schemas["ItemDetailOut"];
export type ChildrenOut = Schemas["ChildrenOut"];
export type ChildGroup = Schemas["ChildGroup"];
export type EdgeChildPair = Schemas["EdgeChildPair"];
export type EdgeOwnerPair = Schemas["EdgeOwnerPair"];
export type ReferencesOut = Schemas["ReferencesOut"];
export type TraceResponse = Schemas["TraceResponse"];
export type TraceNode = Schemas["TraceNode"];
export type TraceEdge = Schemas["TraceEdge"];
export type PathResponse = Schemas["PathResponse"];
export type CheckRunsOut = Schemas["CheckRunsOut"];
export type CheckRunDetailOut = Schemas["CheckRunDetailOut"];
export type RulePackOut = Schemas["RulePackOut"];
export type ImportSummary = Schemas["ImportSummary"];
export type XmlImportSummary = Schemas["XmlImportSummary"];
export type RoleMappingProfileOut = Schemas["RoleMappingProfileOut"];
export type AuthUser = {
  id: string;
  username: string;
  display_name?: string | null;
  email?: string | null;
  is_admin: boolean;
  is_active: boolean;
};
export type TokenResponse = Schemas["TokenResponse"];
export type ItemWriteOut = Schemas["ItemWriteOut"];
export type ItemHistoryOut = Schemas["ItemHistoryOut"];
export type AuditLogOut = Schemas["AuditLogOut"];
export type PartWriteOut = Schemas["PartWriteOut"];
export type ViewConfigOut = Schemas["ViewConfigOut"];
export type ViewConfigListResponse = Schemas["ViewConfigListResponse"];
export type ExportColumnSpec = Schemas["ExportColumnSpec"];

import { API_BASE_URL, ApiError } from "@/api/client";
import { getAccessToken, setAccessToken } from "@/api/authToken";
import { useAuthStore } from "@/stores/authStore";

export class ApiResponseError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details?: unknown,
  ) {
    super(message);
    this.name = "ApiResponseError";
  }
}

function redirectToLogin(): void {
  setAccessToken(null);
  useAuthStore.getState().logout();
  if (!window.location.hash.startsWith("#/login")) {
    window.location.hash = "#/login";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getAccessToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "无法连接后端服务，请确认 API 已启动（默认 http://localhost:8000）。");
  }
  if (response.status === 401 && !path.startsWith("/api/v1/auth/login")) {
    redirectToLogin();
  }
  if (!response.ok) {
    let code = "http_error";
    let message = `请求失败：HTTP ${response.status}`;
    let details: unknown;
    try {
      const body = (await response.json()) as { error?: { code: string; message: string; details?: unknown } };
      if (body?.error) {
        code = body.error.code;
        message = body.error.message;
        details = body.error.details;
      }
    } catch {
      /* 非 JSON 错误体，保留默认消息 */
    }
    throw new ApiResponseError(response.status, code, message, details);
  }
  return (await response.json()) as T;
}

function qs(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// ---------------------------------------------------------------------------
// Workspaces
// ---------------------------------------------------------------------------

export function fetchWorkspaces(params: { limit?: number; offset?: number } = {}, signal?: AbortSignal) {
  return request<WorkspaceListResponse>(`/api/v1/workspaces${qs(params)}`, { signal });
}

export function fetchWorkspace(id: string, signal?: AbortSignal) {
  return request<WorkspaceDetail>(`/api/v1/workspaces/${id}`, { signal });
}

// ---------------------------------------------------------------------------
// Meta model
// ---------------------------------------------------------------------------

export function fetchMetaSummary(wid: string, signal?: AbortSignal) {
  return request<MetaSummaryOut>(`/api/v1/workspaces/${wid}/meta/summary`, { signal });
}

export function fetchMetaDictionary(wid: string, signal?: AbortSignal) {
  return request<MetaDictionaryOut>(`/api/v1/workspaces/${wid}/meta/dictionary`, { signal });
}

// ---------------------------------------------------------------------------
// Items：搜索 / 详情 / 子节点 / 反向引用
// ---------------------------------------------------------------------------

export function searchItems(
  wid: string,
  params: {
    q?: string;
    item_type_sid?: string;
    status?: string;
    limit?: number;
    offset?: number;
    include_counts?: boolean;
  },
  signal?: AbortSignal,
) {
  return request<ItemSearchOut>(`/api/v1/workspaces/${wid}/items${qs(params as Record<string, string | number | undefined>)}`, { signal });
}

export function fetchItemDetail(wid: string, itemId: string, signal?: AbortSignal) {
  return request<ItemDetailOut>(`/api/v1/workspaces/${wid}/items/${itemId}`, { signal });
}

export function fetchItemChildren(
  wid: string,
  itemId: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) {
  return request<ChildrenOut>(`/api/v1/workspaces/${wid}/items/${itemId}/children${qs(params)}`, { signal });
}

export function fetchItemReferences(
  wid: string,
  itemId: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) {
  return request<ReferencesOut>(`/api/v1/workspaces/${wid}/items/${itemId}/references${qs(params)}`, { signal });
}

// ---------------------------------------------------------------------------
// Trace / Path / Checks
// ---------------------------------------------------------------------------

export function runTrace(body: Record<string, unknown>, signal?: AbortSignal) {
  return request<TraceResponse>("/api/v1/query/trace", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

export function fetchCheckRuns(wid: string, signal?: AbortSignal) {
  return request<CheckRunsOut>(`/api/v1/workspaces/${wid}/checks/runs`, { signal });
}

export function fetchCheckRules(wid: string, signal?: AbortSignal) {
  return request<RulePackOut>(`/api/v1/workspaces/${wid}/checks/rules`, { signal });
}

export function runChecks(
  wid: string,
  body: { rule_ids?: string[]; rule_config?: Record<string, Record<string, unknown>> } = {},
  signal?: AbortSignal,
) {
  return request<Schemas["CheckRunOut"]>(`/api/v1/workspaces/${wid}/checks/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

export function fetchCheckRun(wid: string, runId: string, signal?: AbortSignal) {
  return request<CheckRunDetailOut>(`/api/v1/workspaces/${wid}/checks/runs/${runId}`, { signal });
}

// ---------------------------------------------------------------------------
// 导入：multipart 上传（mode=async → 202 {job_id}）+ SSE 订阅
// ---------------------------------------------------------------------------

export type ImportAsyncResult = {
  job_id: string;
  status: string;
  mode: string;
  filename: string;
  events_url: string;
};

export type ImportJobStatus = {
  job_id: string;
  workspace_id: string | null;
  source_type: string;
  filename: string | null;
  status: "pending" | "running" | "succeeded" | "failed";
  progress: number;
  stats_json: Record<string, unknown> | null;
  warnings_json: string[] | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export async function uploadImport(
  kind: "sqlite" | "xml",
  file: File,
  options: { workspaceName?: string; mode?: "sync" | "async" } = {},
  signal?: AbortSignal,
): Promise<ImportSummary | XmlImportSummary | ImportAsyncResult> {
  const form = new FormData();
  form.append("file", file);
  if (options.workspaceName) form.append("workspace_name", options.workspaceName);
  form.append("mode", options.mode ?? "sync");
  let response: Response;
  try {
    const token = getAccessToken();
    response = await fetch(`${API_BASE_URL}/api/v1/workspaces/import/${kind}`, {
      method: "POST",
      body: form,
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "上传失败：无法连接后端服务。");
  }
  if (!response.ok) {
    let message = `导入失败：HTTP ${response.status}`;
    let code = "http_error";
    try {
      const body = (await response.json()) as { error?: { code: string; message: string } };
      if (body?.error) {
        code = body.error.code;
        message = body.error.message;
      }
    } catch {
      /* ignore */
    }
    throw new ApiResponseError(response.status, code, message);
  }
  return (await response.json()) as ImportSummary | XmlImportSummary | ImportAsyncResult;
}

export function fetchImportJob(jobId: string, signal?: AbortSignal) {
  return request<ImportJobStatus>(`/api/v1/import-jobs/${jobId}`, { signal });
}

/** SSE 订阅导入作业进度；返回取消函数。 */
export function subscribeImportEvents(
  jobId: string,
  handlers: {
    onProgress?: (status: ImportJobStatus) => void;
    onDone?: (status: ImportJobStatus) => void;
    onFailed?: (status: ImportJobStatus) => void;
  },
): () => void {
  const token = getAccessToken();
  const tokenQuery = token ? `?access_token=${encodeURIComponent(token)}` : "";
  const source = new EventSource(`${API_BASE_URL}/api/v1/import-jobs/${jobId}/events${tokenQuery}`);
  const parse = (event: MessageEvent): ImportJobStatus | null => {
    try {
      return JSON.parse(event.data as string) as ImportJobStatus;
    } catch {
      return null;
    }
  };
  source.addEventListener("progress", (event) => {
    const parsed = parse(event as MessageEvent);
    if (parsed) handlers.onProgress?.(parsed);
  });
  source.addEventListener("done", (event) => {
    const parsed = parse(event as MessageEvent);
    if (parsed) handlers.onDone?.(parsed);
    source.close();
  });
  source.addEventListener("failed", (event) => {
    const parsed = parse(event as MessageEvent);
    if (parsed) handlers.onFailed?.(parsed);
    else handlers.onFailed?.({ ...EMPTY_FAILED, job_id: jobId });
    source.close();
  });
  source.onerror = () => {
    // 连接异常时保留给轮询兜底；此处仅关闭
    source.close();
  };
  return () => source.close();
}

const EMPTY_FAILED: ImportJobStatus = {
  job_id: "",
  workspace_id: null,
  source_type: "",
  filename: null,
  status: "failed",
  progress: 0,
  stats_json: null,
  warnings_json: null,
  error_message: "SSE 连接中断",
  started_at: null,
  finished_at: null,
};

// ---------------------------------------------------------------------------
// 认证（TASK-018）
// ---------------------------------------------------------------------------

export function loginApi(username: string, password: string) {
  return request<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export function fetchMe(signal?: AbortSignal) {
  return request<AuthUser>("/api/v1/auth/me", { signal });
}

// ---------------------------------------------------------------------------
// 版本化编辑 / 发布 / 版本历史与审计（TASK-018）
// ---------------------------------------------------------------------------

export type NextActionDetails = {
  next_action?: string;
  item_id?: string;
  external_xid?: string;
  version_label?: string;
  version_num?: number;
  status?: string;
  required?: string;
  granted?: string | null;
};

export function patchItem(
  wid: string,
  itemId: string,
  body: { name?: string | null; attributes?: Record<string, unknown> | null; reason?: string | null },
) {
  return request<ItemWriteOut>(`/api/v1/workspaces/${wid}/items/${itemId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function releaseItem(wid: string, itemId: string, reason?: string) {
  return request<ItemWriteOut>(`/api/v1/workspaces/${wid}/items/${itemId}/release`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason: reason ?? null }),
  });
}

export function newItemVersion(wid: string, itemId: string, reason?: string) {
  return request<ItemWriteOut>(`/api/v1/workspaces/${wid}/items/${itemId}/new-version`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason: reason ?? null }),
  });
}

export function fetchItemHistory(wid: string, itemId: string, signal?: AbortSignal) {
  return request<ItemHistoryOut>(`/api/v1/workspaces/${wid}/items/${itemId}/history`, { signal });
}

// ---------------------------------------------------------------------------
// Grid：视图配置 + Excel 导出（TASK-015）
// ---------------------------------------------------------------------------

export function fetchViewConfigs(
  wid: string,
  params: { view_type?: string } = {},
  signal?: AbortSignal,
) {
  return request<ViewConfigListResponse>(`/api/v1/workspaces/${wid}/views${qs(params)}`, { signal });
}

export function createViewConfig(
  wid: string,
  body: { name: string; view_type: string; config: Record<string, unknown>; is_shared?: boolean },
  signal?: AbortSignal,
) {
  return request<ViewConfigOut>(`/api/v1/workspaces/${wid}/views`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

export function deleteViewConfig(wid: string, viewId: string, signal?: AbortSignal) {
  return request<void>(`/api/v1/workspaces/${wid}/views/${viewId}`, { method: "DELETE", signal });
}

/** POST 导出请求 → 下载 .xlsx（blob，非 JSON）。 */
export async function exportGridExcel(
  wid: string,
  body: {
    q?: string | null;
    item_type_sid?: string | null;
    status?: string | null;
    title?: string;
    columns: ExportColumnSpec[];
  },
): Promise<{ filename: string; blob: Blob }> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1/workspaces/${wid}/export/excel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "导出失败：无法连接后端服务。");
  }
  if (!response.ok) {
    let code = "http_error";
    let message = `导出失败：HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { error?: { code: string; message: string } };
      if (payload?.error) {
        code = payload.error.code;
        message = payload.error.message;
      }
    } catch {
      /* ignore */
    }
    throw new ApiResponseError(response.status, code, message);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const star = /filename\*=UTF-8''([^;]+)/.exec(disposition);
  const plain = /filename="?([^";]+)"?/.exec(disposition);
  let filename = "webtest-export.xlsx";
  if (star) filename = decodeURIComponent(star[1]);
  else if (plain) filename = plain[1];
  return { filename, blob };
}
