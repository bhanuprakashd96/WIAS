"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { BrowserControl } from "@/components/wis/BrowserControl";
import { InteractionCards } from "@/components/wis/InteractionCards";
import { SecureInputForm } from "@/components/wis/SecureInputForm";
import { AttachmentCard, DocumentDownloadMenu } from "@/components/wis/AttachmentCard";

const answer = {
  run_id: "run_ui",
  collection: {
    action_card: {
      id: "card_ui",
      action_type: "seat_hold",
      line_items: [{ description: "2 tickets", seats: ["A1", "A2"] }],
      total: "500",
      currency: "INR",
      status: "pending",
    },
    clarification: { message: "Which city?" },
    execution: { id: "exec_ui", state: "effect_unknown" },
  },
};

function UiFixture() {
  const params = useSearchParams();
  const headless = params.get("headless") === "true";
  const showAttachments = params.get("attachments") === "1";
  return (
    <main className="mx-auto max-w-3xl space-y-6 p-8">
      <h1 className="text-xl font-semibold">Browser control fixture</h1>
      <div className="flex items-center gap-2">
        <DocumentDownloadMenu runId="run_1" />
        {showAttachments ? (
          <AttachmentCard
            attachments={[
              {
                document_id: "doc_1",
                format: "pdf",
                filename: "report.pdf",
                size_bytes: 2048,
                download_url: "/v1/documents/doc_1",
              },
            ]}
          />
        ) : null}
      </div>
      <BrowserControl sessionId="bsess_ui" headless={headless} />
      <InteractionCards answer={answer} />
      <SecureInputForm
        runId="run_ui"
        fields={[
          { name: "name", label: "Name" },
          { name: "phone", label: "Phone" },
        ]}
      />
    </main>
  );
}

export default function DevUiPage() {
  return (
    <Suspense fallback={null}>
      <UiFixture />
    </Suspense>
  );
}
