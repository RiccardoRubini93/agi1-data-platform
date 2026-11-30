-- Every forecast slot ever ingested, one row per (city_id, ingested_at, forecast_at):
-- unlike fct_forecast_latest it keeps all issues, to compare forecast and observed
-- (join fct_weather_hourly on city_id and the local hour of forecast_at).
-- forecast_at is the instant the slot refers to (forecast_for in staging);
-- issued_dt is the hive partition date (UTC) of the run: filter on it to prune
-- partitions, the raw forecast files are read in full otherwise.
-- Staging keeps one row per (city_id, issued_dt, forecast_at), latest ingestion wins.
WITH city AS (
  SELECT
    city_id,
    city_name
  FROM UNNEST([
%{ for i, c in weather_cities ~}
    ${i == 0 ? "" : ", "}STRUCT(${jsonencode(c.city_id)} AS city_id, ${jsonencode(c.city_name)} AS city_name)
%{ endfor ~}
  ])
)
SELECT
  f.city_id,
  c.city_name,
  f.dt AS issued_dt,
  f.ingested_at,
  f.run_id,
  f.forecast_for AS forecast_at,
  TIMESTAMP_DIFF(f.forecast_for, f.ingested_at, HOUR) AS lead_hours,
  f.temp_c,
  f.feels_like_c,
  f.temp_min_c,
  f.temp_max_c,
  f.pressure_hpa,
  f.humidity_pct,
  f.wind_speed_ms,
  f.wind_deg,
  f.clouds_pct,
  f.weather_id,
  f.weather_main,
  f.weather_description,
  f.pop
FROM `${project_id}.${staging_dataset}.stg_owm__forecast_3h` AS f
INNER JOIN city AS c
  ON c.city_id = f.city_id
