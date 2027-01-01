import { useMemo, useState } from "react";
import { Lock, X } from "lucide-react";

import {
  ApiResponseError,
  newItemVersion,
  patchItem,
  type ItemDetailOut,
  type ItemWriteOut,
  type NextActionDetails,
} from "@/api/api";
import { Button } from "@/components/ui/button";

interface DefinitionRow {
  attribute_type_sid: string;
  name: string;
  data_type: string;
  is_required: boolean;
  enum_values: unknown[] | null;
}

function initialValue(raw: unknown): string {
  if (raw === undefined || raw === null) return "";
  if (typeof raw === "boolean") return raw ? "true" : "false";
  return String(raw);
}

/** 属性编辑抽屉（TASK-018）：原地 PATCH；命中冻结 409 时引导创建新版本。 */
export function ItemEditDrawer({
  workspaceId,
  detail,
  onClose,
  onSaved,
  onVersionCreated,
}: {
  workspaceId: string;
  detail: ItemDetailOut;
  onClose: () => void;
  onSaved: (updated: ItemWriteOut) => void;
  onVersionCreated: (created: ItemWriteOut) => void;
}) {
  const definitions = detail.attribute_definitions as DefinitionRow[];
  const [name, setName] = useState(detail.name ?? "");
  const [values, setValues] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    const attrs = (detail.attributes ?? {}) as Record<string, unknown>;
    for (const def of definitions) init[def.attribute_type_sid] = initialValue(attrs[def.attribute_type_sid]);
    return init;
  });
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [frozen, setFrozen] = useState<{ message: string; details: NextActionDetails } | null>(null);
  const [busy, setBusy] = useState<"save" | "version" | null>(null);

  const frozenLocked = useMemo(
    () => Boolean(detail.is_frozen) || detail.status === "Released",
    [detail.is_frozen, detail.status],
  );

  const buildAttributesPatch = (): Record<string, unknown> => {
    const attributes: Record<string, unknown> = {};
    const original = (detail.attributes ?? {}) as Record<string, unknown>;
    for (const def of definitions) {
      const raw = (values[def.attribute_type_sid] ?? "").trim();
      const sid = def.attribute_type_sid;
      if (raw === "") {
        if (original[sid] !== undefined && original[sid] !== null) attributes[sid] = null;
        continue;
      }
      if (def.data_type === "int") {
        const parsed = Number(raw);
        if (!Number.isInteger(parsed)) throw new Error(`属性 ${def.name} 需要整数，当前值：${raw}`);
        attributes[sid] = parsed;
      } else if (def.data_type === "float") {
        const parsed = Number(raw);
        if (Number.isNaN(parsed)) throw new Error(`属性 ${def.name} 需要数字，当前值：${raw}`);
        attributes[sid] = parsed;
      } else if (def.data_type === "bool") {
        attributes[sid] = raw === "true";
      } else {
        attributes[sid] = raw;
      }
    }
    return attributes;
  };

  const handleSave = async () => {
    setError(null);
    setFrozen(null);
    let attributes: Record<string, unknown>;
    try {
      attributes = buildAttributesPatch();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return;
    }
    setBusy("save");
    try {
      const updated = await patchItem(workspaceId, detail.id, {
        name,
        attributes,
        reason: reason.trim() || null,
      });
      onSaved(updated);
    } catch (err) {
      if (err instanceof ApiResponseError && err.status === 409 && err.code === "item_frozen") {
        setFrozen({
          message: err.message,
          details: (err.details ?? {}) as NextActionDetails,
        });
      } else if (err instanceof ApiResponseError && err.status === 403) {
        setError(`无写入权限：${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setBusy(null);
    }
  };

  const handleCreateNewVersion = async () => {
    setBusy("version");
    setError(null);
    try {
      const created = await newItemVersion(workspaceId, detail.id, reason.trim() || "基于已发布版本创建新草稿");
      onVersionCreated(created);
    } catch (err) {
      if (err instanceof ApiResponseError && err.status === 403) {
        setError(`无写入权限：${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div className="absolute inset-0 bg-black/20" onClick={onClose} />
      <aside className="relative flex h-full w-[440px] max-w-full flex-col border-l bg-background shadow-2xl">
        <header className="flex h-11 shrink-0 items-center justify-between border-b px-4">
          <div className="min-w-0">
            <div className="truncate text-sm font-medium">编辑对象</div>
            <div className="truncate font-mono text-[10px] text-muted-foreground">
              {detail.external_xid} · v{detail.version_label} · {detail.status}
              {detail.is_frozen ? "（已冻结）" : ""}
            </div>
          </div>
          <button type="button" onClick={onClose} className="rounded p-1 hover:bg-muted" title="关闭">
            <X className="size-4" />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-auto p-4">
          {frozenLocked && !frozen && !error && (
            <div className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <Lock className="mt-0.5 size-3.5 shrink-0" />
              <span>
                该对象已发布冻结（is_frozen），原地保存将被后端拒绝（409）。如需修改请先「创建新版本」。
              </span>
            </div>
          )}

          {frozen && (
            <div className="rounded-md border border-amber-400 bg-amber-50 p-3 text-xs text-amber-950">
              <div className="font-medium">无法原地修改（409 Conflict）</div>
              <p className="mt-1 leading-relaxed">{frozen.message}</p>
              <div className="mt-2 flex items-center gap-2">
                <Button
                  size="sm"
                  className="h-7 text-xs"
                  onClick={handleCreateNewVersion}
                  disabled={busy !== null}
                >
                  {busy === "version" ? "创建中…" : "创建新版本（Create New Version）"}
                </Button>
                <span className="font-mono text-[10px] text-amber-800">
                  next_action: {frozen.details.next_action ?? "create_new_version"}
                </span>
              </div>
            </div>
          )}

          {error && (
            <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {error}
            </div>
          )}

          <label className="block text-xs text-muted-foreground">
            名称（name）
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
            />
          </label>

          <div>
            <div className="text-xs font-medium text-muted-foreground">
              属性（按 {detail.item_type_sid} 类型绑定定义）
            </div>
            {definitions.length === 0 && (
              <p className="mt-1 text-xs text-muted-foreground/70">该类型未绑定属性定义。</p>
            )}
            <div className="mt-2 space-y-2.5">
              {definitions.map((def) => {
                const value = values[def.attribute_type_sid] ?? "";
                const setValue = (next: string) =>
                  setValues((prev) => ({ ...prev, [def.attribute_type_sid]: next }));
                return (
                  <label key={def.attribute_type_sid} className="block text-xs text-muted-foreground">
                    <span className="font-mono">
                      {def.name}
                      {def.is_required && <span className="ml-1 text-destructive">*</span>}
                      <span className="ml-1 text-[10px] text-muted-foreground/60">{def.data_type}</span>
                    </span>
                    {def.data_type === "enum" && def.enum_values ? (
                      <select
                        value={value}
                        onChange={(event) => setValue(event.target.value)}
                        className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
                      >
                        <option value="">（未设置）</option>
                        {def.enum_values.map((option) => (
                          <option key={String(option)} value={String(option)}>
                            {String(option)}
                          </option>
                        ))}
                      </select>
                    ) : def.data_type === "bool" ? (
                      <select
                        value={value}
                        onChange={(event) => setValue(event.target.value)}
                        className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
                      >
                        <option value="">（未设置）</option>
                        <option value="true">true</option>
                        <option value="false">false</option>
                      </select>
                    ) : (
                      <input
                        value={value}
                        onChange={(event) => setValue(event.target.value)}
                        inputMode={def.data_type === "int" || def.data_type === "float" ? "decimal" : undefined}
                        className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
                      />
                    )}
                  </label>
                );
              })}
            </div>
          </div>

          <label className="block text-xs text-muted-foreground">
            变更原因（写入审计日志 reason，可选）
            <input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="例如：评审意见修订"
              className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
            />
          </label>
        </div>

        <footer className="flex shrink-0 items-center justify-end gap-2 border-t px-4 py-2.5">
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy !== null}>
            取消
          </Button>
          <Button size="sm" onClick={handleSave} disabled={busy !== null}>
            {busy === "save" ? "保存中…" : "保存修改"}
          </Button>
        </footer>
      </aside>
    </div>
  );
}
