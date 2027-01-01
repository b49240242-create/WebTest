/** 图谱节点类型色标：按 ItemType SID 稳定分配调色板颜色（同一工作区内保证互不重复）。 */

export interface TypeColor {
  /** 主色（节点左边条 / 徽标文字） */
  solid: string;
  /** 浅底（节点头部背景） */
  soft: string;
}

export const TYPE_PALETTE: TypeColor[] = [
  { solid: "#2563eb", soft: "#dbeafe" }, // blue
  { solid: "#d97706", soft: "#fef3c7" }, // amber
  { solid: "#059669", soft: "#d1fae5" }, // emerald
  { solid: "#7c3aed", soft: "#ede9fe" }, // violet
  { solid: "#dc2626", soft: "#fee2e2" }, // red
  { solid: "#0891b2", soft: "#cffafe" }, // cyan
  { solid: "#db2777", soft: "#fce7f3" }, // pink
  { solid: "#65a30d", soft: "#ecfccb" }, // lime
  { solid: "#4f46e5", soft: "#e0e7ff" }, // indigo
  { solid: "#ca8a04", soft: "#fef9c3" }, // yellow
  { solid: "#0d9488", soft: "#ccfbf1" }, // teal
  { solid: "#9333ea", soft: "#f3e8ff" }, // purple
  { solid: "#b45309", soft: "#ffedd5" }, // orange
  { solid: "#be123c", soft: "#ffe4e6" }, // rose
  { solid: "#1d4ed8", soft: "#dbeafe" }, // deep blue
  { solid: "#15803d", soft: "#dcfce7" }, // deep green
];

/** 稳定字符串哈希（djb2 变体），单类型场景用的兜底色。 */
function hashString(value: string): number {
  let hash = 5381;
  for (let i = 0; i < value.length; i += 1) {
    hash = ((hash << 5) + hash + value.charCodeAt(i)) >>> 0;
  }
  return hash;
}

/** 单类型兜底色（不依赖上下文时使用）。 */
export function typeColor(itemTypeSid: string): TypeColor {
  return TYPE_PALETTE[hashString(itemTypeSid) % TYPE_PALETTE.length];
}

/**
 * 为一组类型 SID 分配互不重复的颜色：按 SID 字典序排序后依次取调色板，
 * 保证同一工作区内不同 ItemType 颜色不同（超过 16 种才回绕）。
 */
export function assignTypeColors(sids: Iterable<string>): Record<string, TypeColor> {
  const unique = [...new Set(sids)].sort();
  const map: Record<string, TypeColor> = {};
  unique.forEach((sid, index) => {
    map[sid] = TYPE_PALETTE[index % TYPE_PALETTE.length];
  });
  return map;
}

/** 图例条目：从图中实际出现的类型生成（名称来自元模型字典，缺省用 SID）。 */
export interface LegendEntry {
  sid: string;
  label: string;
  color: TypeColor;
  count: number;
}

export function buildLegend(
  itemTypeSids: string[],
  typeNames: Record<string, string> = {},
  colorMap: Record<string, TypeColor> = {},
): LegendEntry[] {
  const counts = new Map<string, number>();
  for (const sid of itemTypeSids) {
    counts.set(sid, (counts.get(sid) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([sid, count]) => ({
      sid,
      label: typeNames[sid] ?? sid,
      color: colorMap[sid] ?? typeColor(sid),
      count,
    }))
    .sort((a, b) => b.count - a.count || a.sid.localeCompare(b.sid));
}
