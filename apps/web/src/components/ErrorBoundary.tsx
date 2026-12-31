import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "@/components/ui/button";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/** 兜底错误边界：任何子视图渲染异常都不会导致整页白屏。 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Unhandled UI error:", error, info.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ error: null });
  };

  render(): ReactNode {
    if (this.state.error) {
      return (
        <div className="flex min-h-screen items-center justify-center p-6">
          <div className="w-full max-w-md rounded-lg border bg-card p-6 text-card-foreground shadow-sm">
            <h1 className="text-lg font-semibold">页面渲染出错</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              界面组件发生未捕获异常，已阻止整页崩溃。可尝试重试；若仍失败请查看控制台日志。
            </p>
            <pre className="mt-3 max-h-40 overflow-auto rounded-md bg-muted p-3 text-xs">
              {this.state.error.message}
            </pre>
            <Button className="mt-4" onClick={this.handleReset}>
              重试
            </Button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
