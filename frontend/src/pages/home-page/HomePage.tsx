import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type DragEvent, type ReactNode } from "react";
import { Bookmark, FolderOpen, Plus, SlidersHorizontal, Upload } from "lucide-react";
import { ArtifactList, ChatComposer, FilesPanel, MessageList, useChat } from "@/features/chat";
import { MemoriesPanel, RecentChats } from "@/features/chat/components/ChatLibrary";

const minSidebarWidth = 184;
const maxSidebarWidth = 384;
const defaultSidebarWidth = 224;
const sidebarWidthKey = "z-profiler:sidebar-width";

function clampSidebarWidth(width: number) {
  return Math.min(maxSidebarWidth, Math.max(minSidebarWidth, Math.round(width)));
}

export function HomePage({
  account,
  filesOwnerId,
}: { account?: ReactNode; filesOwnerId?: string }) {
  const allowAttachments = Boolean(filesOwnerId);
  const {
    messages, chatId, submit, redo, reset, isPending,
    openChat, loadOlder, hasOlder, isLoadingOlder, isRestoring, historyError,
    pendingFiles, uploadPreviews, attachFiles, attachSavedFile, removePendingFile,
    removeDeletedFile, isUploading, uploadError,
  } = useChat(filesOwnerId);
  const [debugMode, setDebugMode] = useState(false);
  const [panel, setPanel] = useState<"files" | "memories" | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    const width = Number(localStorage.getItem(sidebarWidthKey));
    return width > 0 ? clampSidebarWidth(width) : defaultSidebarWidth;
  });
  const resizeStart = useRef<{ pointer: number; x: number; width: number } | null>(null);
  const dragDepth = useRef(0);
  const panelId = useId();
  const sidebarId = useId();
  const panelButtonRef = useRef<HTMLButtonElement | null>(null);
  const composerInputRef = useRef<HTMLTextAreaElement | null>(null);
  const transcriptRef = useRef<HTMLElement | null>(null);
  const transcriptContentRef = useRef<HTMLDivElement | null>(null);
  const followTranscriptRef = useRef(true);
  const hasMessages = messages.length > 0;
  const lastMessage = messages.at(-1);
  const attachmentsBusy = isPending || isUploading || isRestoring;

  useEffect(() => {
    localStorage.setItem(sidebarWidthKey, String(sidebarWidth));
  }, [sidebarWidth]);

  useLayoutEffect(() => {
    const transcript = transcriptRef.current;
    followTranscriptRef.current = true;
    if (transcript) transcript.scrollTop = transcript.scrollHeight;
  }, [lastMessage?.id, lastMessage?.startedAt, isRestoring]);

  useEffect(() => {
    const transcript = transcriptRef.current;
    const content = transcriptContentRef.current;
    if (!transcript || !content) return;
    const observer = new ResizeObserver(() => {
      if (followTranscriptRef.current) transcript.scrollTop = transcript.scrollHeight;
    });
    observer.observe(content);
    observer.observe(transcript);
    return () => observer.disconnect();
  }, [hasMessages, isRestoring]);

  const viewChat = (id: string) => {
    openChat(id);
    setPanel(null);
  };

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
    setPanel(null);
    composerInputRef.current?.focus();
    void attachFiles(Array.from(event.dataTransfer.files));
  };

  const composer = (
    <ChatComposer
      key={chatId}
      onSubmit={submit}
      isPending={isPending || isRestoring}
      isUploading={isUploading}
      onAttach={allowAttachments ? attachFiles : undefined}
      inputRef={composerInputRef}
      placeholder="Ask anything…"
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
      className="flex h-dvh min-w-0 flex-col overflow-clip bg-canvas text-ink lg:flex-row"
      onDragEnter={onDragEnter}
      onDragLeave={onDragLeave}
      onDragOver={onDragOver}
      onDrop={onDrop}
    >
      <aside
        id={sidebarId}
        aria-label="Workspace"
        style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
        className="relative z-30 flex shrink-0 flex-wrap items-center gap-x-3 border-b border-edge bg-rail px-3 py-2.5 sm:px-5 lg:w-[var(--sidebar-width)] lg:flex-col lg:items-stretch lg:gap-0 lg:border-r lg:border-b-0 lg:px-4 lg:py-5"
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !panel) return;
          setPanel(null);
          panelButtonRef.current?.focus();
        }}
      >
        <nav aria-label="Chat controls" className="ml-auto flex shrink-0 items-center gap-1 lg:ml-0 lg:flex-col lg:items-stretch lg:gap-1.5">
          <button
            type="button"
            aria-label="New chat"
            title="New chat"
            onClick={() => {
              reset();
              setPanel(null);
            }}
            className="workspace-action border border-edge bg-surface text-ink lg:mb-2"
          >
            <Plus className="size-4" aria-hidden="true" />
            <span className="hidden md:inline">New chat</span>
          </button>
          {filesOwnerId && ([
            ["memories", "Memory", Bookmark],
            ["files", "Files", FolderOpen],
          ] as const).map(([target, label, Icon]) => (
            <button
              key={target}
              type="button"
              aria-label={label}
              title={label}
              aria-expanded={panel === target}
              aria-controls={panel === target ? panelId : undefined}
              onClick={(event) => {
                panelButtonRef.current = event.currentTarget;
                setPanel(panel === target ? null : target);
              }}
              className="workspace-action"
            >
              <Icon className="size-4" aria-hidden="true" />
              <span className="hidden md:inline">{label}</span>
            </button>
          ))}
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
        {filesOwnerId && (
          <RecentChats ownerId={filesOwnerId} chatId={chatId} onOpen={viewChat} />
        )}
        {account && <div className="w-full shrink-0 lg:mt-auto lg:border-t lg:border-edge lg:pt-3">{account}</div>}
        {panel === "memories" && filesOwnerId && (
          <MemoriesPanel id={panelId} ownerId={filesOwnerId} onOpenChat={viewChat} />
        )}
        {panel === "files" && filesOwnerId && (
          <FilesPanel
            id={panelId}
            ownerId={filesOwnerId}
            pendingFiles={pendingFiles}
            attachmentsBusy={attachmentsBusy}
            onFileAttached={(file) => {
              if (!attachSavedFile(file)) return;
              setPanel(null);
              composerInputRef.current?.focus();
            }}
            onFileDeleted={removeDeletedFile}
          />
        )}
        <div
          role="separator"
          aria-label="Resize sidebar"
          aria-orientation="vertical"
          aria-controls={sidebarId}
          aria-valuemin={minSidebarWidth}
          aria-valuemax={maxSidebarWidth}
          aria-valuenow={sidebarWidth}
          tabIndex={0}
          className="absolute inset-y-0 -right-1 z-30 hidden w-2 cursor-col-resize touch-none select-none hover:bg-edge-focus/40 focus-visible:bg-edge-focus/40 active:bg-edge-focus/60 lg:block"
          onPointerDown={(event) => {
            if (event.button !== 0 || resizeStart.current) return;
            event.preventDefault();
            resizeStart.current = { pointer: event.pointerId, x: event.clientX, width: sidebarWidth };
            event.currentTarget.setPointerCapture(event.pointerId);
            event.currentTarget.focus({ preventScroll: true });
          }}
          onPointerMove={(event) => {
            const start = resizeStart.current;
            if (start?.pointer === event.pointerId) {
              setSidebarWidth(clampSidebarWidth(start.width + event.clientX - start.x));
            }
          }}
          onLostPointerCapture={(event) => {
            if (resizeStart.current?.pointer === event.pointerId) resizeStart.current = null;
          }}
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            setSidebarWidth((width) => {
              if (event.key === "Home") return minSidebarWidth;
              if (event.key === "End") return maxSidebarWidth;
              return clampSidebarWidth(width + (event.key === "ArrowLeft" ? -16 : 16));
            });
          }}
        />
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {historyError && <p role="alert" className="px-4 pt-3 text-sm text-danger sm:px-8">{historyError}</p>}
        {isRestoring ? (
          <main className="grid flex-1 place-content-center text-sm text-ink-secondary">
            <p role="status">Opening chat…</p>
          </main>
        ) : !hasMessages ? (
          <main className="flex min-h-0 flex-1 overflow-y-auto px-4 py-10 sm:px-8">
            <div className="m-auto w-full max-w-chat sm:pb-12">
              <div className="mb-7 text-left sm:mb-9">
                <h1 className="font-semibold text-[clamp(2.25rem,5vw,3.9rem)] leading-[1.07] tracking-[-0.05em]">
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
            <main
              ref={transcriptRef}
              onScroll={(event) => {
                const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
                followTranscriptRef.current = scrollHeight - scrollTop - clientHeight < 64;
              }}
              className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain px-4 sm:px-8"
            >
              <div ref={transcriptContentRef} className="mx-auto w-full max-w-chat pt-8 pb-4 sm:pt-12">
                {hasOlder && (
                  <button
                    type="button"
                    disabled={isLoadingOlder}
                    onClick={() => void loadOlder()}
                    className="mx-auto mb-6 block cursor-pointer text-sm font-medium underline underline-offset-2 disabled:opacity-50"
                  >
                    {isLoadingOlder ? "Loading…" : "Load earlier messages"}
                  </button>
                )}
                <MessageList messages={messages} debugMode={debugMode} onRedo={redo} isPending={isPending} />
              </div>
            </main>
            <footer className="max-h-[55dvh] shrink-0 overflow-y-auto overscroll-y-contain bg-canvas px-4 pt-3 pb-4 sm:px-8 sm:pb-6">
              <div className="mx-auto w-full max-w-chat">{composer}</div>
            </footer>
          </>
        )}
      </div>
      {isDragging && (
        <div className="pointer-events-none fixed inset-0 z-50 grid place-items-center bg-canvas/90 p-6 backdrop-blur-xs">
          <div className="grid size-full max-h-[50vh] max-w-xl place-content-center gap-3 rounded-composer border-2 border-dashed border-edge-focus bg-surface/70 px-6 text-center">
            <Upload className="mx-auto size-7 text-action" aria-hidden="true" />
            <p role="status" className="text-2xl font-semibold">
              {!allowAttachments ? "File uploads are unavailable" : attachmentsBusy
                ? "Wait for the current turn to finish" : "Drop files to attach"}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
