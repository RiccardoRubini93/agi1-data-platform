-- One row per (city_id, observed_at): the latest ingestion wins (Scheduler retries
-- create several runs per day). dt is the hive partition date of the landing file:
-- filter on it to prune partitions.
SELECT
  city_id,
  TIMESTAMP_SECONDS(dt_unix) AS observed_at,
  temp_c,
  feels_like_c,
  temp_min_c,
  temp_max_c,
  pressure_hpa,
  humidity_pct,
  wind_speed_ms,
  wind_deg,
  clouds_pct,
  weather_id,
  weather_main,
  weather_description,
  dt,
  ingested_at,
  run_id,
  rain_1h_mm,
  snow_1h_mm
FROM (
  SELECT
    city_id,
    dt,
    ingested_at,
    run_id,
    LAX_INT64(JSON_QUERY(payload, '$.dt')) AS dt_unix,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.temp')) AS temp_c,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.feels_like')) AS feels_like_c,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.temp_min')) AS temp_min_c,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.temp_max')) AS temp_max_c,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.pressure')) AS pressure_hpa,
    LAX_FLOAT64(JSON_QUERY(payload, '$.main.humidity')) AS humidity_pct,
    LAX_FLOAT64(JSON_QUERY(payload, '$.wind.speed')) AS wind_speed_ms,
    LAX_FLOAT64(JSON_QUERY(payload, '$.wind.deg')) AS wind_deg,
    LAX_FLOAT64(JSON_QUERY(payload, '$.clouds.all')) AS clouds_pct,
    LAX_INT64(JSON_QUERY(payload, '$.weather[0].id')) AS weather_id,
    JSON_VALUE(payload, '$.weather[0].main') AS weather_main,
    JSON_VALUE(payload, '$.weather[0].description') AS weather_description,
    -- rain/snow volume (mm) of the last hour; the keys are absent when it does not rain/snow
    LAX_FLOAT64(JSON_QUERY(payload, '$.rain."1h"')) AS rain_1h_mm,
    LAX_FLOAT64(JSON_QUERY(payload, '$.snow."1h"')) AS snow_1h_mm,
    ROW_NUMBER() OVER (
      PARTITION BY city_id, LAX_INT64(JSON_QUERY(payload, '$.dt'))
      ORDER BY ingested_at DESC, run_id DESC
    ) AS rn
  FROM `${project_id}.${raw_dataset}.owm_current_weather`
)
WHERE rn = 1
