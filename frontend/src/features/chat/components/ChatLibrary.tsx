import { useState, type FormEvent, type ReactNode } from "react";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { editMemory, forgetMemory, listChats, listMemories } from "../api/chat-memory";

const pageSize = 20;
const textButton = "cursor-pointer text-sm font-medium underline underline-offset-2 disabled:opacity-50";

function LibraryPanel({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section
      id={id}
      aria-label={title}
      className="absolute top-full right-3 z-20 mt-1 max-h-[min(32rem,calc(100dvh_-_6rem))] w-[min(24rem,calc(100vw_-_1.5rem))] space-y-3 overflow-y-auto rounded-panel border border-edge bg-surface p-3 shadow-composer sm:right-5 lg:top-24 lg:right-auto lg:left-full lg:ml-2"
    >
      <h2 className="px-1 text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function RecentChats({ ownerId, chatId, onOpen }: {
  ownerId: string;
  chatId?: string;
  onOpen: (chatId: string) => void;
}) {
  const query = useInfiniteQuery({
    queryKey: ["chats", ownerId],
    queryFn: ({ pageParam, signal }) => listChats(pageSize, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (page, _pages, offset) => page.length === pageSize ? offset + pageSize : undefined,
    gcTime: 0,
  });
  const chats = new Map(query.data?.pages.flat().map((chat) => [chat.id, chat]));
  return (
    <nav
      aria-label="Recent chats"
      className="max-h-[22dvh] w-full min-h-0 overflow-y-auto overscroll-y-contain pt-2 lg:mt-5 lg:max-h-none lg:flex-1"
    >
      <h2 className="px-2 pb-1.5 text-xs font-semibold text-ink-muted lg:px-3">Recents</h2>
      {query.isPending && <p role="status" className="text-sm text-ink-secondary">Loading chats…</p>}
      {query.isError && (
        <p role="alert" className="text-sm text-danger">
          {query.error.message}{" "}
          <button className={textButton} onClick={() => void query.refetch()}>Try again</button>
        </p>
      )}
      {query.isSuccess && chats.size === 0 && <p className="text-sm text-ink-secondary">No saved chats yet.</p>}
      <ul>
        {Array.from(chats.values(), (chat) => (
          <li key={chat.id}>
            <button
              type="button"
              aria-current={chat.id === chatId ? "true" : undefined}
              onClick={() => onOpen(chat.id)}
              title={chat.title}
              className="block w-full cursor-pointer truncate rounded-badge px-2 py-1.5 text-left text-sm text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-edge-focus aria-[current=true]:bg-surface-hover aria-[current=true]:font-medium aria-[current=true]:text-ink lg:px-3"
            >
              {chat.title}
            </button>
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <button type="button" className={`${textButton} mx-2 my-2 lg:mx-3`} disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {query.isFetchingNextPage ? "Loading…" : "More chats"}
        </button>
      )}
    </nav>
  );
}

export function MemoriesPanel({ id, ownerId, onOpenChat }: {
  id: string;
  ownerId: string;
  onOpenChat: (chatId: string) => void;
}) {
  const client = useQueryClient();
  const queryKey = ["memories", ownerId];
  const [edit, setEdit] = useState<{ id: string; content: string } | null>(null);
  const query = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam, signal }) => listMemories(pageSize, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (page, _pages, offset) => page.length === pageSize ? offset + pageSize : undefined,
    gcTime: 0,
  });
  const change = useMutation({
    mutationFn: ({ id, content }: { id: string; content?: string }) =>
      content === undefined ? forgetMemory(id) : editMemory(id, content),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey });
      setEdit(null);
    },
  });
  const memories = new Map(query.data?.pages.flat().map((memory) => [memory.id, memory]));

  function save(event: FormEvent) {
    event.preventDefault();
    if (!edit?.content.trim() || change.isPending) return;
    change.mutate({ id: edit.id, content: edit.content.trim() });
  }

  return (
    <LibraryPanel id={id} title="Saved memories">
      <p className="text-sm text-ink-secondary">
        To save a preference across chats, send <code>/remember</code> followed by what to keep.
      </p>
      {query.isPending && <p role="status" className="text-sm text-ink-secondary">Loading memories…</p>}
      {query.isError && (
        <p role="alert" className="text-sm text-danger">
          {query.error.message}{" "}
          <button className={textButton} onClick={() => void query.refetch()}>Try again</button>
        </p>
      )}
      {change.isError && <p role="alert" className="text-sm text-danger">{change.error.message}</p>}
      {query.isSuccess && memories.size === 0 && <p className="text-sm text-ink-secondary">No saved memories yet.</p>}
      <ul className="divide-y divide-edge">
        {Array.from(memories.values(), (memory) => (
          <li key={memory.id} className="space-y-2 px-1 py-2">
            {edit?.id === memory.id ? (
              <form onSubmit={save} className="space-y-2">
                <textarea
                  aria-label="Memory"
                  maxLength={500}
                  value={edit.content}
                  disabled={change.isPending}
                  onChange={(event) => setEdit({ ...edit, content: event.target.value })}
                  className="w-full rounded-badge border border-edge bg-canvas px-2 py-1 text-sm"
                />
                <div className="flex gap-3">
                  <button className={textButton} disabled={change.isPending || !edit.content.trim()}>Save</button>
                  <button type="button" className={textButton} disabled={change.isPending} onClick={() => {
                    change.reset();
                    setEdit(null);
                  }}>Cancel</button>
                </div>
              </form>
            ) : (
              <>
                <p className="text-sm [overflow-wrap:anywhere]">{memory.content}</p>
                <div className="flex flex-wrap gap-x-3 gap-y-1">
                  <button className={textButton} disabled={change.isPending} onClick={() => {
                    change.reset();
                    setEdit({ id: memory.id, content: memory.content });
                  }}>Edit</button>
                  <button className={textButton} disabled={change.isPending} onClick={() => {
                    if (window.confirm("Forget this memory? The original message stays in chat history.")) {
                      change.mutate({ id: memory.id });
                    }
                  }}>Forget</button>
                  <button className={textButton} onClick={() => onOpenChat(memory.source_chat_id)}>Original chat</button>
                </div>
              </>
            )}
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <button className={textButton} disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {query.isFetchingNextPage ? "Loading…" : "More memories"}
        </button>
      )}
    </LibraryPanel>
  );
}
