import { useCallback, useEffect, useRef, useState } from "react";

interface SplitPanesProps {
  left: React.ReactNode;
  center: React.ReactNode;
  right: React.ReactNode;
  /** 左栏宽度（px），由父组件受控 */
  leftWidth: number;
  /** 右栏（Inspector）宽度（px） */
  rightWidth: number;
  onLeftResize: (width: number) => void;
  onRightResize: (width: number) => void;
  /** 右栏是否可折叠 */
  rightCollapsible?: boolean;
}

const MIN_PANE = 180;
const MAX_PANE = 720;

/** 可拖拽三栏布局：左（结构树）/ 中（详情）/ 右（Inspector）。 */
export function SplitPanes({
  left,
  center,
  right,
  leftWidth,
  rightWidth,
  onLeftResize,
  onRightResize,
  rightCollapsible = true,
}: SplitPanesProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState<"left" | "right" | null>(null);
  const [rightCollapsed, setRightCollapsed] = useState(false);

  const handleMove = useCallback(
    (event: MouseEvent) => {
      const container = containerRef.current;
      if (!container) return;
      const bounds = container.getBoundingClientRect();
      if (dragging === "left") {
        onLeftResize(Math.min(MAX_PANE, Math.max(MIN_PANE, event.clientX - bounds.left)));
      } else if (dragging === "right") {
        onRightResize(Math.min(MAX_PANE, Math.max(MIN_PANE, bounds.right - event.clientX)));
      }
    },
    [dragging, onLeftResize, onRightResize],
  );

  useEffect(() => {
    if (!dragging) return;
    const stop = () => setDragging(null);
    window.addEventListener("mousemove", handleMove);
    window.addEventListener("mouseup", stop);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    return () => {
      window.removeEventListener("mousemove", handleMove);
      window.removeEventListener("mouseup", stop);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [dragging, handleMove]);

  return (
    <div ref={containerRef} className="flex min-h-0 flex-1 overflow-hidden">
      <div style={{ width: leftWidth }} className="min-w-0 shrink-0 overflow-hidden border-r bg-background">
        {left}
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        onMouseDown={() => setDragging("left")}
        className="w-1 cursor-col-resize bg-transparent transition-colors hover:bg-border"
      />
      <div className="min-w-0 flex-1 overflow-hidden bg-muted/30">{center}</div>
      {rightCollapsible && rightCollapsed ? (
        <button
          type="button"
          onClick={() => setRightCollapsed(false)}
          className="w-6 shrink-0 border-l bg-background text-xs text-muted-foreground hover:bg-muted"
          title="展开 Inspector"
        >
          ‹
        </button>
      ) : (
        <>
          <div
            role="separator"
            aria-orientation="vertical"
            onMouseDown={() => setDragging("right")}
            className="w-1 cursor-col-resize bg-transparent transition-colors hover:bg-border"
          />
          <div
            style={{ width: rightWidth }}
            className="min-w-0 shrink-0 overflow-hidden border-l bg-background"
          >
            <div className="flex h-full flex-col">
              {rightCollapsible && (
                <button
                  type="button"
                  onClick={() => setRightCollapsed(true)}
                  className="absolute" /* 占位；折叠按钮由 Inspector 内部呈现 */
                  hidden
                />
              )}
              {right}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
