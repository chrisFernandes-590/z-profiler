import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Bug, FolderOpen, RotateCcw } from "lucide-react";
import { ArtifactList, ChatComposer, FilesPanel, MessageList, useChat } from "@/features/chat";

export function HomePage({
  account,
  filesOwnerId,
}: { account?: ReactNode; filesOwnerId?: string }) {
  const allowAttachments = Boolean(filesOwnerId);
  const {
    messages, chatId, submit, reset, isPending,
    pendingFiles, attachFiles, removePendingFile, isUploading, uploadError,
  } = useChat(allowAttachments);
  const [debugMode, setDebugMode] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const filesPanelId = useId();
  const filesButtonRef = useRef<HTMLButtonElement | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const hasMessages = messages.length > 0;

  useEffect(() => {
    if (hasMessages) {
      threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, hasMessages]);

  const composer = (
    <ChatComposer
      key={chatId}
      onSubmit={submit}
      isPending={isPending}
      isUploading={isUploading}
      onAttach={allowAttachments ? attachFiles : undefined}
      placeholder={allowAttachments ? "Ask a question or describe a file to create..." : undefined}
      autoFocus={!hasMessages}
    >
      {(pendingFiles.length > 0 || isUploading || uploadError) && (
        <div className="mb-3 space-y-2">
          <ArtifactList files={pendingFiles} onRemove={removePendingFile} />
          {isUploading && <p role="status" className="text-sm text-ink-secondary">Uploading files…</p>}
          {uploadError && <p role="alert" className="text-sm text-danger">{uploadError}</p>}
        </div>
      )}
    </ChatComposer>
  );

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink">
      <header
        className="sticky top-0 z-10 flex h-header shrink-0 items-center justify-between bg-canvas px-4 sm:px-6"
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !filesOpen) return;
          setFilesOpen(false);
          filesButtonRef.current?.focus();
        }}
      >
        <div className="flex items-center gap-2.5">
          <span className="h-step-dot w-step-dot rounded-full bg-accent" />
          <span className="text-sm font-medium text-ink">z-profiler</span>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          {filesOwnerId && (
            <button
              ref={filesButtonRef}
              type="button"
              aria-label="Files"
              title="Files"
              aria-expanded={filesOpen}
              aria-controls={filesOpen ? filesPanelId : undefined}
              onClick={() => setFilesOpen((open) => !open)}
              className="inline-flex cursor-pointer items-center gap-2 rounded-badge px-2 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink"
            >
              <FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Files</span>
            </button>
          )}
          <button
            type="button"
            role="switch"
            aria-label="Debug"
            aria-checked={debugMode}
            onClick={() => setDebugMode((prev) => !prev)}
            className="inline-flex cursor-pointer items-center gap-2 rounded-badge px-2 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink"
          >
            <Bug className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Debug</span>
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

          {(hasMessages || pendingFiles.length > 0 || isUploading) && (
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
        {filesOpen && filesOwnerId && <FilesPanel id={filesPanelId} ownerId={filesOwnerId} />}
      </header>

      {account}

      {!hasMessages ? (
        <main className="flex flex-1 flex-col items-center justify-center px-4 pb-16">
          <div className="w-full max-w-chat space-y-6">
            <h1 className="text-center text-2xl font-medium tracking-tight text-ink">
              What can I help you with?
            </h1>
            {composer}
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
              {composer}
            </div>
          </footer>
        </>
      )}
    </div>
  );
}
