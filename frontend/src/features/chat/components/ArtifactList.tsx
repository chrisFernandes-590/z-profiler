import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Download, FileText, Loader2, Paperclip, Trash2, X } from "lucide-react";
import { downloadArtifact, getArtifact, getArtifactThumbnail } from "../api/artifacts";
import type { Artifact } from "../schemas/artifact-schema";

interface AttachAction {
  onAttach: (file: Artifact) => void;
  attachedIds: ReadonlySet<string>;
  disabled: boolean;
}

interface ArtifactActions {
  attachAction?: AttachAction;
  onRemove?: (id: string) => void;
  onDelete?: (file: Artifact) => void;
  deletingId?: string;
}

interface ArtifactListProps extends ArtifactActions {
  files: Artifact[];
  layout?: "rows" | "cards";
  sent?: boolean;
  uploadPreviews?: { id: string; filename: string }[];
}

const actionClass = "shrink-0 cursor-pointer rounded-badge p-1.5 text-ink-secondary hover:bg-surface-subtle hover:text-ink disabled:cursor-default";

const indexStatusLabels = {
  indexing: "Indexing",
  ready: "Ready",
  partial: "Partially indexed",
  unavailable: "Unavailable",
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function Thumbnail({ file, kind }: { file: Artifact; kind: string }) {
  const supported = /\.(pdf|png|jpe?g|webp|gif)$/i.test(file.filename)
    || /^(application\/pdf|image\/(png|jpeg|webp|gif))$/i.test(file.content_type);
  const query = useQuery({
    queryKey: ["artifact-thumbnail", file.id],
    queryFn: ({ signal }) => getArtifactThumbnail(file.id, signal),
    enabled: supported,
    staleTime: Infinity,
    retry: false,
  });
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!query.data) return;
    const objectUrl = URL.createObjectURL(query.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [query.data]);

  if (url) return <img src={url} alt={kind === "PDF" ? "First page preview" : "Image preview"}
    className="attachment-appear size-full object-contain" />;
  if (supported && !query.isError) {
    return <div className="attachment-shimmer absolute inset-0" role="status" aria-label="Loading preview" />;
  }
  return <FileText className="size-8 text-ink-muted" aria-hidden="true" />;
}

function ArtifactListItem({
  file,
  downloadingId,
  onDownload,
  attachAction,
  onRemove,
  onDelete,
  deletingId,
  layout,
  sent,
}: ArtifactActions & {
  file: Artifact;
  downloadingId: string | null;
  onDownload: (file: Artifact) => void;
  layout: "rows" | "cards";
  sent: boolean;
}) {
  const indexable = file.origin === "upload" && /\.(pdf|docx|txt|md|markdown)$/i.test(file.filename);
  const trackStatus = file.index_status === "indexing" || (sent && indexable && !file.index_status);
  const { data: liveStatus } = useQuery({
    queryKey: ["artifact-index-status", file.id],
    queryFn: async ({ signal }) => (await getArtifact(file.id, signal)).index_status ?? null,
    enabled: trackStatus,
    staleTime: 7_000,
    refetchInterval: (query) => {
      const status = query.state.data;
      if (status != null && status !== "indexing") return false;
      if (status === null && query.state.dataUpdateCount >= 5) return false;
      return query.state.status === "error" ? 15_000 : 7_000;
    },
  });
  const indexStatus = trackStatus && liveStatus !== undefined
    ? liveStatus
    : file.index_status;
  const isAttached = attachAction?.attachedIds.has(file.id) ?? false;

  if (layout === "cards") {
    const kind = file.content_type === "application/pdf" ? "PDF"
      : (file.filename.includes(".") ? file.filename.split(".").pop()?.slice(0, 7).toUpperCase() : null) || "FILE";
    return (
      <li className="attachment-appear w-32 min-w-0 shrink-0">
        <div className="attachment-preview">
          <Thumbnail file={file} kind={kind} />
          <span className="absolute bottom-1.5 left-1.5 rounded-md bg-ink px-1.5 py-0.5 text-[0.625rem] font-semibold text-surface">
            {kind}
          </span>
          <div className="absolute top-1.5 right-1.5 flex gap-1">
            <button type="button" className={`${actionClass} border border-edge bg-surface`}
              aria-label={`Download ${file.filename}`} title="Download" disabled={downloadingId !== null}
              onClick={() => onDownload(file)}>
              {downloadingId === file.id
                ? <Loader2 className="size-3 motion-safe:animate-spin" aria-hidden="true" />
                : <Download className="size-3" aria-hidden="true" />}
            </button>
            {onRemove && (
              <button type="button" className={`${actionClass} border border-edge bg-surface`}
                aria-label={`Remove ${file.filename} from message`} title="Remove from message"
                onClick={() => onRemove(file.id)}>
                <X className="size-3" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
        <p className="mt-1.5 truncate text-xs font-medium" title={file.filename}>{file.filename}</p>
        {indexStatus && (
          <p role="status" className={`flex items-center gap-1 text-[0.6875rem] ${indexStatus === "ready" ? "attachment-appear text-success" : "text-ink-muted"}`}>
            {indexStatus === "indexing" && <Loader2 className="size-3 motion-safe:animate-spin" aria-hidden="true" />}
            {indexStatus === "ready" && <Check className="size-3" aria-hidden="true" />}
            {indexStatusLabels[indexStatus]}
          </p>
        )}
        {!indexStatus && indexable && onRemove && (
          <p className="text-[0.6875rem] text-ink-muted">Indexes when sent</p>
        )}
      </li>
    );
  }

  return (
    <li className="flex min-w-0 items-center gap-2 rounded-md border border-edge bg-surface py-1.5 pl-2.5 pr-1.5">
      <FileText className="h-4 w-4 shrink-0 text-ink-secondary" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm leading-snug font-medium text-ink" title={file.filename}>{file.filename}</p>
        <div className="flex flex-wrap items-center gap-x-2 text-xs text-ink-secondary">
          <span>{formatFileSize(file.size_bytes)}</span>
          {indexStatus && (
            <span role="status" className={indexStatus === "ready" ? "text-success" : undefined}>
              <span className="sr-only">{file.filename} indexing status </span>
              {indexStatusLabels[indexStatus]}
            </span>
          )}
        </div>
      </div>
      {attachAction && (
        <button
          type="button"
          className={`${actionClass} inline-flex items-center gap-1 text-xs font-medium disabled:opacity-60`}
          aria-label={isAttached ? `${file.filename} attached to message` : `Attach ${file.filename} to message`}
          title={isAttached ? "Attached to message" : "Attach to message"}
          disabled={isAttached || attachAction.disabled || deletingId === file.id}
          onClick={() => attachAction.onAttach(file)}
        >
          <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
          {isAttached ? "Attached" : "Attach"}
        </button>
      )}
      <button
        type="button"
        className={actionClass}
        aria-label={`Download ${file.filename}`}
        title="Download"
        disabled={downloadingId !== null || deletingId === file.id}
        onClick={() => onDownload(file)}
      >
        {downloadingId === file.id
          ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          : <Download className="h-4 w-4" aria-hidden="true" />}
      </button>
      {onRemove && (
        <button
          type="button"
          className={actionClass}
          aria-label={`Remove ${file.filename} from message`}
          title="Remove from message"
          onClick={() => onRemove(file.id)}
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
      {onDelete && (
        <button
          type="button"
          className={`${actionClass} hover:text-danger`}
          aria-label={`Delete ${file.filename}`}
          title="Delete"
          disabled={deletingId !== undefined || downloadingId === file.id}
          onClick={() => onDelete(file)}
        >
          {deletingId === file.id
            ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            : <Trash2 className="h-4 w-4" aria-hidden="true" />}
        </button>
      )}
    </li>
  );
}

export function ArtifactList({ files, layout = "rows", sent = false, uploadPreviews = [], ...actions }: ArtifactListProps) {
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function download(file: Artifact) {
    if (downloadingId) return;
    setDownloadingId(file.id);
    setError("");
    try {
      await downloadArtifact(file);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not download this file.");
    } finally {
      setDownloadingId(null);
    }
  }

  if (!files.length && !uploadPreviews.length) return null;
  return (
    <div className="min-w-0 space-y-2">
      <ul className={layout === "cards" ? "flex gap-2.5 overflow-x-auto p-1" : "space-y-1.5"} aria-label="Files">
        {files.map((file) => (
          <ArtifactListItem
            key={file.id}
            file={file}
            downloadingId={downloadingId}
            onDownload={(file) => void download(file)}
            layout={layout}
            sent={sent}
            {...actions}
          />
        ))}
        {uploadPreviews.map((preview) => (
          <li key={preview.id} className="w-32 shrink-0" aria-busy="true">
            <div className="attachment-preview attachment-shimmer" aria-hidden="true" />
            <p className="mt-1.5 truncate text-xs font-medium" title={preview.filename}>{preview.filename}</p>
            <p className="text-[0.6875rem] text-ink-muted" role="status">Uploading…</p>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}
