export type AnswerAttachment = {
  document_id: string;
  format: string;
  filename: string;
  size_bytes: number;
  download_url: string;
};

export type AnswerMetadata = {
  runId: string;
  collection: Record<string, any>;
  attachments: AnswerAttachment[];
};

const EMPTY: AnswerMetadata = { runId: "", collection: {}, attachments: [] };

function isRecord(value: unknown): value is Record<string, any> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

export function parseAnswerMetadata(markdown: string): AnswerMetadata {
  const matches = Array.from(markdown.matchAll(/<!--WIS_BRIEF:([A-Za-z0-9+/=]+)-->/g));
  const match = matches[matches.length - 1];
  if (!match) return EMPTY;
  try {
    const binary = atob(match[1]);
    const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
    const answer = JSON.parse(new TextDecoder().decode(bytes));
    const collection = isRecord(answer?.collection) ? answer.collection : {};
    const attachments = Array.isArray(collection.attachments)
      ? collection.attachments
          .filter((item: any) =>
            isRecord(item) &&
            typeof item.document_id === "string" &&
            typeof item.format === "string" &&
            typeof item.filename === "string",
          )
          .map((item: any) => ({
            document_id: item.document_id,
            format: item.format,
            filename: item.filename,
            size_bytes: Number(item.size_bytes) || 0,
            download_url: `/v1/documents/${encodeURIComponent(item.document_id)}`,
          }))
      : [];
    return {
      runId: typeof answer?.run_id === "string" ? answer.run_id : "",
      collection,
      attachments,
    };
  } catch {
    return EMPTY;
  }
}

export function stripAnswerMetadata(markdown: string): string {
  return markdown.replace(/<!--WIS_(?:BRIEF|PLAN):[\s\S]*?(?:-->|$)/g, "").trim();
}
