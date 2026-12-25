// Panggilan API khusus halaman pemilik (/api/owner/...). Semuanya dijaga Cloudflare Access
// di depan, dan backend memeriksa ulang login-nya.

import { OWNER_NETWORK_MESSAGE as NET, request, sendJson } from "./api";
import type {
  DemoLimits,
  ModelStatus,
  Overview,
  PromptsResponse,
  PromptVersion,
  Trace,
} from "./types";

export const ownerApi = {
  me: () => request<{ email: string }>("/api/owner/me", undefined, NET),
  overview: () => request<Overview>("/api/owner/overview", undefined, NET),

  saveLimits: (limits: DemoLimits) =>
    sendJson<DemoLimits>("PUT", "/api/owner/settings/demo-limits", limits, NET),
  resetLimits: () => sendJson<DemoLimits>("DELETE", "/api/owner/settings/demo-limits", undefined, NET),

  saveModelOrder: (models: { id: string; enabled: boolean }[]) =>
    sendJson<ModelStatus[]>("PUT", "/api/owner/settings/model-order", { models }, NET),

  prompts: () => request<PromptsResponse>("/api/owner/prompts", undefined, NET),
  createPrompt: (content: string, activate: boolean) =>
    sendJson<PromptVersion>("POST", "/api/owner/prompts", { content, activate }, NET),
  activatePrompt: (id: number) =>
    sendJson<PromptVersion>("POST", `/api/owner/prompts/${id}/activate`, undefined, NET),
  resetPrompt: () => sendJson<void>("POST", "/api/owner/prompts/deactivate", undefined, NET),

  traces: (limit = 30) => request<Trace[]>(`/api/owner/traces?limit=${limit}`, undefined, NET),
};
