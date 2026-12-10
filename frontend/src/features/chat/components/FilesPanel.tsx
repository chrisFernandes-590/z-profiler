import { useState } from "react";
import { useInfiniteQuery, useMutation, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { deleteArtifact, listArtifacts } from "../api/artifacts";
import { MAX_CHAT_ATTACHMENTS, type Artifact } from "../schemas/artifact-schema";
import { ArtifactList } from "./ArtifactList";

const pageSize = 20;

export function FilesPanel({
  id, ownerId, pendingFiles, attachmentsBusy, onFileAttached, onFileDeleted,
}: {
  id: string;
  ownerId: string;
  pendingFiles: Artifact[];
  attachmentsBusy: boolean;
  onFileAttached: (file: Artifact) => void;
  onFileDeleted: (id: string) => void;
}) {
  const queryClient = useQueryClient();
  const queryKey = ["files", ownerId];
  const [deleteNotice, setDeleteNotice] = useState("");
  const query = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam, signal }) => listArtifacts(pageSize, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _pages, offset) =>
      lastPage.length === pageSize ? offset + pageSize : undefined,
    gcTime: 0,
  });
  const deletion = useMutation({
    mutationFn: (file: Artifact) => deleteArtifact(file.id),
    onSuccess: (cleanupPending, file) => {
      onFileDeleted(file.id);
      queryClient.setQueryData<InfiniteData<Artifact[], number>>(queryKey, (data) => data && ({
        ...data,
        pages: data.pages.map((page) => page.filter((entry) => entry.id !== file.id)),
      }));
      queryClient.removeQueries({ queryKey: ["artifact-index-status", file.id], exact: true });
      queryClient.removeQueries({ queryKey: ["artifact-thumbnail", file.id], exact: true });
      void queryClient.invalidateQueries({ queryKey });
      setDeleteNotice(cleanupPending
        ? `Removed ${file.filename} from chats and search. Storage cleanup is pending.`
        : `Deleted ${file.filename}.`);
    },
  });
  const files = Array.from(
    new Map(query.data?.pages.flatMap((page) => page.map((file) => [file.id, file]))).values(),
  );
  const attachmentLimitReached = pendingFiles.length >= MAX_CHAT_ATTACHMENTS;
  const loadMore = () => void query.fetchNextPage();
  const confirmDelete = (file: Artifact) => {
    if (deletion.isPending || !window.confirm(
      `Delete “${file.filename}”? This permanently removes the file from all chats and document search.`,
    )) return;
    setDeleteNotice("");
    deletion.mutate(file);
  };

  return (
    <section
      id={id}
      aria-label="Saved files"
      className="absolute top-full right-3 z-20 mt-1 max-h-[min(32rem,calc(100dvh_-_6rem))] w-[min(24rem,calc(100vw_-_1.5rem))] space-y-3 overflow-y-auto rounded-panel border border-edge bg-surface p-3 shadow-composer sm:right-5 lg:top-24 lg:right-auto lg:left-full lg:ml-2"
    >
      <h2 className="px-1 py-0.5 text-sm font-semibold">Saved files</h2>
      {query.isPending && <p role="status" className="text-sm text-ink-secondary">Loading files…</p>}
      {query.isError && (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-danger">
            {query.isFetchNextPageError ? "Could not load more files." : query.error.message}
          </p>
          {!query.isFetchNextPageError && (
            <button type="button" className="cursor-pointer text-sm font-medium text-ink underline" onClick={() => void query.refetch()}>
              Try again
            </button>
          )}
        </div>
      )}
      {!query.isPending && !query.isError && files.length === 0 && (
        <p className="text-sm text-ink-secondary">No saved files yet.</p>
      )}
      {attachmentLimitReached && files.length > 0 && (
        <p role="status" className="text-xs text-ink-secondary">
          Remove an attachment to add another. Each message supports up to {MAX_CHAT_ATTACHMENTS} files.
        </p>
      )}
      <ArtifactList
        files={files}
        attachAction={{
          onAttach: onFileAttached,
          attachedIds: new Set(pendingFiles.map((file) => file.id)),
          disabled: attachmentsBusy || attachmentLimitReached,
        }}
        onDelete={confirmDelete}
        deletingId={deletion.isPending ? deletion.variables.id : undefined}
      />
      {deletion.isPending && <p role="status" className="text-sm text-ink-secondary">Deleting {deletion.variables.filename}…</p>}
      {deletion.isError && <p role="alert" className="text-sm text-danger">{deletion.error.message}</p>}
      {deleteNotice && <p role="status" className="text-sm text-ink-secondary">{deleteNotice}</p>}
      {query.hasNextPage && (
        <button
          type="button"
          className="w-full cursor-pointer rounded-badge px-3 py-2 text-sm font-medium text-ink hover:bg-surface-subtle disabled:cursor-default"
          disabled={query.isFetchingNextPage}
          onClick={loadMore}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      )}
    </section>
  );
}
