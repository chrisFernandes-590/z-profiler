import { useState } from "react";
import {
  type ChatResponse,
  type Evidence,
  type Message,
} from "../lib/schemas/chat-schema";
import { useMutation } from "@tanstack/react-query";
import { sendChat } from "../lib/api";

export interface ChatMessage extends Message {
  id: string;
  evidence?: Evidence[];
  steps?: number;
}

interface SendVariables {
  question: string;
  history: Message[];
}

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const mutation = useMutation<ChatResponse, Error, SendVariables>({
    retry: false,
    mutationFn: ({ question, history }) => sendChat({ question, history }),
    onSuccess: (data) => {
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: data.answer,
          evidence: data.evidence,
          steps: data.steps,
        },
      ]);
    },
  });

  const submit = (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question || mutation.isPending) return;

    // Strip UI-only fields (id, evidence, steps) and cap at the last 10 messages
    // to match ChatRequestSchema.history (.max(10))
    const history: Message[] = messages
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));

    setMessages((prev) => [
      ...prev,
      {
        id: crypto.randomUUID(),
        role: "user",
        content: question,
      },
    ]);
    mutation.mutate({ question, history });
  };

  const reset = () => {
    setMessages([]);
    mutation.reset();
  };

  return {
    messages,
    submit,
    reset,
    isPending: mutation.isPending,
    error: mutation.error,
  };
}
