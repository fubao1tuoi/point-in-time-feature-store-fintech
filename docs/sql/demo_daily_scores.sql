-- Daily fraud-scoring summary. Replace the date for another accepted partition.
SELECT
  observation_date,
  COUNT(*) AS scored_transactions,
  COUNTIF(predicted_label = 1) AS predicted_fraud,
  ROUND(AVG(fraud_score), 6) AS average_fraud_score,
  ROUND(MAX(fraud_score), 6) AS maximum_fraud_score,
  ANY_VALUE(model_run_id) AS model_run_id,
  ANY_VALUE(feature_run_id) AS feature_run_id,
  ANY_VALUE(scoring_run_id) AS scoring_run_id
FROM `pit-feature-store-dev.pit_feature_store_ops.active_daily_scores`
WHERE observation_date = DATE '2017-01-13'
GROUP BY observation_date;

-- Highest-risk transactions for mentor demo. No raw card/email/device values are exposed.
SELECT
  TransactionID,
  prediction_time,
  fraud_score,
  predicted_label,
  model_version,
  feature_version
FROM `pit-feature-store-dev.pit_feature_store_ops.active_daily_scores`
WHERE observation_date = DATE '2017-01-13'
ORDER BY fraud_score DESC
LIMIT 20;

-- Audit all immutable scoring runs for one date. Unlike active_daily_scores,
-- this intentionally returns daily and backfill history.
SELECT
  observation_date,
  scoring_run_id,
  feature_run_id,
  COUNT(*) AS row_count
FROM `pit-feature-store-dev.pit_feature_store_ops.daily_scores`
WHERE observation_date = DATE '2017-01-13'
GROUP BY observation_date, scoring_run_id, feature_run_id
ORDER BY scoring_run_id;
