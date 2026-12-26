"use client";

import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { isReadOnlySession } from "@/lib/authSession";
import { getChatModels, modelChangeKey, type ChatModelOption } from "@/lib/chatModelsApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function normalizeChatModel(id: string, models?: ChatModelOption[]) {
  return models && !models.some((model) => model.id === id) ? "auto" : id;
}

export function useChatModels() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const generation = useAuthStore((s) => s.generation);
  const token = useAuthStore((s) => s.accessToken);
  const enabled = !isReadOnlySession(owner);
  const preferred = useTerminalStore((s) =>
    owner && s.preferredChatModelOwner === owner ? s.preferredChatModel : "auto"
  );
  const onModelChange = useTerminalStore((s) => s.setPreferredChatModel);
  const cache = useQueryClient();
  const query = useQuery({
    queryKey: ["chat-models", owner, generation],
    queryFn: ({ signal }) => getChatModels(token, signal),
    enabled,
    staleTime: 30_000,
    retry: false,
  });
  const models = enabled && !query.isPlaceholderData ? query.data?.models : undefined;
  const modelId = enabled ? normalizeChatModel(preferred, models) : "auto";
  useEffect(() => {
    if (models && modelId !== preferred && generation === useAuthStore.getState().generation) {
      onModelChange(modelId);
    }
  }, [models, generation, modelId, preferred, onModelChange]);

  useEffect(() => {
    if (!enabled) return;
    function refresh(event: StorageEvent) {
      if (event.key === modelChangeKey) void cache.invalidateQueries({ queryKey: ["chat-models"] });
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [cache, enabled]);

  return { modelId, modelOptions: models ?? [], onModelChange };
}
