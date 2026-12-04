"use client";

import {
  MessagePrimitive,
  useAuiState,
  type TextMessagePartComponent,
} from "@assistant-ui/react";
import { useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { parseAnswerMetadata, stripAnswerMetadata } from "@/lib/answer-metadata";
import { AttachmentCard } from "./AttachmentCard";
import { BrowserControl } from "./BrowserControl";
import { InteractionCards } from "./InteractionCards";
import { SecureInputForm } from "./SecureInputForm";

const PlainAnswer: TextMessagePartComponent = ({ text }) => {
  const running = useAuiState((state) => state.message.status?.type === "running");
  const metadata = useMemo(() => parseAnswerMetadata(text), [text]);
  const response = useMemo(() => stripAnswerMetadata(text), [text]);
  const browserSession = metadata.collection.browser_session;
  const secureFields = metadata.collection.secure_fields;

  return (
    <div className="space-y-3">
      <div className="prose-wis">
        {response ? (
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{response}</ReactMarkdown>
        ) : running ? (
          <p className="text-sm text-[var(--wis-muted)]">Preparing response…</p>
        ) : null}
      </div>
      {browserSession ? (
        <BrowserControl
          sessionId={String(browserSession.session_id)}
          headless={Boolean(browserSession.headless)}
          liveViewUrl={browserSession.live_view_url}
        />
      ) : null}
      {Object.keys(metadata.collection).length ? (
        <InteractionCards answer={{ run_id: metadata.runId, collection: metadata.collection }} />
      ) : null}
      {secureFields ? <SecureInputForm runId={metadata.runId} fields={secureFields} /> : null}
      {metadata.attachments.length ? <AttachmentCard attachments={metadata.attachments} /> : null}
    </div>
  );
};

export function BriefMessage() {
  return (
    <MessagePrimitive.Root
      data-role="assistant"
      className="relative mb-4 animate-in fade-in slide-in-from-bottom-1 duration-200"
    >
      <MessagePrimitive.Parts components={{ Text: PlainAnswer, Reasoning: () => null }} />
      <MessagePrimitive.Error>
        <p className="mt-2 text-sm text-red-300">The response could not be completed. Try again.</p>
      </MessagePrimitive.Error>
    </MessagePrimitive.Root>
  );
}
