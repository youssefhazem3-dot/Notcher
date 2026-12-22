import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { isRenderBusy } from "./components/ExportDock";
import type { RenderStatus } from "./types";

/** Every render the app knows about, refreshed while any of them is still going. */
export function useRenderQueue() {
  const [jobs, setJobs] = useState<RenderStatus[]>([]);
  const refresh = useCallback(() => api.listRenders().then(setJobs).catch(() => {}), []);
  const active = jobs.some(isRenderBusy);

  useEffect(() => {
    refresh();
  }, [refresh]);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(refresh, 600);
    return () => window.clearInterval(id);
  }, [active, refresh]);

  return {
    jobs,
    refresh,
    cancel: (id: string) => api.cancelRender(id).then(refresh).catch(() => {}),
    clearFinished: () => api.clearFinishedRenders().then(refresh).catch(() => {}),
  };
}
