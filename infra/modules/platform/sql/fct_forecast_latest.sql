-- For each city, the forecast slots of the most recent issue (max dt per city_id).
SELECT
  f.city_id,
  c.name AS city_name,
  f.dt AS issued_dt,
  f.forecast_for,
  f.temp_c,
  f.feels_like_c,
  f.temp_min_c,
  f.temp_max_c,
  f.pressure_hpa,
  f.humidity_pct,
  f.wind_speed_ms,
  f.wind_deg,
  f.clouds_pct,
  f.weather_main,
  f.weather_description,
  f.pop
FROM (
  SELECT
    city_id,
    dt,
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
    weather_main,
    weather_description,
    pop,
    MAX(dt) OVER (PARTITION BY city_id) AS max_dt
  FROM `${project_id}.${staging_dataset}.stg_owm__forecast_3h`
) AS f
LEFT JOIN `${project_id}.${mart_dataset}.dim_city` AS c
  ON c.city_id = f.city_id
WHERE f.dt = f.max_dt
