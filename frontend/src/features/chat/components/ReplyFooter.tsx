import { useState } from "react";
import { Check, Copy, Download, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";
import { downloadAllArtifacts } from "../api/artifacts";
import type { ChatMessage } from "../hooks/useChat";
import { ArtifactList } from "./ArtifactList";

const action = "inline-flex min-h-8 min-w-8 cursor-pointer items-center justify-center rounded-md text-ink-secondary transition-colors hover:bg-surface-subtle hover:text-ink focus-visible:outline-2 focus-visible:outline-edge-focus disabled:cursor-default disabled:opacity-40 aria-pressed:bg-accent-bg aria-pressed:text-accent";

export function ReplyFooter({ reply, onRedo, redoDisabled }: {
  reply: ChatMessage;
  onRedo: () => void;
  redoDisabled: boolean;
}) {
  const [vote, setVote] = useState<"like" | "dislike" | null>(null);
  const [copied, setCopied] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");
  const files = reply.files ?? [];

  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(reply.content);
      setCopied(true);
    } catch {
      setError("Could not copy this reply.");
    }
  }

  async function downloadAll() {
    if (downloading) return;
    setDownloading(true);
    setError("");
    try {
      await downloadAllArtifacts(files);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not download the files.");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <footer className="space-y-2">
      {files.length > 0 && (
        <section aria-label="Downloadable files" className="space-y-2">
          <ArtifactList files={files} layout="cards" sent />
          <button type="button" disabled={downloading} onClick={() => void downloadAll()}
            className={`${action} gap-2 border border-edge bg-surface px-2.5 text-xs font-medium`}>
            <Download size={14} aria-hidden="true" />
            {downloading ? "Downloading…" : "Download all"}
          </button>
        </section>
      )}
      <div className="flex flex-wrap items-center gap-0.5" role="group" aria-label="Reply actions">
        <button type="button" className={action} aria-label={copied ? "Copied" : "Copy reply"}
          title={copied ? "Copied" : "Copy reply"} disabled={!reply.content} onClick={() => void copy()}>
          {copied ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
        </button>
        <button type="button" className={action} aria-label="Like reply" title="Like reply"
          aria-pressed={vote === "like"} onClick={() => setVote(vote === "like" ? null : "like")}>
          <ThumbsUp size={15} aria-hidden="true" />
        </button>
        <button type="button" className={action} aria-label="Dislike reply" title="Dislike reply"
          aria-pressed={vote === "dislike"} onClick={() => setVote(vote === "dislike" ? null : "dislike")}>
          <ThumbsDown size={15} aria-hidden="true" />
        </button>
        <button type="button" className={action} aria-label="Redo reply"
          title={redoDisabled ? "Redo is available for the latest reply" : "Redo reply"}
          disabled={redoDisabled} onClick={onRedo}>
          <RotateCcw size={15} aria-hidden="true" />
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </footer>
  );
}
