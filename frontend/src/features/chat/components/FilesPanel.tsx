import { useInfiniteQuery } from "@tanstack/react-query";
import { listArtifacts } from "../api/artifacts";
import { ArtifactList } from "./ArtifactList";

const pageSize = 20;

export function FilesPanel({ id, ownerId }: { id: string; ownerId: string }) {
  const query = useInfiniteQuery({
    queryKey: ["files", ownerId],
    queryFn: ({ pageParam, signal }) => listArtifacts(pageSize, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _pages, offset) =>
      lastPage.length === pageSize ? offset + pageSize : undefined,
    gcTime: 0,
  });
  const files = Array.from(
    new Map(query.data?.pages.flatMap((page) => page.map((file) => [file.id, file]))).values(),
  );
  const loadMore = () => void query.fetchNextPage();

  return (
    <section
      id={id}
      aria-label="Saved files"
      className="absolute top-full right-4 z-20 mt-1 max-h-[min(32rem,calc(100dvh_-_5rem))] w-[min(22rem,calc(100vw_-_2rem))] space-y-3 overflow-y-auto rounded-panel border border-edge bg-surface p-3 shadow-composer sm:right-6"
    >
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
      <ArtifactList files={files} />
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
