import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "@/api/client";

/** 健康检查查询：每 15 秒自动刷新；窗口重新聚焦时也会刷新。 */
export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => fetchHealth(signal),
    refetchInterval: 15_000,
    retry: 1,
  });
}
