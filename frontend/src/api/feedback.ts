import { apiRequest } from './client';
import type {
  AdminFeedbackItem,
  MessageFeedbackItem,
  ResolveFeedbackPayload,
  SubmitFeedbackPayload,
} from './types';

export interface AdminFeedbackFilters {
  status?: 'pending' | 'resolved' | 'all';
  rating?: 'down' | 'up' | 'all';
  schema_pack?: string;
  limit?: number;
}

export const feedbackApi = {
  submit: (messageId: string, payload: SubmitFeedbackPayload) =>
    apiRequest<{ feedback: MessageFeedbackItem }>(
      `/chat/messages/${encodeURIComponent(messageId)}/feedback`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  getForConversation: (conversationId: string) =>
    apiRequest<{ feedback_by_message: Record<string, MessageFeedbackItem> }>(
      `/conversations/${encodeURIComponent(conversationId)}/feedback`
    ),

  adminList: (filters: AdminFeedbackFilters = {}) => {
    const qs = new URLSearchParams();
    if (filters.status && filters.status !== 'all') qs.set('status', filters.status);
    if (filters.rating && filters.rating !== 'all') qs.set('rating', filters.rating);
    if (filters.schema_pack && filters.schema_pack !== 'all') {
      qs.set('schema_pack', filters.schema_pack);
    }
    if (filters.limit) qs.set('limit', String(filters.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest<{ feedback: AdminFeedbackItem[] }>(`/admin/feedback${suffix}`);
  },

  adminResolve: (feedbackId: string, payload: ResolveFeedbackPayload) =>
    apiRequest<{ feedback: MessageFeedbackItem; verified_query: Record<string, unknown> | null }>(
      `/admin/feedback/${encodeURIComponent(feedbackId)}/resolve`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
};
