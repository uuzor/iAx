import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDownToLine, ArrowLeft, ArrowUpRight, Clock3, Plus, RefreshCw, Search, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { InteractiveTimeline } from "@/components/ui/interactive-timeline";
import { api } from "@/api";

const STAGES = [
  ["agent", "Agent planning"],
  ["search", "Search sources"],
  ["fetch", "Read sources"],
  ["extract", "Extract findings"],
  ["verify", "Verify evidence"],
  ["synthesize", "Synthesize report"],
  ["render", "Build deliverables"],
  ["persist", "Save results"],
];

function timelineFor(job) {
  const stageIndex = STAGES.findIndex(([stage]) => stage === job.stage);
  return STAGES.map(([stage, title], index) => {
    let status = "pending";
    if (job.status === "done" || (stageIndex >= 0 && index < stageIndex)) {
      status = "completed";
    } else if (stageIndex === index) {
      status = job.status === "failed" ? "failed" : "in-progress";
    }
    return {
      id: stage,
      title,
      timestamp: index === stageIndex
        ? `Current · ${job.stage}`
        : status === "completed" ? "Completed" : "Waiting",
      status,
      description: stage === "agent" ? job.question : undefined,
      tag: stage === job.stage ? "CURRENT" : undefined,
      author: { name: "Lussh runner", role: "Task pipeline" },
    };
  });
}

function parseEvent(payload) {
  if (typeof payload !== "string") return payload || {};
  try {
    return JSON.parse(payload);
  } catch {
    return { message: payload };
  }
}

export function TasksWorkspace({ apiKey, jobs, onRefresh }) {
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState(null);
  const [question, setQuestion] = useState("");
  const [creating, setCreating] = useState(false);
  const [loadedId, setLoadedId] = useState("");
  const [downloading, setDownloading] = useState("");
  const [error, setError] = useState("");
  const loading = Boolean(selectedId && loadedId !== selectedId);

  const loadDetail = useCallback(async (jobId) => {
    if (!jobId) return;
    try {
      const [job, events, records, artifacts, usage] = await Promise.all([
        api.getJob(apiKey, jobId),
        api.getJobEvents(apiKey, jobId),
        api.getJobRecords(apiKey, jobId),
        api.getJobArtifacts(apiKey, jobId),
        api.getJobUsage(apiKey, jobId),
      ]);
      setDetail({ job, events: events.events || [], records: records.records || [], artifacts: artifacts.artifacts || [], usage });
      setLoadedId(jobId);
      setError("");
    } catch (cause) {
      setError(cause.message);
      setLoadedId(jobId);
    }
  }, [apiKey]);

  useEffect(() => {
    if (!detail || !["queued", "running"].includes(detail.job.status)) return undefined;
    const timer = window.setInterval(() => {
      loadDetail(detail.job.id);
      onRefresh();
    }, 8000);
    return () => window.clearInterval(timer);
  }, [detail, loadDetail, onRefresh]);

  const timeline = useMemo(
    () => detail ? timelineFor(detail.job) : [],
    [detail],
  );

  const createTask = async (event) => {
    event.preventDefault();
    if (!question.trim() || creating) return;
    setCreating(true);
    setError("");
    try {
      const result = await api.createJob(apiKey, question.trim());
      setQuestion("");
      await onRefresh();
      setSelectedId(result.job_id);
      loadDetail(result.job_id);
    } catch (cause) {
      setError(cause.message);
    } finally {
      setCreating(false);
    }
  };

  const openTask = (jobId) => {
    setDetail(null);
    setLoadedId("");
    setSelectedId(jobId);
    loadDetail(jobId);
  };

  const closeTask = () => {
    setDetail(null);
    setLoadedId("");
    setSelectedId("");
  };

  const download = async (artifact) => {
    const filename = artifact.s3_key?.split("/").pop();
    if (!filename || !detail) {
      setError("This artifact does not have a downloadable filename.");
      return;
    }
    setDownloading(filename);
    setError("");
    try {
      const blob = await api.downloadArtifact(apiKey, detail.job.id, filename);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (cause) {
      setError(cause.message);
    } finally {
      setDownloading("");
    }
  };

  if (selectedId && detail) {
    const usage = detail.usage?.usage || {};
    return (
      <div className="page-scroll">
        <div className="detail-toolbar">
          <Button variant="ghost" size="sm" leftIcon={<ArrowLeft size={15} />} onClick={closeTask}>
            All tasks
          </Button>
          <Button variant="outline" size="sm" leftIcon={<RefreshCw size={14} />} onClick={() => loadDetail(selectedId)}>
            Refresh
          </Button>
        </div>
        <div className="detail-heading">
          <div>
            <p className="eyebrow">TASK · {detail.job.id}</p>
            <h1>{detail.job.question || "Research task"}</h1>
            <p className="detail-subtitle">Created {detail.job.created_at ? new Date(detail.job.created_at).toLocaleString() : "recently"}</p>
          </div>
          <Badge
            dot
            pulse={["queued", "running"].includes(detail.job.status)}
            tone={detail.job.status === "failed" ? "danger" : detail.job.status === "done" ? "success" : "warning"}
          >
            {detail.job.status}
          </Badge>
        </div>
        {error && <div className="inline-error" role="alert">{error}</div>}
        {loading && <div className="loading-line">Updating task…</div>}
        <div className="task-detail-grid">
          <section className="section-card timeline-card">
            <div className="section-heading">
              <div><p className="eyebrow">EXECUTION</p><h2>Task timeline</h2></div>
              <span className="muted-label">Stage · {detail.job.stage || "queued"}</span>
            </div>
            <div className="timeline-wrap">
              <InteractiveTimeline
                items={timeline}
                collapsible
                className="lussh-timeline"
              />
            </div>
          </section>
          <div className="task-side-stack">
            <section className="section-card">
              <div className="section-heading"><div><p className="eyebrow">USAGE</p><h2>Run summary</h2></div></div>
              <div className="mini-metrics">
                <div><span>LLM calls</span><strong>{usage.llm_calls ?? 0}</strong></div>
                <div><span>Prompt tokens</span><strong>{usage.prompt_tokens ?? 0}</strong></div>
                <div><span>Completion tokens</span><strong>{usage.completion_tokens ?? 0}</strong></div>
              </div>
            </section>
            <section className="section-card">
              <div className="section-heading"><div><p className="eyebrow">DELIVERABLES</p><h2>Files & findings</h2></div></div>
              {detail.artifacts.length > 0 ? (
                <div className="artifact-list">
                  {detail.artifacts.map((artifact) => {
                    const filename = artifact.s3_key?.split("/").pop() || artifact.kind || "Artifact";
                    return (
                      <div className="artifact-row" key={artifact.id || artifact.s3_key}>
                        <div className="artifact-file"><span>{filename}</span><small>{artifact.kind || "File"} · {artifact.bytes ? `${Math.ceil(artifact.bytes / 1024)} KB` : "Ready"}</small></div>
                        <button type="button" className="icon-button" disabled={downloading === filename} aria-label={`Download ${filename}`} onClick={() => download(artifact)}>
                          <ArrowDownToLine size={16} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : detail.records.length > 0 ? (
                <div className="record-list">
                  {detail.records.slice(0, 6).map((record) => (
                    <a className="record-row" href={record.source_url || undefined} target="_blank" rel="noreferrer" key={record.id}>
                      <span>{record.title}</span><small>{record.source_domain || "Source"} <ArrowUpRight size={12} /></small>
                    </a>
                  ))}
                </div>
              ) : <p className="empty-copy">Deliverables will show here when the task produces them.</p>}
            </section>
            {detail.events.length > 0 && (
              <section className="section-card">
                <div className="section-heading"><div><p className="eyebrow">EVENT LOG</p><h2>Recent activity</h2></div></div>
                <div className="event-list">
                  {detail.events.slice(-5).reverse().map((event, index) => {
                    const data = parseEvent(event.payload);
                    return (
                      <div className="event-row" key={`${event.created_at}-${index}`}>
                        <span className="event-dot" />
                        <div><strong>{data.name || event.kind}</strong><p>{data.status || data.message || "Task event"}</p></div>
                        <time>{event.created_at ? new Date(event.created_at).toLocaleTimeString() : ""}</time>
                      </div>
                    );
                  })}
                </div>
              </section>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (selectedId) {
    return (
      <div className="page-scroll">
        <div className="detail-toolbar">
          <Button variant="ghost" size="sm" leftIcon={<ArrowLeft size={15} />} onClick={closeTask}>
            All tasks
          </Button>
        </div>
        {loading && <div className="loading-line">Loading task details…</div>}
        {error && <div className="inline-error" role="alert">{error}</div>}
      </div>
    );
  }

  return (
    <div className="page-scroll">
      <div className="page-heading">
        <div>
          <p className="eyebrow">DELEGATION</p>
          <h1>Tasks that keep moving</h1>
          <p>Delegate research and follow its real execution stages, evidence, and deliverables.</p>
        </div>
        <Button variant="outline" size="sm" leftIcon={<RefreshCw size={14} />} onClick={onRefresh}>Refresh</Button>
      </div>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <form className="task-create-card" onSubmit={createTask}>
        <div className="task-create-icon"><Search size={18} /></div>
        <div className="task-create-copy"><h2>Start a research task</h2><p>Give the agent a clear question or goal. You can follow progress while it works.</p></div>
        <div className="task-create-controls">
          <input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="What should the agent investigate?" aria-label="Research task" />
          {question && <button className="clear-input" type="button" aria-label="Clear task question" onClick={() => setQuestion("")}><X size={14} /></button>}
          <Button type="submit" isLoading={creating} leftIcon={!creating && <Plus size={16} />}>Create task</Button>
        </div>
      </form>
      <div className="section-heading task-list-heading">
        <div><p className="eyebrow">YOUR WORK</p><h2>Recent tasks</h2></div>
        <span className="muted-label">{jobs.length} total</span>
      </div>
      {jobs.length === 0 ? (
        <div className="empty-card"><div className="empty-icon"><Clock3 size={18} /></div><h3>No tasks yet</h3><p>Create your first task above and its progress will appear here.</p></div>
      ) : (
        <div className="task-list">
          {jobs.map((job) => (
            <button type="button" className="task-list-row" key={job.job_id} onClick={() => openTask(job.job_id)}>
              <div className="task-list-icon"><Search size={17} /></div>
              <div className="task-list-title"><strong>{job.job_id}</strong><span>Open task details and execution timeline</span></div>
              <Badge dot tone={job.status === "failed" ? "danger" : job.status === "done" ? "success" : "warning"}>{job.status}</Badge>
              <ArrowUpRight size={16} className="row-arrow" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
