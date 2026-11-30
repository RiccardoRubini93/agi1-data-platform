-- One row per (city_id, local_date, local_hour) for all monitored cities
-- (Italian cities from cities.csv + TheLook cities from thelook_cities.csv,
-- merged by Terraform into local.weather_cities). All staging measures are kept.
-- local_date / local_hour are in the city timezone (Italian cities: Europe/Rome).
-- Observations are deduplicated to one per local hour: the latest ingestion wins.
-- thelook_country / thelook_city are NULL for the Italian cities.
-- Filter on dt (UTC partition date of the landing file) to prune partitions.
WITH city AS (
  SELECT
    city_id,
    city_name,
    NULLIF(thelook_country, '') AS thelook_country,
    NULLIF(thelook_city, '') AS thelook_city,
    lat,
    lon,
    timezone
  FROM UNNEST([
%{ for i, c in weather_cities ~}
    ${i == 0 ? "" : ", "}STRUCT(${jsonencode(c.city_id)} AS city_id, ${jsonencode(c.city_name)} AS city_name, ${jsonencode(c.thelook_country)} AS thelook_country, ${jsonencode(c.thelook_city)} AS thelook_city, CAST(${c.lat} AS FLOAT64) AS lat, CAST(${c.lon} AS FLOAT64) AS lon, ${jsonencode(c.timezone)} AS timezone)
%{ endfor ~}
  ])
),
obs AS (
  SELECT
    c.city_id,
    c.city_name,
    c.thelook_country,
    c.thelook_city,
    c.lat,
    c.lon,
    c.timezone,
    DATE(s.observed_at, c.timezone) AS local_date,
    EXTRACT(HOUR FROM DATETIME(s.observed_at, c.timezone)) AS local_hour,
    s.observed_at,
    s.temp_c,
    s.feels_like_c,
    s.temp_min_c,
    s.temp_max_c,
    s.pressure_hpa,
    s.humidity_pct,
    s.wind_speed_ms,
    s.wind_deg,
    s.clouds_pct,
    s.weather_id,
    s.weather_main,
    s.weather_description,
    s.rain_1h_mm,
    s.snow_1h_mm,
    s.dt,
    s.ingested_at,
    s.run_id,
    ROW_NUMBER() OVER (
      PARTITION BY c.city_id, DATETIME_TRUNC(DATETIME(s.observed_at, c.timezone), HOUR)
      ORDER BY s.ingested_at DESC, s.observed_at DESC
    ) AS rn
  FROM `${project_id}.${staging_dataset}.stg_owm__current_weather` AS s
  INNER JOIN city AS c
    ON c.city_id = s.city_id
)
SELECT
  city_id,
  city_name,
  thelook_country,
  thelook_city,
  lat,
  lon,
  timezone,
  local_date,
  local_hour,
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
  weather_id,
  weather_main,
  weather_description,
  rain_1h_mm,
  snow_1h_mm,
  dt,
  ingested_at,
  run_id
FROM obs
WHERE rn = 1
