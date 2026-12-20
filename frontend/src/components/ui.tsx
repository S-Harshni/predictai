import { useEffect, useId, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { ApiError } from "../api/client";
import type { Priority, RiskLevel, WorkOrderStatus } from "../api/types";
import { titleCase } from "../lib/format";

const cx = (...c: Array<string | false | null | undefined>) => c.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANT: Record<Variant, string> = {
  primary: "bg-blue-700 text-white hover:bg-blue-800 disabled:bg-blue-300",
  secondary: "bg-white text-slate-800 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
  danger: "bg-red-600 text-white hover:bg-red-700 disabled:bg-red-300",
  ghost: "text-slate-700 hover:bg-slate-100 disabled:text-slate-400",
};

export function Button({ variant = "primary", size = "md", loading, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed",
        size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-3.5 py-2 text-sm",
        VARIANT[variant],
        className,
      )}
    >
      {loading && <Spinner small />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className, padded = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={cx("rounded-lg border border-slate-200 bg-white shadow-sm", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          {title && <h2 className="text-sm font-semibold text-slate-800">{title}</h2>}
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? "p-4" : undefined}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone = "default" }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "default" | "danger" | "warning" | "good" }) {
  const toneClass = { default: "text-slate-900", danger: "text-red-700", warning: "text-amber-700", good: "text-emerald-700" }[tone];
  return (
    <div role="group" aria-label={label} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={cx("mt-1 text-2xl font-semibold tabular-nums", toneClass)}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Badge({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cx("inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", className)}>{children}</span>;
}

export const RISK_CLASS: Record<RiskLevel, string> = {
  CRITICAL: "bg-red-50 text-red-700 ring-red-600/20",
  WARNING: "bg-amber-50 text-amber-800 ring-amber-600/20",
  LOW: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
};

export function RiskBadge({ level }: { level: RiskLevel | null | undefined }) {
  if (!level) return <Badge className="bg-slate-50 text-slate-500 ring-slate-300">No prediction</Badge>;
  return <Badge className={RISK_CLASS[level]}>{titleCase(level)}</Badge>;
}

const STATUS_CLASS: Record<string, string> = {
  CREATED: "bg-slate-50 text-slate-700 ring-slate-300",
  APPROVED: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  ASSIGNED: "bg-sky-50 text-sky-700 ring-sky-600/20",
  IN_PROGRESS: "bg-blue-50 text-blue-700 ring-blue-600/20",
  UNDER_REVIEW: "bg-violet-50 text-violet-700 ring-violet-600/20",
  COMPLETED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  CANCELLED: "bg-slate-100 text-slate-500 ring-slate-300",
  ACTIVE: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  UNDER_MAINTENANCE: "bg-blue-50 text-blue-700 ring-blue-600/20",
  OUT_OF_SERVICE: "bg-red-50 text-red-700 ring-red-600/20",
  ARCHIVED: "bg-slate-100 text-slate-500 ring-slate-300",
  OPEN: "bg-red-50 text-red-700 ring-red-600/20",
  ACKNOWLEDGED: "bg-amber-50 text-amber-800 ring-amber-600/20",
  RESOLVED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
};

export function StatusBadge({ status }: { status: WorkOrderStatus | string }) {
  return <Badge className={STATUS_CLASS[status] ?? "bg-slate-50 text-slate-700 ring-slate-300"}>{titleCase(status)}</Badge>;
}

const PRIORITY_CLASS: Record<Priority, string> = {
  CRITICAL: "bg-red-600 text-white ring-red-600",
  HIGH: "bg-orange-50 text-orange-700 ring-orange-600/20",
  MEDIUM: "bg-slate-50 text-slate-700 ring-slate-300",
  LOW: "bg-white text-slate-500 ring-slate-200",
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  return <Badge className={PRIORITY_CLASS[priority]}>{titleCase(priority)}</Badge>;
}

export function Spinner({ small }: { small?: boolean }) {
  return <span role="status" aria-label="Loading" className={cx("inline-block animate-spin rounded-full border-2 border-current border-r-transparent", small ? "size-3.5" : "size-5")} />;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-slate-500">
      <Spinner /> {label}…
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-slate-300 p-6 text-center">
      <p className="text-sm font-medium text-slate-700">{title}</p>
      {children && <div className="mt-1 text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export function ErrorBox({ error, className }: { error: unknown; className?: string }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  const message = e?.message ?? (error instanceof Error ? error.message : "Something went wrong");
  // FastAPI validation details: { loc: ["body", "field"], msg }. Show the field path without the "body" prefix.
  const fields =
    e?.code === "VALIDATION_FAILED" && Array.isArray(e.details)
      ? (e.details as Array<{ loc?: string[]; msg?: string }>).map((d) => ({
          field: (d.loc ?? []).filter((p) => p !== "body" && p !== "query").join("."),
          message: (d.msg ?? "").replace(/^Value error, /, ""),
        }))
      : [];
  return (
    <div role="alert" className={cx("rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800", className)}>
      <p>{message}</p>
      {fields.length > 0 && (
        <ul className="mt-1 list-disc pl-5">
          {fields.map((f, i) => (
            <li key={i}>
              {f.field ? `${f.field}: ` : ""}
              {f.message}
            </li>
          ))}
        </ul>
      )}
      {e?.requestId && <p className="mt-1 text-xs text-red-600/80">Request ID {e.requestId}</p>}
    </div>
  );
}

function FieldShell({ label, hint, error, id, children }: { label: string; hint?: string; error?: string; id: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">
        {label}
      </label>
      {children}
      {hint && !error && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
      {error && <p className="mt-1 text-xs text-red-700">{error}</p>}
    </div>
  );
}

const inputClass = "block w-full rounded-md border-0 px-2.5 py-1.5 text-sm text-slate-900 ring-1 ring-inset ring-slate-300 placeholder:text-slate-400 focus:ring-2 focus:ring-blue-600 disabled:bg-slate-50";

export function Input({ label, hint, error, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string }) {
  const id = useId();
  return (
    <FieldShell label={label} hint={hint} error={error} id={id}>
      <input id={id} {...rest} aria-invalid={Boolean(error)} className={inputClass} />
    </FieldShell>
  );
}

export function Select({ label, hint, error, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { label: string; hint?: string; error?: string }) {
  const id = useId();
  return (
    <FieldShell label={label} hint={hint} error={error} id={id}>
      <select id={id} {...rest} className={inputClass}>
        {children}
      </select>
    </FieldShell>
  );
}

export function Textarea({ label, hint, error, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; hint?: string; error?: string }) {
  const id = useId();
  return (
    <FieldShell label={label} hint={hint} error={error} id={id}>
      <textarea id={id} rows={3} {...rest} className={inputClass} />
    </FieldShell>
  );
}

export function Modal({ open, title, onClose, children, footer }: { open: boolean; title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} className="m-auto w-full max-w-lg rounded-lg p-0 shadow-xl backdrop:bg-slate-900/40" aria-label={title}>
      {open && (
        <div>
          <header className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
            <h2 className="text-base font-semibold">{title}</h2>
            <button type="button" onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close">
              ✕
            </button>
          </header>
          <div className="space-y-4 px-5 py-4">{children}</div>
          {footer && <footer className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3">{footer}</footer>}
        </div>
      )}
    </dialog>
  );
}

export function Pagination({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (offset: number) => void }) {
  if (total <= limit) return <p className="px-4 py-3 text-xs text-slate-500">{total} result{total === 1 ? "" : "s"}</p>;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(total / limit);
  return (
    <nav className="flex items-center justify-between px-4 py-3 text-sm" aria-label="Pagination">
      <span className="text-xs text-slate-500">
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <div className="flex items-center gap-2">
        <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => onChange(Math.max(offset - limit, 0))}>
          Previous
        </Button>
        <span className="text-xs text-slate-600">
          Page {page} / {pages}
        </span>
        <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </div>
    </nav>
  );
}

export const th = "px-4 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500";
export const td = "px-4 py-2.5 text-sm text-slate-700";

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: Array<{ value: T; label: string }> }) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-slate-200">
      {items.map((it) => (
        <button
          key={it.value}
          role="tab"
          aria-selected={value === it.value}
          onClick={() => onChange(it.value)}
          className={cx("-mb-px border-b-2 px-3 py-2 text-sm font-medium", value === it.value ? "border-blue-700 text-blue-800" : "border-transparent text-slate-500 hover:text-slate-800")}
        >
          {it.label}
        </button>
      ))}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}
