import { create } from "zustand";

interface UiState {
  /** 是否展示健康检查的原始 JSON 响应 */
  showRawJson: boolean;
  toggleShowRawJson: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  showRawJson: false,
  toggleShowRawJson: () => set((state) => ({ showRawJson: !state.showRawJson })),
}));
