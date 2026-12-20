# 0004 · Split by engine; select on validation; score the official test set once

**Context.** Consecutive C-MAPSS rows from one engine are nearly identical. A random row split puts the same
trajectory in training and evaluation, which inflates every metric.

**Decision.**
- **Split by engine.** The 100 run-to-failure training engines are split by engine id (seed 42) into
  **70 train**, **15 validation** and **15 policy hold-out**. No engine is in two splits, and a unit test
  checks this.
- **Fit preprocessing on train only.** Scalers, imputers and constant-column removal are fitted on training
  engines only.
- **Select on validation only.** Model selection (PR-AUC for the 30-cycle failure label; RMSE for RUL on rows
  with true RUL ≤ 150), the decision threshold and the risk-policy thresholds all use the validation engines.
- **Test once.** The official test set (last observed cycle of the 100 `test_FD001` engines, ground truth from
  `RUL_FD001`) is scored once, after selection.
- **Simulate on the hold-out.** The reactive-vs-predictive policy simulation runs only on the 15 hold-out
  engines.
- **AI4I** uses a stratified row split (70/15/15). Its rows are independent observations, so a row split is
  valid there, and an LSTM is not applicable.

**Consequences.**
- The reported metrics are honest for unseen engines. The official test set is small (100 engines), so the
  report quotes bootstrap 95% intervals, and differences between the top models fall within them.
- The policy simulation is labelled as a simulation with stated cost assumptions.
