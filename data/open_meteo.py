
import requests

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


def fetch_live_weather(latitude, longitude):
    """
    Retrieve current weather conditions.

    Important:
    Open-Meteo current conditions can be model-derived.
    They must not automatically be classified as
    direct weather-station observations.
    """

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": [
            "temperature_2m",
            "relative_humidity_2m",
            "dew_point_2m",
            "precipitation",
            "rain",
            "showers",
            "wind_speed_10m",
            "wind_direction_10m",
            "wind_gusts_10m",
            "surface_pressure",
            "cloud_cover"
        ],
        "wind_speed_unit": "kn",
        "timezone": "UTC"
    }

    try:
        response = requests.get(
            OPEN_METEO_URL,
            params=params,
            timeout=15
        )

        response.raise_for_status()

        payload = response.json()
        current = payload.get("current")

        if not current:
            return {
                "status": "unavailable",
                "reason": "No current weather data returned"
            }

        return {
            "status": "success",
            "data_type": "model_estimate",
            "source": "Open-Meteo",
            "latitude": latitude,
            "longitude": longitude,
            "observed_at": current.get("time"),
            "temperature_c": current.get("temperature_2m"),
            "dew_point_c": current.get("dew_point_2m"),
            "humidity_percent": current.get(
                "relative_humidity_2m"
            ),
            "wind_speed_knots": current.get(
                "wind_speed_10m"
            ),
            "wind_direction_degrees": current.get(
                "wind_direction_10m"
            ),
            "rainfall_mm": current.get("precipitation"),
            "surface_pressure_hpa": current.get(
                "surface_pressure"
            ),
            "cloud_cover_percent": current.get(
                "cloud_cover"
            )
        }

    except requests.RequestException as error:
        return {
            "status": "unavailable",
            "reason": str(error)
        }
