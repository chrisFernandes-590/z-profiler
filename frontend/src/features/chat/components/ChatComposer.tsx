import { useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { ArrowUp, Loader2, Paperclip } from "lucide-react";

interface ChatComposerProps {
  onSubmit: (question: string) => void;
  isPending: boolean;
  isUploading?: boolean;
  onAttach?: (files: File[]) => void;
  children?: ReactNode;
  placeholder?: string;
  autoFocus?: boolean;
}

export function ChatComposer({
  onSubmit,
  isPending,
  isUploading = false,
  onAttach,
  children,
  placeholder = "Ask anything about your portfolio or stocks...",
  autoFocus = false,
}: ChatComposerProps) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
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
      className="cursor-text rounded-composer border border-edge bg-surface px-5 pt-4 pb-3.5 shadow-composer transition-all focus-within:border-edge-focus focus-within:shadow-composer-focus"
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
          <>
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
              className="mr-auto flex h-submit w-submit cursor-pointer items-center justify-center rounded-full text-ink-secondary hover:bg-surface-subtle hover:text-ink disabled:cursor-default disabled:opacity-50"
            >
              <Paperclip className="h-4 w-4" aria-hidden="true" />
            </button>
          </>
        )}
        <button
          type="submit"
          disabled={!canSubmit}
          aria-label="Send message"
          onClick={(e) => e.stopPropagation()}
          className={`flex h-submit w-submit items-center justify-center rounded-full transition-colors ${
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
