import { useEffect, useRef } from "react";
import { MessageBubble } from "./MessageBubble";
import { StarterPrompts } from "./StarterPrompts";

export type UiMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  error?: string;
  sourceTitle?: string;
  sourceUrl?: string;
  sources?: { title: string; url?: string }[];
};

type Props = {
  messages: UiMessage[];
  sessionId?: string | null;
  onStarter: (prompt: string) => void;
  onCompose?: () => void;
  composeReady?: boolean;
  onRetry?: (messageId: string) => void;
  startersDisabled?: boolean;
};

export function MessageList({
  messages,
  sessionId,
  onStarter,
  onCompose,
  composeReady = false,
  onRetry,
  startersDisabled,
}: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="min-h-0 flex-1 overflow-hidden bg-transparent">
        <StarterPrompts
          onSelect={onStarter}
          onCompose={onCompose}
          disabled={startersDisabled}
          hideQuickLinks={composeReady}
        />
      </div>
    );
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-transparent">
      <div className="mx-auto max-w-3xl space-y-4 px-4 py-6">
        {messages.map((m) => (
          <MessageBubble
            key={m.id}
            role={m.role}
            content={m.content}
            streaming={m.streaming}
            error={m.error}
            sourceTitle={m.sourceTitle}
            sourceUrl={m.sourceUrl}
            sources={m.sources}
            sessionId={sessionId || undefined}
            onRetry={m.error && onRetry ? () => onRetry(m.id) : undefined}
          />
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
