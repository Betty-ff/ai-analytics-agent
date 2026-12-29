import { ApiError, apiFetchRaw, apiRequest } from './client';
import type {
  ChatAskResponse,
  ChatMessage,
  ChatStreamCallbacks,
  ChatStreamDeltaEvent,
  ChatStreamErrorEvent,
  ChatStreamStageEvent,
  ConversationItem,
} from './types';

/** Raised when streaming cannot start (endpoint missing / proxy strips SSE) and fallback to /chat/ask is safe. */
export class StreamFallbackError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'StreamFallbackError';
  }
}

function parseSseBlock(rawBlock: string): { event: string; data: string } | null {
  const normalized = rawBlock.replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');
  let eventName = 'message';
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(':')) continue;
    if (line.startsWith('event:')) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) return null;
  return { event: eventName, data: dataLines.join('\n') };
}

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

  askStream: async (
    params: { question: string; datasetId?: string; conversationId?: string },
    callbacks: ChatStreamCallbacks = {},
    signal?: AbortSignal
  ): Promise<ChatAskResponse> => {
    let resp: Response;
    try {
      resp = await apiFetchRaw('/chat/ask/stream', {
        method: 'POST',
        headers: { Accept: 'text/event-stream' },
        body: JSON.stringify({
          question: params.question,
          dataset_id: params.datasetId,
          conversation_id: params.conversationId,
        }),
        signal,
      });
    } catch (err) {
      if (signal?.aborted) throw err;
      if (err instanceof ApiError) {
        if (err.status === 404 || err.status === 405 || err.status === 501) {
          throw new StreamFallbackError(err.detail);
        }
        throw err;
      }
      throw new StreamFallbackError(err instanceof Error ? err.message : '流式连接失败');
    }

    const contentType = (resp.headers.get('content-type') || '').toLowerCase();
    if (!contentType.includes('text/event-stream') || !resp.body) {
      throw new StreamFallbackError('服务端未返回 SSE 流，将自动回退普通请求');
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    const state: {
      finalResponse: ChatAskResponse | null;
      streamError: ChatStreamErrorEvent | null;
      sawEvent: boolean;
    } = {
      finalResponse: null,
      streamError: null,
      sawEvent: false,
    };

    const handleFrame = (frame: { event: string; data: string }) => {
      let parsed: unknown;
      try {
        parsed = JSON.parse(frame.data);
      } catch {
        return;
      }
      state.sawEvent = true;

      if (frame.event === 'stage') {
        callbacks.onStage?.(parsed as ChatStreamStageEvent);
      } else if (frame.event === 'delta') {
        callbacks.onDelta?.(parsed as ChatStreamDeltaEvent);
      } else if (frame.event === 'done') {
        state.finalResponse = parsed as ChatAskResponse;
        callbacks.onDone?.(state.finalResponse);
      } else if (frame.event === 'error') {
        state.streamError = parsed as ChatStreamErrorEvent;
        callbacks.onError?.(state.streamError);
      }
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replace(/\r\n/g, '\n');

        let sepIndex = buffer.indexOf('\n\n');
        while (sepIndex !== -1) {
          const rawBlock = buffer.slice(0, sepIndex);
          buffer = buffer.slice(sepIndex + 2);
          const frame = parseSseBlock(rawBlock);
          if (frame) handleFrame(frame);
          sepIndex = buffer.indexOf('\n\n');
        }
      }

      const tail = buffer + decoder.decode();
      if (tail.trim()) {
        const frame = parseSseBlock(tail);
        if (frame) handleFrame(frame);
      }
    } catch (err) {
      if (signal?.aborted) throw err;
      if (!state.sawEvent) {
        throw new StreamFallbackError(err instanceof Error ? err.message : '流式通道中断');
      }
      throw err;
    } finally {
      reader.releaseLock();
    }

    if (state.streamError) {
      throw new Error(state.streamError.message || '流式问数执行失败');
    }
    if (!state.finalResponse) {
      if (!state.sawEvent) {
        throw new StreamFallbackError('流式响应为空，将自动回退普通请求');
      }
      throw new Error('流式连接提前结束，未收到完整结果');
    }
    return state.finalResponse;
  },
};
