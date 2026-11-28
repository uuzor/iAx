import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bot,
  Boxes,
  CircleHelp,
  Command,
  LogOut,
  Menu,
  MessageSquareText,
  Plus,
  Sparkles,
  Waypoints,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { api } from "@/api";
import "./App.css";

const SESSION_KEY = "pas.workspace.session";
const ChatWorkspace = lazy(() => import("@/components/ChatWorkspace").then((module) => ({ default: module.ChatWorkspace })));
const TasksWorkspace = lazy(() => import("@/components/TasksWorkspace").then((module) => ({ default: module.TasksWorkspace })));
const AgentsWorkspace = lazy(() => import("@/components/AgentsWorkspace").then((module) => ({ default: module.AgentsWorkspace })));
const UsageWorkspace = lazy(() => import("@/components/UsageWorkspace").then((module) => ({ default: module.UsageWorkspace })));
const NAV_ITEMS = [
  { id: "chat", label: "Workspace", icon: MessageSquareText },
  { id: "tasks", label: "Tasks", icon: Waypoints },
  { id: "agents", label: "Agents", icon: Bot },
  { id: "usage", label: "Usage", icon: Activity },
];

async function fetchWorkspaceData(apiKey) {
  const [chatResult, botResult, usageResult] = await Promise.all([
    api.getChats(apiKey),
    api.getBots(apiKey),
    api.getUsage(apiKey),
  ]);
  return {
    chats: chatResult.chats || [],
    bots: (botResult.bots || []).map((bot) =>
      bot.id === "default" ? { ...bot, name: "Lussh" } : bot,
    ),
    usage: usageResult,
  };
}

function readSession() {
  try {
    const stored = localStorage.getItem(SESSION_KEY);
    if (!stored) return null;
    const session = JSON.parse(stored);
    if (session.user_id === "PAS account") session.user_id = "Lussh account";
    return session;
  } catch {
    return null;
  }
}

function ConnectScreen({ onConnected }) {
  const [mode, setMode] = useState("signup");
  const [userId, setUserId] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState("");

  const demoAgents = [
    { name: "Scout", title: "Finding useful sources", state: "searching", initials: "S" },
    { name: "Analyst", title: "Connecting key ideas", state: "thinking", initials: "A" },
    { name: "Writer", title: "Shaping a clear brief", state: "writing", initials: "W" },
  ];

  const submit = async (event) => {
    event.preventDefault();
    if (connecting) return;
    setConnecting(true);
    setError("");
    try {
      if (mode === "signup") {
        const account = await api.signup(userId.trim());
        onConnected(account);
      } else {
        const key = apiKey.trim();
        const verified = await api.verifyKey(key);
        onConnected({ api_key: key, user_id: userId.trim() || verified.user_id || "Lussh account" });
      }
    } catch (cause) {
      setError(cause.message);
    } finally {
      setConnecting(false);
    }
  };

  return (
    <main className="connect-screen">
      <header className="connect-brand">
        <div className="brand-mark"><Sparkles size={18} /></div>
        <strong>Lussh</strong>
        <span className="brand-divider" />
        <span>Your personal AI workspace</span>
      </header>
      <div className="connect-layout">
        <section className="connect-story">
          <span className="story-pill"><i /> BUILT FOR YOUR NEXT BIG THING</span>
          <h1>Make space for<br /><em>work that moves.</em></h1>
          <p>Bring your ideas, your tools, and a capable team of AI agents into one clear workspace. You set the direction; Lussh helps carry it forward.</p>
          <div className="sample-workspace">
            <div className="sample-heading">
              <div className="sample-project-icon"><Waypoints size={16} /></div>
              <div className="sample-project-copy"><strong>Market landscape brief</strong><span>TEAM PREVIEW · JUST NOW</span></div>
              <span className="sample-live"><i /> AT WORK</span>
            </div>
            <div className="sample-progress-heading"><span>RESEARCH SPRINT</span><span>2 OF 4 STEPS</span></div>
            <div className="sample-progress"><i /></div>
            <div className="sample-agent-list">
              {demoAgents.map((agent) => (
                <div className="sample-agent-row" key={agent.name}>
                  <div className={`sample-agent-avatar ${agent.state}`}>{agent.initials}</div>
                  <div className="sample-agent-info"><strong>{agent.name}</strong><span>{agent.title}</span></div>
                  <span className={`sample-agent-state ${agent.state}`}><i /> {agent.state}</span>
                </div>
              ))}
            </div>
            <div className="sample-preview-footer"><span>Illustrative workspace preview</span><span><Boxes size={12} /> Your team, your direction</span></div>
          </div>
          <div className="story-features">
            <div><MessageSquareText size={16} /><span>Think out loud</span></div>
            <div><Waypoints size={16} /><span>Hand off the work</span></div>
            <div><Boxes size={16} /><span>Keep every result close</span></div>
          </div>
          <div className="story-footnote"><span className="story-line" /> A little more room to do your best work.</div>
        </section>
        <section className="connect-card">
          <div className="connect-card-top"><div className="connect-card-icon"><Command size={17} /></div><span className="status-soft"><i /> PRIVATE BY DESIGN</span></div>
          <p className="eyebrow">{mode === "signup" ? "YOUR LUSSH ACCOUNT" : "GOOD TO SEE YOU"}</p>
          <h2>{mode === "signup" ? "Start with a clean slate." : "Welcome back."}</h2>
          <p className="connect-card-copy">
            {mode === "signup"
              ? "Set up your workspace and bring your next idea to the team."
              : "Connect with the access key you received when your Lussh workspace was created."}
          </p>
          <div className="connect-tabs" role="tablist" aria-label="Workspace access">
            <button type="button" className={mode === "signup" ? "active" : ""} onClick={() => { setMode("signup"); setError(""); }}>New workspace</button>
            <button type="button" className={mode === "key" ? "active" : ""} onClick={() => { setMode("key"); setError(""); }}>Sign in</button>
          </div>
          <form onSubmit={submit} className="connect-form">
            <label className="field-label">
              {mode === "signup" ? "Choose a workspace ID (optional)" : "Your name (optional)"}
              <input value={userId} onChange={(event) => setUserId(event.target.value)} placeholder={mode === "signup" ? "e.g. alex-studio" : "How should we address you?"} autoComplete="username" />
            </label>
            {mode === "key" && (
              <label className="field-label">Lussh access key
                <input type="password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder="Paste your API key" autoComplete="current-password" required />
              </label>
            )}
            {error && <div className="inline-error" role="alert">{error}</div>}
            <Button type="submit" fullWidth isLoading={connecting} leftIcon={!connecting && <Sparkles size={16} />}>
              {mode === "signup" ? "Create my Lussh workspace" : "Continue to Lussh"}
            </Button>
          </form>
          <div className="connect-note"><CircleHelp size={14} /><span>Your access key stays in this browser so you can pick up where you left off. Disconnect at any time.</span></div>
          <div className="connect-card-bottom"><span>Lussh workspace</span><span>Made for momentum <i>✳</i></span></div>
        </section>
      </div>
    </main>
  );
}

export default function App() {
  const [account, setAccount] = useState(readSession);
  const [page, setPage] = useState("chat");
  const [chats, setChats] = useState([]);
  const [bots, setBots] = useState([]);
  const [usage, setUsage] = useState(null);
  const [activeChatId, setActiveChatId] = useState(null);
  const [selectedBotId, setSelectedBotId] = useState("default");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const apiKey = account?.api_key;

  const refreshData = useCallback(async () => {
    if (!apiKey) return;
    setLoading(true);
    setLoadError("");
    try {
      const data = await fetchWorkspaceData(apiKey);
      setChats(data.chats);
      setBots(data.bots);
      setUsage(data.usage);
    } catch (cause) {
      setLoadError(cause.message);
    } finally {
      setLoading(false);
    }
  }, [apiKey]);

  useEffect(() => {
    if (!apiKey) return undefined;
    let active = true;
    fetchWorkspaceData(apiKey)
      .then((data) => {
        if (!active) return;
        setChats(data.chats);
        setBots(data.bots);
        setUsage(data.usage);
      })
      .catch((cause) => {
        if (active) setLoadError(cause.message);
      });
    return () => { active = false; };
  }, [apiKey]);

  const connect = (details) => {
    const next = {
      api_key: details.api_key,
      user_id: details.user_id || "Lussh account",
      sprite_name: details.sprite_name || "",
      sprite_url: details.sprite_url || "",
    };
    localStorage.setItem(SESSION_KEY, JSON.stringify(next));
    setAccount(next);
  };

  const disconnect = () => {
    localStorage.removeItem(SESSION_KEY);
    setAccount(null);
    setChats([]);
    setBots([]);
    setUsage(null);
    setActiveChatId(null);
    setPage("chat");
  };

  const selectChat = (chatId) => {
    setActiveChatId(chatId);
    setPage("chat");
    setSidebarOpen(false);
  };

  const addChatToList = useCallback((chatId, firstMessage) => {
    setChats((current) => [
      { id: chatId, first_message: firstMessage, created_at: new Date().toISOString() },
      ...current.filter((chat) => chat.id !== chatId),
    ].slice(0, 20));
  }, []);

  if (!account?.api_key) return <ConnectScreen onConnected={connect} />;

  const currentPage = NAV_ITEMS.find((item) => item.id === page);
  const pageTitle = currentPage?.label || "Workspace";
  const tasks = usage?.by_job || [];
  const activeBotId = bots.some((bot) => bot.id === selectedBotId)
    ? selectedBotId
    : bots.some((bot) => bot.id === "default") ? "default" : bots[0]?.id || "default";

  return (
    <div className={`app-shell ${sidebarOpen ? "sidebar-open" : ""}`}>
      {sidebarOpen && <button className="sidebar-backdrop" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark"><Sparkles size={17} /></div>
          <div><strong>Lussh</strong><span>Agent workspace</span></div>
          <button type="button" className="mobile-close icon-button" aria-label="Close navigation" onClick={() => setSidebarOpen(false)}>×</button>
        </div>
        <button type="button" className="new-chat-button" onClick={() => selectChat(null)}><Plus size={16} /> New conversation <kbd>⌘ K</kbd></button>
        <nav className="main-nav" aria-label="Main navigation">
          <p className="nav-caption">WORKSPACE</p>
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button type="button" key={id} className={`nav-item ${page === id ? "active" : ""}`} onClick={() => { setPage(id); setSidebarOpen(false); }}>
              <Icon size={17} /><span>{label}</span>
              {id === "tasks" && tasks.length > 0 && <span className="nav-count">{tasks.length}</span>}
            </button>
          ))}
        </nav>
        {page === "chat" && (
          <div className="sidebar-chats">
            <div className="sidebar-section-title"><span>RECENT</span><button type="button" onClick={refreshData} aria-label="Refresh conversations">↻</button></div>
            <div className="conversation-list">
              {chats.map((chat) => (
                <button type="button" key={chat.id} className={`conversation-item ${activeChatId === chat.id ? "active" : ""}`} onClick={() => selectChat(chat.id)}>
                  <MessageSquareText size={14} /><span>{chat.first_message || "New conversation"}</span>
                </button>
              ))}
              {!chats.length && <p className="sidebar-empty">{loading ? "Loading…" : "Your conversations will appear here."}</p>}
            </div>
          </div>
        )}
        <div className="sidebar-bottom">
          <button type="button" className="nav-item support-link" onClick={() => window.open("https://github.com/uuzor/iAx", "_blank", "noopener,noreferrer")}><CircleHelp size={17} /><span>Help & documentation</span></button>
          <div className="account-row">
            <div className="account-avatar">{(account.user_id || "P").slice(0, 1).toUpperCase()}</div>
            <div className="account-info"><strong>{account.user_id}</strong><span><i /> Connected</span></div>
            <button type="button" className="icon-button" aria-label="Disconnect account" title="Disconnect" onClick={disconnect}><LogOut size={15} /></button>
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-leading">
            <button type="button" className="mobile-menu icon-button" aria-label="Open navigation" onClick={() => setSidebarOpen(true)}><Menu size={18} /></button>
            <div className="breadcrumb"><span>Lussh</span><span className="breadcrumb-separator">/</span><strong>{pageTitle}</strong></div>
          </div>
          <div className="topbar-right">
            {account.sprite_name && <span className="sprite-status"><i /> {account.sprite_name}</span>}
            <button type="button" className="icon-button" title="Refresh workspace" aria-label="Refresh workspace" onClick={refreshData}><span className={loading ? "spin" : ""}><Activity size={17} /></span></button>
            <div className="topbar-avatar">{(account.user_id || "P").slice(0, 1).toUpperCase()}</div>
          </div>
        </header>
        {loadError && <div className="global-error" role="alert"><span>{loadError}</span><button type="button" onClick={() => setLoadError("")}>Dismiss</button></div>}
        <div className="content-area">
          <Suspense fallback={<div className="loading-view">Opening your workspace…</div>}>
            <div className={`chat-route ${page === "chat" ? "" : "view-hidden"}`}>
              <ChatWorkspace
                apiKey={apiKey}
                chats={chats}
                activeChatId={activeChatId}
                onSelectChat={selectChat}
                onChatCreated={addChatToList}
                bots={bots}
                selectedBotId={activeBotId}
                onBotChange={setSelectedBotId}
              />
            </div>
            {page === "tasks" && <TasksWorkspace apiKey={apiKey} jobs={tasks} onRefresh={refreshData} />}
            {page === "agents" && <AgentsWorkspace apiKey={apiKey} bots={bots} onRefresh={refreshData} />}
            {page === "usage" && <UsageWorkspace usage={usage} onRefresh={refreshData} />}
          </Suspense>
        </div>
      </main>
    </div>
  );
}
