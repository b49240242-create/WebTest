import { create } from "zustand";

function readStoredWorkspace(): string | null {
  try {
    return window.localStorage.getItem("webtest.workspaceId");
  } catch {
    return null;
  }
}

interface WorkspaceState {
  currentWorkspaceId: string | null;
  setCurrentWorkspace: (id: string | null) => void;
}

/** 当前选中的 workspace（持久化到 localStorage，切换页面保留）。 */
export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  currentWorkspaceId: readStoredWorkspace(),
  setCurrentWorkspace: (id) => {
    try {
      if (id) window.localStorage.setItem("webtest.workspaceId", id);
      else window.localStorage.removeItem("webtest.workspaceId");
    } catch {
      /* localStorage 不可用时仅保存在内存 */
    }
    set({ currentWorkspaceId: id });
  },
}));

interface LayoutState {
  /** 三栏布局：左栏（结构树）宽度百分比 */
  treeWidth: number;
  /** 中间详情占比（自动 = 剩余空间 - inspector 宽度） */
  inspectorWidth: number;
  setTreeWidth: (value: number) => void;
  setInspectorWidth: (value: number) => void;
}

/** 可拖拽三栏布局的栏宽状态。 */
export const useLayoutStore = create<LayoutState>((set) => ({
  treeWidth: 26,
  inspectorWidth: 30,
  setTreeWidth: (value) => set({ treeWidth: Math.min(45, Math.max(12, value)) }),
  setInspectorWidth: (value) => set({ inspectorWidth: Math.min(55, Math.max(15, value)) }),
}));
