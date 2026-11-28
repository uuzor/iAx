import { Activity, Cpu, Hash, RefreshCw, WalletCards } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

function metricValue(value) {
  return new Intl.NumberFormat().format(Number(value) || 0);
}

export function UsageWorkspace({ usage, onRefresh }) {
  const totals = usage?.totals || {};
  const models = Object.entries(usage?.models || {});
  const jobs = usage?.by_job || [];

  return (
    <div className="page-scroll">
      <div className="page-heading">
        <div>
          <p className="eyebrow">TRANSPARENCY</p>
          <h1>Usage, at a glance</h1>
          <p>See the work your agents have run and the model activity reported by the backend.</p>
        </div>
        <Button variant="outline" size="sm" leftIcon={<RefreshCw size={14} />} onClick={onRefresh}>Refresh</Button>
      </div>
      <div className="usage-metrics">
        <article className="usage-card"><div className="metric-icon"><Activity size={17} /></div><span>Agent calls</span><strong>{metricValue(totals.llm_calls)}</strong><small>Across {jobs.length} tracked tasks</small></article>
        <article className="usage-card"><div className="metric-icon"><Hash size={17} /></div><span>Prompt tokens</span><strong>{metricValue(totals.prompt_tokens)}</strong><small>Reported by task runs</small></article>
        <article className="usage-card"><div className="metric-icon"><Cpu size={17} /></div><span>Completion tokens</span><strong>{metricValue(totals.completion_tokens)}</strong><small>Reported by task runs</small></article>
        <article className="usage-card"><div className="metric-icon"><WalletCards size={17} /></div><span>Completed tasks</span><strong>{jobs.filter((job) => job.status === "done").length}</strong><small>{jobs.filter((job) => ["queued", "running"].includes(job.status)).length} currently active</small></article>
      </div>
      <section className="section-card usage-models">
        <div className="section-heading"><div><p className="eyebrow">MODEL ACTIVITY</p><h2>Reported model calls</h2></div></div>
        {models.length ? (
          <div className="model-list">
            {models.map(([model, count]) => (
              <div className="model-row" key={model}>
                <div><span className="model-dot" /><strong>{model}</strong></div>
                <Badge>{metricValue(count)} calls</Badge>
              </div>
            ))}
          </div>
        ) : <p className="empty-copy">Model-level usage will appear after a task reports it. Chat usage is not included in this task-based summary.</p>}
      </section>
      <section className="section-card usage-models">
        <div className="section-heading"><div><p className="eyebrow">TASK HISTORY</p><h2>Recent runs</h2></div><span className="muted-label">{jobs.length} total</span></div>
        {jobs.length ? (
          <div className="model-list">
            {jobs.slice().reverse().map((job) => (
              <div className="model-row" key={job.job_id}>
                <div><span className="model-dot" /><strong>{job.job_id}</strong></div>
                <Badge tone={job.status === "done" ? "success" : job.status === "failed" ? "danger" : "warning"}>{job.status}</Badge>
              </div>
            ))}
          </div>
        ) : <p className="empty-copy">No task runs to report yet.</p>}
      </section>
    </div>
  );
}
