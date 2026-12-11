import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

const HighlightedCode = lazy(() => import("./HighlightedCode"));

export function CodeBlock({ source, language }: { source: string; language: string }) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "error">("idle");
  const resetTimer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(resetTimer.current), []);

  async function copy() {
    window.clearTimeout(resetTimer.current);
    try {
      await navigator.clipboard.writeText(source);
      setCopyState("copied");
    } catch {
      setCopyState("error");
    }
    resetTimer.current = window.setTimeout(() => setCopyState("idle"), 2200);
  }

  const plain = <pre tabIndex={0} aria-label="Code"><code>{source}</code></pre>;
  const label = language || "text";

  return (
    <div className="chat-code-block">
      <div className="chat-code-header">
        <span className="truncate" title={label}>{label}</span>
        <span role="status" className="ml-auto">
          {copyState === "copied" ? "Copied" : copyState === "error" ? "Could not copy" : ""}
        </span>
        <button
          type="button"
          aria-label="Copy code"
          title="Copy code"
          className="grid size-7 shrink-0 cursor-pointer place-items-center rounded-md text-ink-secondary hover:bg-surface-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-edge-focus disabled:cursor-default disabled:opacity-50"
          disabled={!source}
          onClick={() => void copy()}
        >
          {copyState === "copied" ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
        </button>
      </div>
      {language && source.length <= 30_000 ? (
        <Suspense fallback={plain}>
          <HighlightedCode source={source} language={language} />
        </Suspense>
      ) : plain}
    </div>
  );
}
