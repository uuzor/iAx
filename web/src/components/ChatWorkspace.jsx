import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Activity, ArrowUpRight, Bot, CircleHelp, Sparkles } from "lucide-react";
import { AIAgentActivity } from "@/components/ui/ai-agent-activity";
import {
  Chat,
  ChatHeader,
  ChatMessages,
} from "@/components/ui/chat";
import { PromptInput } from "@/components/ui/prompt-input";
import { api } from "@/api";

function messageFromApi(message, index) {
  return {
    id: `${message.created_at || "message"}-${index}`,
    role: message.role === "user" ? "user" : "assistant",
    content: message.content,
    timestamp: message.created_at,
    status: "sent",
  };
}

function toolActivity(event, index) {
  const tool = event.name || "Agent tool";
  const type = /search/i.test(tool)
    ? "searching"
    : /read|fetch/i.test(tool)
      ? "reading"
      : /write|publish|report/i.test(tool)
        ? "writing"
        : "tool_execution";
  return {
    id: `tool-${Date.now()}-${index}`,
    type,
    title: tool.replaceAll("_", " "),
    description: event.status || "Tool started",
    status: "running",
  };
}

export function ChatWorkspace({
  apiKey,
  chats,
  activeChatId,
  onSelectChat,
  onChatCreated,
  bots,
  selectedBotId,
  onBotChange,
}) {
  const [messages, setMessages] = useState([]);
  const [messagesChatId, setMessagesChatId] = useState(null);
  const [activityState, setActivityState] = useState({ chatId: null, items: [] });
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const controllerRef = useRef(null);
  const activeChat = chats.find((chat) => chat.id === activeChatId);
  const activities = activityState.chatId === activeChatId ? activityState.items : [];
  const loading = Boolean(activeChatId && messagesChatId !== activeChatId);

  useEffect(() => {
    if (!activeChatId) return undefined;

    const controller = new AbortController();
    api.getChat(apiKey, activeChatId, { signal: controller.signal })
      .then((result) => {
        setMessages((result.messages || [])
          .filter((message) => message.role === "user" || message.role === "assistant")
          .map(messageFromApi));
        setMessagesChatId(activeChatId);
        setError("");
        if (result.bot_id) onBotChange(result.bot_id);
      })
      .catch((cause) => {
        if (cause.name !== "AbortError") {
          setMessages([]);
          setMessagesChatId(activeChatId);
          setError(cause.message);
        }
      });

    return () => controller.abort();
  }, [apiKey, activeChatId, onBotChange]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const threads = useMemo(() => chats.map((chat) => ({
    id: chat.id,
    title: chat.first_message || "New conversation",
    timestamp: chat.created_at || "",
  })), [chats]);

  const updateActivityStatuses = useCallback((status) => {
    setActivityState((current) => ({
      ...current,
      items: current.items.map((activity, index) => ({
        ...activity,
        status: status === "success" || status === "error"
          ? status
          : index === current.items.length - 1 ? "running" : activity.status,
      })),
    }));
  }, []);

  const sendMessage = useCallback(async (content) => {
    const text = content.trim();
    if (!text || sending) return;

    setError("");
    setSending(true);
    setActivityState({ chatId: activeChatId, items: [] });
    setMessagesChatId(activeChatId);
    const userMessage = {
      id: `local-user-${Date.now()}`,
      role: "user",
      content: text,
      status: "sent",
    };
    const assistantId = `local-assistant-${Date.now()}`;
    setMessages((current) => [
      ...(activeChatId ? current : []),
      userMessage,
      { id: assistantId, role: "assistant", content: "", status: "streaming" },
    ]);

    const controller = new AbortController();
    controllerRef.current = controller;
    let chatId = activeChatId;
    let createdChat = false;
    try {
      if (!chatId) {
        const created = await api.createChat(apiKey, selectedBotId);
        chatId = created.chat_id;
        createdChat = true;
        onChatCreated(chatId, text);
      }

      await api.streamChat(apiKey, chatId, text, (event) => {
        if (event.type === "token") {
          setMessages((current) => current.map((message) =>
            message.id === assistantId
              ? { ...message, content: message.content + event.text }
              : message,
          ));
        } else if (event.type === "tool") {
          setActivityState((current) => ({
            ...current,
            items: [...current.items, toolActivity(event, current.items.length)],
          }));
        } else if (event.type === "done") {
          setMessages((current) => current.map((message) =>
            message.id === assistantId
              ? { ...message, content: event.reply || message.content, status: "sent" }
              : message,
          ));
          updateActivityStatuses("success");
        }
      }, controller.signal);
    } catch (cause) {
      setMessages((current) => current.filter((message) =>
        message.id !== assistantId || message.content,
      ));
      updateActivityStatuses("error");
      setError(cause.name === "AbortError" ? "The response stream was interrupted." : cause.message);
    } finally {
      if (controllerRef.current === controller) controllerRef.current = null;
      setSending(false);
      if (createdChat && !controller.signal.aborted) {
        setMessagesChatId(chatId);
        setActivityState((current) => ({ ...current, chatId }));
        onSelectChat(chatId);
      }
    }
  }, [activeChatId, apiKey, onChatCreated, onSelectChat, selectedBotId, sending, updateActivityStatuses]);

  const chatMessages = useMemo(() => (messagesChatId === activeChatId ? messages : []).map((message) => ({
    ...message,
    author: message.role === "assistant" ? "Lussh" : "You",
  })), [activeChatId, messages, messagesChatId]);

  return (
    <div className="chat-workspace">
      <section className="chat-main">
        <Chat
          className="lussh-chat"
          messages={chatMessages}
          onSendMessage={sendMessage}
          isGenerating={sending}
          threads={threads}
          activeThreadId={activeChatId}
          onSelectThread={onSelectChat}
          onNewChat={() => onSelectChat(null)}
        >
          <div className="chat-column">
            <ChatHeader
              title={activeChat?.first_message || "Lussh workspace"}
              subtitle={activeChat ? "A private conversation with your agent" : "A workspace for ideas, agents, and the work between"}
              className="lussh-chat-header"
            />
            {loading ? (
              <div className="chat-loading">Loading conversation…</div>
            ) : (
              <ChatMessages
                className="lussh-chat-messages"
                emptyPlaceholder={
                  <div className="welcome-panel">
                    <div className="welcome-mark"><Sparkles size={19} /></div>
                    <p className="eyebrow">THE LUSSH WORKSPACE</p>
                    <h2>What would you like to work on?</h2>
                    <p className="welcome-copy">
                      Start a conversation, ask for research, or delegate a task. Your agent can use the tools enabled for this workspace.
                    </p>
                    <div className="suggestion-row">
                      <button type="button" onClick={() => sendMessage("Research the latest developments in my field and summarize the most useful sources.")}>
                        <Activity size={15} /> Research a topic
                      </button>
                      <button type="button" onClick={() => sendMessage("Help me break down a complex task into clear next steps.")}>
                        <CircleHelp size={15} /> Plan a task
                      </button>
                      <button type="button" onClick={() => sendMessage("What can you do in this workspace?")}>
                        <Bot size={15} /> Meet your agent
                      </button>
                    </div>
                  </div>
                }
              />
            )}
            {error && <div className="inline-error" role="alert">{error}</div>}
            <div className="composer-wrap">
              <div className="composer-topline">
                <label htmlFor="active-agent">Agent</label>
                <select
                  id="active-agent"
                  value={selectedBotId}
                  onChange={(event) => onBotChange(event.target.value)}
                  disabled={sending}
                >
                  {bots.map((bot) => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
                </select>
                <span className="composer-note">Model and provider are selected by your agent configuration</span>
              </div>
              <PromptInput
                onSend={({ text }) => sendMessage(text)}
                models={[]}
                disabled={sending}
                allowAttachments={false}
                placeholder="Message your agent…"
                hint="Enter to send · Shift + Enter for a new line"
                className="lussh-prompt"
              />
            </div>
          </div>
        </Chat>
      </section>

      <aside className="activity-panel">
        <div className="panel-heading">
          <div>
            <p className="eyebrow">LIVE TRACE</p>
            <h2>Agent activity</h2>
          </div>
          {sending && <span className="live-indicator"><i /> Working</span>}
        </div>
        <AIAgentActivity
          activities={activities}
          isRunning={sending}
          title="Tool activity"
          agentName={bots.find((bot) => bot.id === selectedBotId)?.name || "Lussh"}
          className="lussh-activity"
        />
        {activities.length === 0 && !sending && (
          <div className="activity-empty">
            <div className="empty-icon"><Activity size={17} /></div>
            <p>Tool calls will appear here as your agent works.</p>
            <span>Only actual activity is shown; internal reasoning stays private.</span>
          </div>
        )}
        {activities.length > 0 && (
          <div className="activity-footnote">
            <ArrowUpRight size={14} /> Activity is tied to this conversation.
          </div>
        )}
      </aside>
    </div>
  );
}
