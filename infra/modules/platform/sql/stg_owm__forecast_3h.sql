-- One row per (city_id, dt, forecast_for): dt is the hive partition date of the run
-- that produced the forecast, so forecasts issued on different days for the same
-- slot are kept (forecast accuracy). Within a day the latest ingestion wins.
SELECT
  city_id,
  forecast_for,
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
  pop,
  dt,
  ingested_at,
  run_id
FROM (
  SELECT
    r.city_id,
    r.dt,
    r.ingested_at,
    r.run_id,
    TIMESTAMP_SECONDS(LAX_INT64(JSON_QUERY(item, '$.dt'))) AS forecast_for,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.temp')) AS temp_c,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.feels_like')) AS feels_like_c,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.temp_min')) AS temp_min_c,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.temp_max')) AS temp_max_c,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.pressure')) AS pressure_hpa,
    LAX_FLOAT64(JSON_QUERY(item, '$.main.humidity')) AS humidity_pct,
    LAX_FLOAT64(JSON_QUERY(item, '$.wind.speed')) AS wind_speed_ms,
    LAX_FLOAT64(JSON_QUERY(item, '$.wind.deg')) AS wind_deg,
    LAX_FLOAT64(JSON_QUERY(item, '$.clouds.all')) AS clouds_pct,
    LAX_INT64(JSON_QUERY(item, '$.weather[0].id')) AS weather_id,
    JSON_VALUE(item, '$.weather[0].main') AS weather_main,
    JSON_VALUE(item, '$.weather[0].description') AS weather_description,
    LAX_FLOAT64(JSON_QUERY(item, '$.pop')) AS pop,
    ROW_NUMBER() OVER (
      PARTITION BY r.city_id, r.dt, LAX_INT64(JSON_QUERY(item, '$.dt'))
      ORDER BY r.ingested_at DESC, r.run_id DESC
    ) AS rn
  FROM `${project_id}.${raw_dataset}.owm_forecast_3h` AS r,
    UNNEST(JSON_QUERY_ARRAY(r.payload, '$.list')) AS item
)
WHERE rn = 1
