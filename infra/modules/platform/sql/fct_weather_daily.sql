-- One row per (city_id, dt): the last observation of the day (max observed_at).
SELECT
  w.city_id,
  c.name AS city_name,
  w.dt,
  w.observed_at,
  w.temp_c,
  w.feels_like_c,
  w.temp_min_c,
  w.temp_max_c,
  w.pressure_hpa,
  w.humidity_pct,
  w.wind_speed_ms,
  w.wind_deg,
  w.clouds_pct,
  w.weather_main,
  w.weather_description
FROM (
  SELECT
    city_id,
    dt,
    observed_at,
    temp_c,
    feels_like_c,
    temp_min_c,
    temp_max_c,
    pressure_hpa,
    humidity_pct,
    wind_speed_ms,
    wind_deg,
    clouds_pct,
    weather_main,
    weather_description,
    ROW_NUMBER() OVER (PARTITION BY city_id, dt ORDER BY observed_at DESC) AS rn
  FROM `${project_id}.${staging_dataset}.stg_owm__current_weather`
) AS w
LEFT JOIN `${project_id}.${mart_dataset}.dim_city` AS c
  ON c.city_id = w.city_id
WHERE w.rn = 1
