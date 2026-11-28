import { useState } from "react";
import { Bot, Check, Plus, Trash2, Wrench, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api } from "@/api";

const AVAILABLE_TOOLS = [
  "web_search",
  "fetch_page",
  "extract_records",
  "verify_records",
  "write_report",
  "render_files",
  "publish_files",
  "spawn_task",
  "task_status",
  "notify",
];

export function AgentsWorkspace({ apiKey, bots, onRefresh }) {
  const [creating, setCreating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [tools, setTools] = useState([]);
  const [error, setError] = useState("");

  const toggleTool = (tool) => {
    setTools((current) =>
      current.includes(tool) ? current.filter((item) => item !== tool) : [...current, tool],
    );
  };

  const saveAgent = async (event) => {
    event.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError("");
    try {
      await api.createBot(apiKey, { name: name.trim(), instructions: instructions.trim(), tools });
      setName("");
      setInstructions("");
      setTools([]);
      setCreating(false);
      await onRefresh();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setSaving(false);
    }
  };

  const removeAgent = async (bot) => {
    if (bot.id === "default") return;
    setError("");
    try {
      await api.deleteBot(apiKey, bot.id);
      await onRefresh();
    } catch (cause) {
      setError(cause.message);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-heading">
        <div>
          <p className="eyebrow">YOUR TEAM</p>
          <h1>Agents, shaped around your work</h1>
          <p>Create focused agents with their own instructions and tool permissions.</p>
        </div>
        <Button leftIcon={<Plus size={16} />} onClick={() => setCreating((value) => !value)}>
          {creating ? "Close form" : "Create agent"}
        </Button>
      </div>
      {error && <div className="inline-error" role="alert">{error}</div>}
      {creating && (
        <form className="agent-form section-card" onSubmit={saveAgent}>
          <div className="section-heading">
            <div><p className="eyebrow">NEW AGENT</p><h2>Set up an agent</h2></div>
            <button type="button" className="icon-button" aria-label="Close form" onClick={() => setCreating(false)}><X size={17} /></button>
          </div>
          <label className="field-label">Name
            <input value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Research Scout" required />
          </label>
          <label className="field-label">Instructions
            <textarea value={instructions} onChange={(event) => setInstructions(event.target.value)} placeholder="Describe how this agent should approach its work…" rows={4} />
          </label>
          <fieldset className="tool-picker">
            <legend>Tool access</legend>
            <p>Select specific tools, or leave all unchecked to allow the full available set.</p>
            <div className="tool-options">
              {AVAILABLE_TOOLS.map((tool) => (
                <button
                  type="button"
                  key={tool}
                  className={`tool-option ${tools.includes(tool) ? "selected" : ""}`}
                  aria-pressed={tools.includes(tool)}
                  onClick={() => toggleTool(tool)}
                >
                  {tools.includes(tool) ? <Check size={14} /> : <Wrench size={13} />}
                  {tool.replaceAll("_", " ")}
                </button>
              ))}
            </div>
          </fieldset>
          <div className="form-actions">
            <Button type="button" variant="ghost" leftIcon={<X size={15} />} onClick={() => setCreating(false)}>Cancel</Button>
            <Button type="submit" isLoading={saving} leftIcon={!saving && <Plus size={15} />}>Save agent</Button>
          </div>
        </form>
      )}
      <div className="agent-grid">
        {bots.map((bot, index) => (
          <article className="agent-card" key={bot.id}>
            <div className={`agent-avatar avatar-${index % 4}`}><Bot size={19} /></div>
            <div className="agent-card-title">
              <div><h2>{bot.name}</h2><Badge tone={bot.id === "default" ? "neutral" : "success"}>{bot.id === "default" ? "Default" : "Custom"}</Badge></div>
              {bot.id !== "default" && (
                <button type="button" className="icon-button danger-icon" aria-label={`Delete ${bot.name}`} onClick={() => removeAgent(bot)}><Trash2 size={15} /></button>
              )}
            </div>
            <p className="agent-description">{bot.instructions || (bot.id === "default" ? "Your general-purpose Lussh agent, ready to chat or delegate research." : "No additional instructions.")}</p>
            <div className="agent-card-footer">
              <span><Wrench size={13} /> {bot.tools?.length ? `${bot.tools.length} tools enabled` : "All available tools"}</span>
              <span>{bot.model ? "Custom model configured" : "Provider agnostic"}</span>
            </div>
          </article>
        ))}
        {bots.length === 0 && <div className="empty-card"><div className="empty-icon"><Bot size={18} /></div><h3>No agents yet</h3><p>Create an agent to start customizing your workspace.</p></div>}
      </div>
    </div>
  );
}
