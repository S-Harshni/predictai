import { useEffect, useRef } from "react";

// plotly.js basic bundle (scatter, bar, pie) loaded on demand so the first paint stays light.
type PlotlyModule = {
  react: (el: HTMLElement, data: unknown[], layout: unknown, config: unknown) => Promise<unknown>;
  purge: (el: HTMLElement) => void;
  Plots: { resize: (el: HTMLElement) => void };
};
let plotly: Promise<PlotlyModule> | null = null;
const loadPlotly = () => (plotly ??= import("plotly.js-basic-dist-min").then((m) => (m.default ?? m) as PlotlyModule));

export const PALETTE = { blue: "#1d4ed8", red: "#dc2626", amber: "#d97706", green: "#059669", slate: "#64748b", violet: "#7c3aed", teal: "#0d9488" };

export function Plot({ data, layout, height = 260, ariaLabel }: { data: unknown[]; layout?: Record<string, unknown>; height?: number; ariaLabel: string }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let cancelled = false;
    void loadPlotly().then((P) => {
      if (cancelled || !ref.current) return;
      void P.react(
        el,
        data,
        {
          height,
          margin: { l: 48, r: 16, t: 30, b: 40 },
          font: { family: "Inter, ui-sans-serif, system-ui, sans-serif", size: 11, color: "#334155" },
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          xaxis: { gridcolor: "#e2e8f0", zeroline: false },
          yaxis: { gridcolor: "#e2e8f0", zeroline: false },
          legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom" },
          ...layout,
        },
        { displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d"] },
      );
    });
    return () => {
      cancelled = true;
    };
  }, [data, layout, height]);

  useEffect(() => {
    const el = ref.current;
    return () => {
      if (el) void loadPlotly().then((P) => P.purge(el));
    };
  }, []);

  return <div ref={ref} role="img" aria-label={ariaLabel} style={{ minHeight: height }} />;
}
