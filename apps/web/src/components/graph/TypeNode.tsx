/** 自定义图谱节点：类型色条 + 类型徽标 + 名称 + external_xid；支持高亮/淡化态。 */

import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";

import { typeColor, type TypeColor } from "./typeColors";

export interface TypeNodeData extends Record<string, unknown> {
  label: string;
  sublabel?: string;
  typeSid: string;
  typeLabel?: string;
  /** 由画布统一分配的互不重复类型色（缺省回退哈希色） */
  color?: TypeColor;
  /** 高亮模式下不在路径上的节点 */
  dimmed?: boolean;
  /** 当前点击选中的节点 */
  selected?: boolean;
}

export type TypeNodeType = Node<TypeNodeData, "typeNode">;

export function TypeNode({ data }: NodeProps<TypeNodeType>) {
  const color = data.color ?? typeColor(data.typeSid);
  const dimmed = Boolean(data.dimmed);
  const selected = Boolean(data.selected);

  return (
    <div
      className="flex w-[208px] items-stretch overflow-hidden rounded-md border bg-white shadow-sm transition-opacity"
      style={{
        height: 58,
        borderColor: selected ? color.solid : "#d1d5db",
        borderWidth: selected ? 2 : 1,
        opacity: dimmed ? 0.22 : 1,
        boxShadow: selected ? `0 0 0 3px ${color.soft}` : undefined,
      }}
      title={`${data.typeLabel ?? data.typeSid} · ${data.label}${data.sublabel ? ` (${data.sublabel})` : ""}`}
    >
      <span className="w-1.5 shrink-0" style={{ backgroundColor: color.solid }} />
      <div className="flex min-w-0 flex-1 flex-col justify-center px-2 py-1">
        <div className="flex items-center gap-1.5">
          <span
            className="max-w-[104px] shrink-0 truncate rounded px-1 text-[10px] font-semibold uppercase tracking-wide"
            style={{ backgroundColor: color.soft, color: color.solid }}
          >
            {data.typeLabel ?? data.typeSid}
          </span>
          <span className="min-w-0 truncate text-[11px] text-muted-foreground">{data.sublabel}</span>
        </div>
        <div className="mt-0.5 truncate text-xs font-medium" title={data.label}>
          {data.label || data.sublabel || "（未命名）"}
        </div>
      </div>
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-transparent" />
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-transparent" />
    </div>
  );
}

export const NODE_TYPES = { typeNode: TypeNode };
