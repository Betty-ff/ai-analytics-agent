import { apiRequest } from './client';
import type { ChatAskResponse, ChatMessage, ConversationItem } from './types';

export const chatApi = {
  listConversations: () => apiRequest<{ conversations: ConversationItem[] }>('/conversations'),

  createConversation: (datasetId?: string, title = '新对话', reuseEmpty = true) =>
    apiRequest<{ conversation: ConversationItem }>('/conversations', {
      method: 'POST',
      body: JSON.stringify({ title, dataset_id: datasetId, reuse_empty: reuseEmpty }),
    }),

  renameConversation: (conversationId: string, title: string) =>
    apiRequest<{ ok: boolean }>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),

  deleteConversation: (conversationId: string) =>
    apiRequest<{ ok: boolean }>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'DELETE',
    }),

  getMessages: (conversationId: string) =>
    apiRequest<{ messages: ChatMessage[] }>(
      `/conversations/${encodeURIComponent(conversationId)}/messages`
    ),

  ask: (question: string, datasetId?: string, conversationId?: string) =>
    apiRequest<ChatAskResponse>('/chat/ask', {
      method: 'POST',
      body: JSON.stringify({
        question,
        dataset_id: datasetId,
        conversation_id: conversationId,
      }),
    }),
};
