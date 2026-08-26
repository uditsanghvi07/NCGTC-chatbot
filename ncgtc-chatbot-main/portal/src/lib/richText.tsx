import type { ReactNode } from "react";

const URL_RE = /(https?:\/\/[^\s<>"'）】]+)/g;

function tidyUrl(raw: string): string {
  return raw
    .replace(/[),.;]+$/, "")
    .replace(/:\/\/(?:www\.)?ncgtc\.in\/+/gi, "://www.ncgtc.in/")
    .replace(/([^:]\/)\/+/g, "$1");
}

export function renderTextWithLinks(text: string, isUser = false): ReactNode {
  const parts = text.split(URL_RE);
  return parts.map((part, i) => {
    if (!/^https?:\/\//i.test(part)) {
      return <span key={i}>{part}</span>;
    }
    const href = tidyUrl(part);
    return (
      <a
        key={i}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className={[
          "break-all font-bold underline underline-offset-2",
          isUser
            ? "text-white decoration-white/90 hover:text-[#ffe7b0]"
            : "text-mid hover:text-deep",
        ].join(" ")}
      >
        {href}
      </a>
    );
  });
}
