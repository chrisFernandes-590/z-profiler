import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUp, Loader2 } from "lucide-react";

interface ChatComposerProps {
  onSubmit: (question: string) => void;
  isPending: boolean;
  placeholder?: string;
  autoFocus?: boolean;
}

export function ChatComposer({
  onSubmit,
  isPending,
  placeholder = "Ask anything about your portfolio or stocks...",
  autoFocus = false,
}: ChatComposerProps) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const trimmed = value.trim();
  const canSubmit = Boolean(trimmed) && !isPending;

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
