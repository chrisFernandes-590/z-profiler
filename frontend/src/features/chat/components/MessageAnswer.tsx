import { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { downloadArtifact } from "../api/artifacts";
import type { Citation } from "../schemas/chat-schema";

interface MarkdownNode {
  type: string;
  value?: string;
  children?: MarkdownNode[];
  url?: string;
}

function remarkCitationLinks(targets: Map<string, string>) {
  return function linkCitations(node: MarkdownNode) {
    if (!node.children || node.type === "link" || node.type === "linkReference") return;
    node.children = node.children.flatMap<MarkdownNode>((child) => {
      if (child.type !== "text" || !child.value) {
        linkCitations(child);
        return child;
      }
      return child.value.split(/(\[S[1-9]\d*\])/g).filter(Boolean).map((value) => {
        const target = targets.get(value);
        const text = { type: "text", value };
        return target ? { type: "link", url: `#${target}`, children: [text] } : text;
      });
    });
  };
}

export function MessageAnswer({
  messageId,
  content,
  citations = [],
}: {
  messageId: string;
  content: string;
  citations?: Citation[];
}) {
  const [downloading, setDownloading] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState("");
  const targets = new Map(citations.map(({ id }) => [`[${id}]`, `source-${messageId}-${id}`]));
  const sourceIds = new Set(targets.values());

  async function download(citation: Citation) {
    setDownloading(citation.id);
    setDownloadError("");
    try {
      await downloadArtifact({ id: citation.file_id, filename: citation.filename });
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Could not download this file.";
      setDownloadError(detail);
    } finally {
      setDownloading(null);
    }
  }

  return (
    <>
      <div className="chat-prose">
        <Markdown
          remarkPlugins={citations.length ? [remarkGfm, [remarkCitationLinks, targets]] : [remarkGfm]}
          components={{
            a({ node: _node, href, children, ...props }) {
              const target = href?.startsWith("#") ? href.slice(1) : "";
              if (!sourceIds.has(target)) return <a href={href} {...props}>{children}</a>;
              return (
                <a
                  href={href}
                  aria-controls={target}
                  title="View source"
                  className="font-medium underline decoration-edge-focus underline-offset-2"
                  onClick={(event) => {
                    const source = document.getElementById(target);
                    if (!(source instanceof HTMLDetailsElement)) return;
                    event.preventDefault();
                    source.open = true;
                    source.querySelector("summary")?.focus();
                  }}
                >
                  {children}
                </a>
              );
            },
          }}
        >
          {content}
        </Markdown>
      </div>
      {citations.length > 0 && (
        <section aria-label="Sources" className="space-y-1.5">
          <p className="text-xs font-medium text-ink-secondary">Sources</p>
          {citations.map((citation) => (
            <details
              id={targets.get(`[${citation.id}]`)}
              key={citation.id}
              className="rounded-badge border border-edge bg-surface px-3 py-2"
            >
              <summary className="cursor-pointer text-sm text-ink [overflow-wrap:anywhere]">
                <span className="font-medium">[{citation.id}] {citation.filename}</span>
                <span className="text-ink-secondary"> · {citation.location}</span>
              </summary>
              <blockquote className="mt-2 border-l-2 border-edge pl-3 text-sm leading-relaxed whitespace-pre-wrap text-ink-secondary [overflow-wrap:anywhere]">
                {citation.excerpt}
              </blockquote>
              <button
                type="button"
                className="mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded-badge px-2 py-1 text-xs font-medium text-ink hover:bg-surface-subtle disabled:cursor-default"
                aria-label={`Download ${citation.filename}`}
                disabled={downloading !== null}
                onClick={() => void download(citation)}
              >
                {downloading === citation.id
                  ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  : <Download className="h-3.5 w-3.5" aria-hidden="true" />}
                Download original
              </button>
            </details>
          ))}
          {downloadError && <p role="alert" className="text-xs text-danger">{downloadError}</p>}
        </section>
      )}
    </>
  );
}
