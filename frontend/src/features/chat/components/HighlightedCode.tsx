import hljs from "highlight.js/lib/common";
import "highlight.js/styles/github.css";

export default function HighlightedCode({ source, language }: { source: string; language: string }) {
  if (!hljs.getLanguage(language)) return <pre tabIndex={0} aria-label="Code"><code>{source}</code></pre>;
  // Highlight.js escapes the source and emits markup only for syntax tokens.
  const highlighted = hljs.highlight(source, { language, ignoreIllegals: true }).value;
  return (
    <pre tabIndex={0} aria-label="Code">
      <code className={`language-${language}`} dangerouslySetInnerHTML={{ __html: highlighted }} />
    </pre>
  );
}
