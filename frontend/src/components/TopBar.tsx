import { Copy, Minus, Square, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

interface WebViewBridge {
  postMessage: (message: string) => void;
  addEventListener: (type: "message", listener: (e: { data: unknown }) => void) => void;
  removeEventListener: (type: "message", listener: (e: { data: unknown }) => void) => void;
}

function getWebViewBridge(): WebViewBridge | null {
  const w = window as unknown as { chrome?: { webview?: WebViewBridge } };
  return w.chrome?.webview ?? null;
}

export function TopBar({ children }: { children?: ReactNode }) {
  const [isMaximized, setIsMaximized] = useState(false);
  const bridge = getWebViewBridge();

  useEffect(() => {
    if (!bridge) return;
    const onMsg = (e: { data: unknown }) => {
      if (e.data === "window:maximized") setIsMaximized(true);
      if (e.data === "window:normal") setIsMaximized(false);
    };
    bridge.addEventListener("message", onMsg);
    bridge.postMessage("window:state");
    return () => bridge.removeEventListener("message", onMsg);
  }, [bridge]);

  const handleDragStart = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!bridge || e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button, [data-nodrag]")) return;
    if (e.detail === 2) {
      bridge.postMessage("window:maximize");
      return;
    }
    bridge.postMessage("window:drag");
  };

  return (
    <header
      onMouseDown={handleDragStart}
      className="h-12 shrink-0 pl-5 pr-3 border-b border-zinc-800/90 bg-[#0E0E10] flex items-center justify-between select-none"
    >
      {/* Big Notcher Icon + Big Wordmark */}
      <div className="flex items-center gap-5">
      <div className="flex items-center gap-3 pointer-events-none">
        <div className="w-8 h-8 rounded-lg bg-amber-500 flex items-center justify-center shadow-[0_0_20px_rgba(245,158,11,0.22)]">
          <svg viewBox="0 0 24 24" className="w-5 h-5" fill="none">
            <path
              d="M5 3.5A1.5 1.5 0 0 1 6.5 2h11A1.5 1.5 0 0 1 19 3.5v18.1a.4.4 0 0 1-.62.33L12 17.7l-6.38 4.23a.4.4 0 0 1-.62-.33V3.5Z"
              fill="#0E0E10"
            />
            <path
              d="M7.5 10h2l1.2-3 1.7 6 1.2-3h2.9"
              stroke="#F59E0B"
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
        <span className="text-[19px] font-semibold tracking-tight text-zinc-50">
          Notcher
        </span>
      </div>
      {children}
      </div>

      {/* Clean Window Controls (Minimize / Maximize / Close) */}
      {bridge && (
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => bridge.postMessage("window:minimize")}
            title="Minimize"
            aria-label="Minimize"
            className="w-10 h-9 rounded-lg text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80 flex items-center justify-center transition-colors cursor-pointer"
          >
            <Minus className="w-4 h-4" />
          </button>

          <button
            type="button"
            onClick={() => bridge.postMessage("window:maximize")}
            title={isMaximized ? "Restore" : "Maximize"}
            aria-label={isMaximized ? "Restore" : "Maximize"}
            className="w-10 h-9 rounded-lg text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80 flex items-center justify-center transition-colors cursor-pointer"
          >
            {isMaximized ? (
              <Copy className="w-3.5 h-3.5 -scale-x-100" />
            ) : (
              <Square className="w-3.5 h-3.5" />
            )}
          </button>

          <button
            type="button"
            onClick={() => bridge.postMessage("window:close")}
            title="Close"
            aria-label="Close"
            className="w-10 h-9 rounded-lg text-zinc-400 hover:text-white hover:bg-rose-600/90 flex items-center justify-center transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}
    </header>
  );
}
