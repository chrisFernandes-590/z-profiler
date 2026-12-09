import { useEffect, useRef, useState, type ReactNode } from "react";
import { Bug, RotateCcw } from "lucide-react";
import { ChatComposer, MessageList, useChat } from "@/features/chat";

export function HomePage({ account }: { account?: ReactNode }) {
  const { messages, submit, reset, isPending } = useChat();
  const [debugMode, setDebugMode] = useState(false);
  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const hasMessages = messages.length > 0;

  useEffect(() => {
    if (hasMessages) {
      threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, hasMessages]);

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink">
      <header className="sticky top-0 z-10 flex h-header shrink-0 items-center justify-between bg-canvas px-6">
        <div className="flex items-center gap-2.5">
          <span className="h-step-dot w-step-dot rounded-full bg-accent" />
          <span className="text-sm font-medium text-ink">z-profiler</span>
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            role="switch"
            aria-checked={debugMode}
            onClick={() => setDebugMode((prev) => !prev)}
            className="inline-flex cursor-pointer items-center gap-2 rounded-badge px-2 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink"
          >
            <Bug className="h-3.5 w-3.5" />
            <span>Debug</span>
            <span
              aria-hidden="true"
              className={`flex h-toggle-h w-toggle-w items-center rounded-full p-toggle-offset transition-colors ${
                debugMode ? "bg-action" : "bg-action-disabled"
              }`}
            >
              <span
                className={`h-toggle-thumb w-toggle-thumb rounded-full bg-surface transition-transform ${
                  debugMode ? "translate-x-toggle-shift" : "translate-x-0"
                }`}
              />
            </span>
          </button>

          {hasMessages && (
            <button
              type="button"
              onClick={reset}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-badge px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>New chat</span>
            </button>
          )}
        </div>
      </header>

      {account}

      {!hasMessages ? (
        <main className="flex flex-1 flex-col items-center justify-center px-4 pb-16">
          <div className="w-full max-w-chat space-y-6">
            <h1 className="text-center text-2xl font-medium tracking-tight text-ink">
              What can I help you with?
            </h1>
            <ChatComposer onSubmit={submit} isPending={isPending} autoFocus />
          </div>
        </main>
      ) : (
        <>
          <main className="flex-1 overflow-y-auto px-4">
            <div className="mx-auto w-full max-w-chat py-6">
              <MessageList messages={messages} debugMode={debugMode} />
              <div ref={threadEndRef} />
            </div>
          </main>

          <footer className="sticky bottom-0 shrink-0 bg-canvas px-4 pt-2 pb-6">
            <div className="mx-auto w-full max-w-chat">
              <ChatComposer onSubmit={submit} isPending={isPending} />
            </div>
          </footer>
        </>
      )}
    </div>
  );
}
