import { useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { ArrowUp, Loader2, Paperclip } from "lucide-react";

interface ChatComposerProps {
  onSubmit: (question: string) => void;
  isPending: boolean;
  isUploading?: boolean;
  onAttach?: (files: File[]) => void;
  children?: ReactNode;
  placeholder?: string;
  autoFocus?: boolean;
  inputRef?: RefObject<HTMLTextAreaElement | null>;
}

export function ChatComposer({
  onSubmit,
  isPending,
  isUploading = false,
  onAttach,
  children,
  placeholder = "Ask anything about your portfolio or stocks...",
  autoFocus = false,
  inputRef,
}: ChatComposerProps) {
  const [value, setValue] = useState("");
  const localInputRef = useRef<HTMLTextAreaElement | null>(null);
  const textareaRef = inputRef ?? localInputRef;
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const trimmed = value.trim();
  const canSubmit = Boolean(trimmed) && !isPending && !isUploading;

  const resizeTextarea = (el: HTMLTextAreaElement) => {
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  };

  const handleSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    if (!canSubmit) return;

    onSubmit(trimmed);
    setValue("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      onClick={() => textareaRef.current?.focus()}
      className="cursor-text rounded-composer border border-edge bg-surface px-4 pt-4 pb-3 shadow-composer transition-all focus-within:border-edge-focus focus-within:shadow-composer-focus sm:px-5"
    >
      {children}
      <textarea
        ref={textareaRef}
        rows={1}
        value={value}
        autoFocus={autoFocus}
        disabled={isPending}
        placeholder={placeholder}
        aria-label="Chat message"
        onChange={(e) => {
          setValue(e.target.value);
          resizeTextarea(e.target);
        }}
        onKeyDown={handleKeyDown}
        className="w-full resize-none overflow-y-auto bg-transparent text-base leading-relaxed text-ink placeholder:text-ink-muted focus:outline-none min-h-composer-min max-h-composer-max disabled:opacity-60"
      />

      <div className="flex items-center justify-end pt-2">
        {onAttach && (
          <div className="mr-auto flex min-w-0 items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              hidden
              multiple
              onChange={(event) => {
                const input = event.currentTarget;
                onAttach(Array.from(input.files ?? []));
                input.value = "";
              }}
            />
            <button
              type="button"
              aria-label="Attach files"
              title="Attach files"
              disabled={isPending || isUploading}
              onClick={(event) => {
                event.stopPropagation();
                fileInputRef.current?.click();
              }}
              className="flex h-submit shrink-0 cursor-pointer items-center gap-1.5 rounded-badge border border-edge px-2.5 text-xs font-medium text-ink-secondary hover:bg-surface-subtle hover:text-ink disabled:cursor-default disabled:opacity-50"
            >
              <Paperclip className="h-4 w-4" aria-hidden="true" />
              Attach
            </button>
            <span className="hidden text-xs text-ink-muted sm:inline">or drop files into chat</span>
          </div>
        )}
        <button
          type="submit"
          disabled={!canSubmit}
          aria-label="Send message"
          onClick={(e) => e.stopPropagation()}
          className={`flex h-submit w-submit items-center justify-center rounded-lg transition-colors ${
            canSubmit
              ? "cursor-pointer bg-action text-ink-on-action hover:bg-action-hover"
              : "cursor-not-allowed bg-action-disabled text-ink-on-disabled"
          }`}
        >
          {isPending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <ArrowUp className="h-4 w-4" strokeWidth={2.25} />
          )}
        </button>
      </div>
    </form>
  );
}
