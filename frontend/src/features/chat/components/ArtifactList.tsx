import { useState } from "react";
import { Download, FileText, Loader2, X } from "lucide-react";
import { downloadArtifact } from "../api/artifacts";
import type { Artifact } from "../schemas/artifact-schema";

interface ArtifactListProps {
  files: Artifact[];
  onRemove?: (id: string) => void;
}

const actionClass = "shrink-0 cursor-pointer rounded-badge p-1.5 text-ink-secondary hover:bg-surface-subtle hover:text-ink disabled:cursor-default";

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

export function ArtifactList({ files, onRemove }: ArtifactListProps) {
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

  if (!files.length) return null;
  return (
    <div className="min-w-0 space-y-2">
      <ul className="space-y-1.5" aria-label="Files">
        {files.map((file) => (
          <li key={file.id} className="flex min-w-0 items-center gap-2 rounded-md border border-edge bg-surface py-1.5 pl-2.5 pr-1.5">
            <FileText className="h-4 w-4 shrink-0 text-ink-secondary" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm leading-snug font-medium text-ink" title={file.filename}>{file.filename}</p>
              <p className="text-xs text-ink-secondary">{formatFileSize(file.size_bytes)}</p>
            </div>
            <button
              type="button"
              className={actionClass}
              aria-label={`Download ${file.filename}`}
              title="Download"
              disabled={downloadingId !== null}
              onClick={() => void download(file)}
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
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}
