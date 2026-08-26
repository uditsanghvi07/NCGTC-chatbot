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
};

type Props = {
  messages: UiMessage[];
  sessionId?: string | null;
  onStarter: (prompt: string) => void;
  onRetry?: (messageId: string) => void;
  startersDisabled?: boolean;
};

export function MessageList({ messages, sessionId, onStarter, onRetry, startersDisabled }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="min-h-0 flex-1 overflow-y-auto bg-transparent">
        <StarterPrompts onSelect={onStarter} disabled={startersDisabled} />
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
            sessionId={sessionId || undefined}
            onRetry={m.error && onRetry ? () => onRetry(m.id) : undefined}
          />
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
