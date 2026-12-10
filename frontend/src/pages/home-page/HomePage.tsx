import { useEffect, useId, useRef, useState, type DragEvent, type ReactNode } from "react";
import { Activity, FolderOpen, Plus, SlidersHorizontal, Upload } from "lucide-react";
import { ArtifactList, ChatComposer, FilesPanel, MessageList, useChat } from "@/features/chat";

export function HomePage({
  account,
  filesOwnerId,
}: { account?: ReactNode; filesOwnerId?: string }) {
  const allowAttachments = Boolean(filesOwnerId);
  const {
    messages, chatId, submit, reset, isPending,
    pendingFiles, uploadPreviews, attachFiles, attachSavedFile, removePendingFile,
    removeDeletedFile, isUploading, uploadError,
  } = useChat(allowAttachments);
  const [debugMode, setDebugMode] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const dragDepth = useRef(0);
  const filesPanelId = useId();
  const filesButtonRef = useRef<HTMLButtonElement | null>(null);
  const composerInputRef = useRef<HTMLTextAreaElement | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const hasMessages = messages.length > 0;
  const attachmentsBusy = isPending || isUploading;

  useEffect(() => {
    if (hasMessages) {
      threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, hasMessages]);

  const onDragEnter = (event: DragEvent) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    dragDepth.current += 1;
    setIsDragging(true);
  };

  const onDragLeave = () => {
    if (dragDepth.current === 0) return;
    dragDepth.current -= 1;
    if (dragDepth.current === 0) setIsDragging(false);
  };

  const onDragOver = (event: DragEvent) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = allowAttachments && !attachmentsBusy ? "copy" : "none";
  };

  const onDrop = (event: DragEvent) => {
    if (dragDepth.current === 0 && !event.dataTransfer.files.length && !event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    dragDepth.current = 0;
    setIsDragging(false);
    if (!allowAttachments || attachmentsBusy || !event.dataTransfer.files.length) return;
    setFilesOpen(false);
    composerInputRef.current?.focus();
    void attachFiles(Array.from(event.dataTransfer.files));
  };

  const composer = (
    <ChatComposer
      key={chatId}
      onSubmit={submit}
      isPending={isPending}
      isUploading={isUploading}
      onAttach={allowAttachments ? attachFiles : undefined}
      inputRef={composerInputRef}
      placeholder="Ask Z-Profiler…"
      autoFocus={!hasMessages}
    >
      {(pendingFiles.length > 0 || isUploading || uploadError) && (
        <div className="mb-3 space-y-2">
          <ArtifactList layout="cards" files={pendingFiles}
            uploadPreviews={uploadPreviews} onRemove={removePendingFile} />
          {uploadError && <p role="alert" className="text-sm text-danger">{uploadError}</p>}
        </div>
      )}
    </ChatComposer>
  );

  return (
    <div
      className="flex h-dvh min-w-0 flex-col bg-canvas text-ink lg:flex-row"
      onDragEnter={onDragEnter}
      onDragLeave={onDragLeave}
      onDragOver={onDragOver}
      onDrop={onDrop}
    >
      <aside
        aria-label="Workspace"
        className="relative z-30 flex shrink-0 flex-wrap items-center gap-x-3 border-b border-edge bg-rail px-3 py-2.5 sm:px-5 lg:w-56 lg:flex-col lg:items-stretch lg:gap-0 lg:border-r lg:border-b-0 lg:px-4 lg:py-5"
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !filesOpen) return;
          setFilesOpen(false);
          filesButtonRef.current?.focus();
        }}
      >
        <div className="flex items-center gap-2.5 lg:px-1 lg:pb-7">
          <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-action text-ink-on-action">
            <Activity className="size-4" aria-hidden="true" />
          </span>
          <span className="text-[0.9375rem] font-semibold tracking-tight">Z-Profiler</span>
        </div>

        <nav aria-label="Chat controls" className="ml-auto flex items-center gap-1 lg:ml-0 lg:flex-col lg:items-stretch lg:gap-1.5">
          <button
            type="button"
            aria-label="New chat"
            title="New chat"
            onClick={() => {
              reset();
              setFilesOpen(false);
            }}
            className="workspace-action border border-edge bg-surface text-ink lg:mb-2"
          >
            <Plus className="size-4" aria-hidden="true" />
            <span className="hidden md:inline">New chat</span>
          </button>
          {filesOwnerId && (
            <button
              ref={filesButtonRef}
              type="button"
              aria-label="Files"
              title="Files"
              aria-expanded={filesOpen}
              aria-controls={filesOpen ? filesPanelId : undefined}
              onClick={() => setFilesOpen((open) => !open)}
              className="workspace-action"
            >
              <FolderOpen className="size-4" aria-hidden="true" />
              <span className="hidden md:inline">Files</span>
            </button>
          )}
          <button
            type="button"
            role="switch"
            aria-label="Debug"
            aria-checked={debugMode}
            onClick={() => setDebugMode((prev) => !prev)}
            title="Debug"
            className="workspace-action"
          >
            <SlidersHorizontal className="size-4" aria-hidden="true" />
            <span className="hidden md:inline">Debug</span>
            <span
              aria-hidden="true"
              className={`hidden h-toggle-h w-toggle-w items-center rounded-full p-toggle-offset transition-colors lg:ml-auto lg:flex ${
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
        </nav>
        {account && <div className="w-full lg:mt-auto lg:border-t lg:border-edge lg:pt-3">{account}</div>}
        {filesOpen && filesOwnerId && (
          <FilesPanel
            id={filesPanelId}
            ownerId={filesOwnerId}
            pendingFiles={pendingFiles}
            attachmentsBusy={attachmentsBusy}
            onFileAttached={(file) => {
              if (!attachSavedFile(file)) return;
              setFilesOpen(false);
              composerInputRef.current?.focus();
            }}
            onFileDeleted={removeDeletedFile}
          />
        )}
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {!hasMessages ? (
          <main className="flex min-h-0 flex-1 overflow-y-auto px-4 py-10 sm:px-8">
            <div className="m-auto w-full max-w-chat sm:pb-12">
              <div className="mb-7 text-left sm:mb-9">
                <h1 className="font-display text-[clamp(2.25rem,5vw,3.9rem)] leading-[1.07] tracking-[-0.05em]">
                  What would you like to explore?
                </h1>
                <p className="mt-3 text-sm text-ink-secondary sm:text-base">
                  Ask about your portfolio, a document, or a chart.
                </p>
              </div>
              {composer}
            </div>
          </main>
        ) : (
          <>
            <main className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-8">
              <div className="mx-auto w-full max-w-chat pt-8 pb-4 sm:pt-12">
                <MessageList messages={messages} debugMode={debugMode} />
                <div ref={threadEndRef} />
              </div>
            </main>
            <footer className="shrink-0 bg-canvas px-4 pt-3 pb-4 sm:px-8 sm:pb-6">
              <div className="mx-auto w-full max-w-chat">{composer}</div>
            </footer>
          </>
        )}
      </div>
      {isDragging && (
        <div className="pointer-events-none fixed inset-0 z-50 grid place-items-center bg-canvas/90 p-6 backdrop-blur-xs">
          <div className="grid size-full max-h-[50vh] max-w-xl place-content-center gap-3 rounded-composer border-2 border-dashed border-edge-focus bg-surface/70 px-6 text-center">
            <Upload className="mx-auto size-7 text-action" aria-hidden="true" />
            <p role="status" className="font-display text-2xl">
              {!allowAttachments ? "File uploads are unavailable" : attachmentsBusy
                ? "Wait for the current turn to finish" : "Drop files to attach"}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
