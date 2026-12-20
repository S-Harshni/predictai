import { Badge, Card, ErrorBox, Loading, PageHeader, td, th } from "../components/ui";
import { useModels } from "../hooks/queries";
import type { ModelInfo } from "../api/types";
import { fmtDate, fmtNum } from "../lib/format";

const ALGO: Record<string, string> = { logreg: "Logistic regression", random_forest: "Random forest", xgboost: "XGBoost", lstm: "LSTM", baseline: "Median-life baseline" };
const TASK: Record<string, string> = { failure_30: "Failure within 30 cycles (C-MAPSS FD001)", rul: "Remaining useful life (C-MAPSS FD001)", ai4i_failure: "Current failure (UCI AI4I 2020)" };

const metric = (m: ModelInfo, split: string, name: string, digits = 3) => fmtNum(m.metrics[split]?.[name], digits);

function ClassTable({ models }: { models: ModelInfo[] }) {
  return (
    <table className="w-full">
      <thead className="bg-slate-50">
        <tr>
          <th className={th}>Model</th>
          <th className={`${th} text-right`}>Val PR-AUC</th>
          <th className={`${th} text-right`}>Test PR-AUC</th>
          <th className={`${th} text-right`}>Test ROC-AUC</th>
          <th className={`${th} text-right`}>Precision</th>
          <th className={`${th} text-right`}>Recall</th>
          <th className={`${th} text-right`}>F1</th>
          <th className={`${th} text-right`}>Brier</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {models.map((m) => (
          <tr key={m.id} className={m.is_active ? "bg-blue-50/50" : undefined}>
            <td className={td}>
              {ALGO[m.algorithm] ?? m.algorithm} {m.is_active && <Badge className="ml-1 bg-blue-700 text-white ring-blue-700">active</Badge>}
              <div className="font-mono text-[11px] text-slate-500">{m.version}</div>
            </td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "validation", "pr_auc")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "pr_auc")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "roc_auc")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "precision")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "recall")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "f1")}</td>
            <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "brier", 4)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ModelsPage() {
  const q = useModels();
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const models = q.data!.models;
  const t = q.data!.training as Record<string, string | number | undefined>;
  const policy = models.find((m) => m.task === "failure_30" && m.is_active)?.risk_policy;
  const group = (task: string) => models.filter((m) => m.task === task);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Models"
        subtitle={
          <>
            Trained {fmtDate(String(t.trained_at ?? ""))} with <code className="rounded bg-slate-100 px-1 text-xs">{String(t.command ?? "scripts/train.py")}</code> (seed {String(t.seed ?? 42)}). Selection on validation engines; test = the 100 official
            FD001 test engines. Full write-up in reports/model_evaluation.md.
          </>
        }
      />
      <Card title={TASK.failure_30} padded={false}>
        <div className="overflow-x-auto">
          <ClassTable models={group("failure_30")} />
        </div>
      </Card>
      <Card title={TASK.rul} padded={false}>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-slate-50">
              <tr>
                <th className={th}>Model</th>
                <th className={`${th} text-right`}>Val RMSE (RUL ≤150)</th>
                <th className={`${th} text-right`}>Test MAE</th>
                <th className={`${th} text-right`}>Test RMSE</th>
                <th className={`${th} text-right`}>Test R²</th>
                <th className={`${th} text-right`}>NASA score</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {group("rul").map((m) => (
                <tr key={m.id} className={m.is_active ? "bg-blue-50/50" : undefined}>
                  <td className={td}>
                    {ALGO[m.algorithm] ?? m.algorithm} {m.is_active && <Badge className="ml-1 bg-blue-700 text-white ring-blue-700">active</Badge>}
                    <div className="font-mono text-[11px] text-slate-500">{m.version}</div>
                  </td>
                  <td className={`${td} text-right tabular-nums`}>{metric(m, "validation", "rmse", 2)}</td>
                  <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "mae", 2)}</td>
                  <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "rmse", 2)}</td>
                  <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "r2")}</td>
                  <td className={`${td} text-right tabular-nums`}>{metric(m, "test", "nasa_score", 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Risk policy (tuned on validation engines)">
          {policy ? (
            <ul className="space-y-1.5 text-sm">
              <li>
                <Badge className="bg-red-50 text-red-700 ring-red-600/20">Critical</Badge> P ≥ {fmtNum(Number(policy.critical_probability), 3)} or RUL ≤ {fmtNum(Number(policy.critical_rul_cycles), 1)} cycles
              </li>
              <li>
                <Badge className="bg-amber-50 text-amber-800 ring-amber-600/20">Warning</Badge> P ≥ {fmtNum(Number(policy.warning_probability), 3)} or RUL ≤ {fmtNum(Number(policy.warning_rul_cycles), 1)} cycles
              </li>
              <li className="text-xs text-slate-500">Recommendations are decision support. Managers approve maintenance.</li>
            </ul>
          ) : (
            <p className="text-sm text-slate-500">No active policy.</p>
          )}
        </Card>
        <Card title={TASK.ai4i_failure} padded={false}>
          <div className="overflow-x-auto">
            <ClassTable models={group("ai4i_failure")} />
          </div>
        </Card>
      </div>
      <p className="text-xs text-slate-500">{String(t.data_provenance ?? "")}</p>
    </div>
  );
}
