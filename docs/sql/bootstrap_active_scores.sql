-- One-time bootstrap used when active_score_partitions was introduced.
-- Daily 12/01 and 15/01 remain active; backfill is active for 13–14/01.
MERGE `pit-feature-store-dev.pit_feature_store_ops.active_score_partitions` T
USING (
  SELECT
    scores.observation_date,
    scores.scoring_run_id AS active_scoring_run_id,
    ANY_VALUE(scores.feature_run_id) AS feature_run_id,
    ANY_VALUE(scores.model_run_id) AS model_run_id,
    ANY_VALUE(scores.model_version) AS model_version,
    ANY_VALUE(scores.feature_version) AS feature_version,
    CURRENT_TIMESTAMP() AS activated_at_utc,
    'bootstrap existing quality-passed score' AS activation_reason
  FROM `pit-feature-store-dev.pit_feature_store_ops.daily_scores` AS scores
  JOIN `pit-feature-store-dev.pit_feature_store_ops.quality_summary` AS quality
    ON scores.observation_date = quality.observation_date
   AND scores.scoring_run_id = quality.scoring_run_id
  WHERE quality.status = 'PASS'
    AND (
      (scores.observation_date = DATE '2017-01-12'
       AND scores.scoring_run_id = 'score_daily_20170115_v1')
      OR
      (scores.observation_date = DATE '2017-01-15'
       AND scores.scoring_run_id = 'score_daily_20170116_v1')
    )
  GROUP BY scores.observation_date, scores.scoring_run_id
) S
ON T.observation_date = S.observation_date
WHEN MATCHED THEN UPDATE SET
  active_scoring_run_id = S.active_scoring_run_id,
  feature_run_id = S.feature_run_id,
  model_run_id = S.model_run_id,
  model_version = S.model_version,
  feature_version = S.feature_version,
  activated_at_utc = S.activated_at_utc,
  activation_reason = S.activation_reason
WHEN NOT MATCHED THEN INSERT ROW;
