import { API_BASE } from "./api";

export async function apiFetch(path: string, init: RequestInit = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "same-origin",
    ...init,
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `WIS API error: ${response.status}`);
  }
  return response;
}

export async function uploadFile(file: File, sessionId: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("session_id", sessionId);
  const response = await fetch(`${API_BASE}/v1/uploads`, {
    method: "POST",
    credentials: "same-origin",
    body: form,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Upload failed: ${response.status}`);
  }
  return response.json();
}
