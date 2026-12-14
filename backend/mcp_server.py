import asyncio
import os
import sys
import json
from datetime import date, datetime
import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from tavily import TavilyClient

# טעינת מפתחות ה-API מקובץ .env
load_dotenv()

mcp = FastMCP("TravelConciergeMCP")


def _get_tavily_client() -> TavilyClient:
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise ValueError("TAVILY_API_KEY is missing in .env")
    return TavilyClient(api_key=api_key)


def _weather_code_to_text(code: int) -> str:
    mapping = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Moderate drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Slight snow",
        80: "Rain showers",
        95: "Thunderstorm",
    }
    return mapping.get(code, f"Weather code {code}")


@mcp.tool()
async def get_weather_forecast(city: str, start_date: str, end_date: str) -> dict:
    """
    Get daily weather forecast for a city and date range (YYYY-MM-DD).
    Uses Open-Meteo as primary and automatically falls back to Nominatim + MET Norway
    if Open-Meteo rate-limits the server IP (e.g., HTTP 429 on cloud hosts).
    """
    from collections import defaultdict
    from datetime import date, datetime
    import httpx

    wmo_codes = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Fog",
        51: "Light drizzle",
        53: "Drizzle",
        55: "Dense drizzle",
        61: "Light rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Light snow",
        73: "Snow",
        75: "Heavy snow",
        80: "Rain showers",
        81: "Moderate showers",
        82: "Heavy showers",
        95: "Thunderstorm",
    }

    start_date = start_date.strip()
    end_date = end_date.strip()
    headers = {"User-Agent": "ai-travel-concierge/1.0 (https://github.com/ai-travel-concierge)"}

    try:
        dt_start = datetime.strptime(start_date, "%Y-%m-%d").date()
        if (dt_start - date.today()).days > 15:
            return {
                "city": city,
                "note": "התאריכים מחוץ לטווח 14 הימים לתחזית חיה.",
            }
    except ValueError:
        return {"city": city, "error": f"Invalid date format: {start_date} to {end_date}"}

    async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
        lat = lon = None
        resolved_city = city
        country = ""

        # 1. Geocoding: Open-Meteo -> Nominatim fallback
        try:
            geo_res = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"},
            )
            if geo_res.status_code == 200:
                results = geo_res.json().get("results") or []
                if results:
                    lat = results[0]["latitude"]
                    lon = results[0]["longitude"]
                    resolved_city = results[0].get("name", city)
                    country = results[0].get("country", "")
        except Exception as exc:
            print(f"[Weather] Open-Meteo geocoding failed: {exc}", file=sys.stderr, flush=True)

        if lat is None or lon is None:
            try:
                nom_res = await client.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={"q": city, "format": "json", "limit": 1, "accept-language": "en"},
                )
                if nom_res.status_code == 200 and nom_res.json():
                    top = nom_res.json()[0]
                    lat = float(top["lat"])
                    lon = float(top["lon"])
            except Exception as exc:
                print(f"[Weather] Nominatim geocoding failed: {exc}", file=sys.stderr, flush=True)

        if lat is None or lon is None:
            return {"city": city, "error": f"Could not resolve coordinates for {city}"}

        # 2. Forecast Primary: Open-Meteo
        try:
            om_res = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weathercode",
                    "timezone": "auto",
                    "start_date": start_date,
                    "end_date": end_date,
                },
            )
            if om_res.status_code == 200:
                daily = om_res.json().get("daily", {})
                dates = daily.get("time", [])
                forecast = [
                    {
                        "date": d,
                        "temp_min_c": daily["temperature_2m_min"][i],
                        "temp_max_c": daily["temperature_2m_max"][i],
                        "rain_chance_pct": daily.get("precipitation_probability_max", [0] * len(dates))[i] or 0,
                        "condition": wmo_codes.get(daily.get("weathercode", [0] * len(dates))[i], "Cloudy"),
                    }
                    for i, d in enumerate(dates)
                ]
                if forecast:
                    return {
                        "city": resolved_city,
                        "country": country,
                        "source": "open-meteo",
                        "forecast": forecast,
                    }
            else:
                print(f"[Weather] Open-Meteo returned HTTP {om_res.status_code}", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"[Weather] Open-Meteo forecast failed: {exc}", file=sys.stderr, flush=True)

        # 3. Forecast Fallback: MET Norway
        try:
            met_res = await client.get(
                "https://api.met.no/weatherapi/locationforecast/2.0/compact",
                params={"lat": round(lat, 4), "lon": round(lon, 4)},
            )
            if met_res.status_code == 200:
                series = met_res.json().get("properties", {}).get("timeseries", [])
                by_day: dict[str, dict] = defaultdict(
                    lambda: {"temps": [], "precip": 0.0, "symbols": []}
                )
                for item in series:
                    day_str = item["time"][:10]
                    if start_date <= day_str <= end_date:
                        details = item["data"]["instant"]["details"]
                        if "air_temperature" in details:
                            by_day[day_str]["temps"].append(details["air_temperature"])
                        nxt = (
                            item["data"].get("next_6_hours")
                            or item["data"].get("next_1_hours")
                            or item["data"].get("next_12_hours")
                            or {}
                        )
                        sym = nxt.get("summary", {}).get("symbol_code")
                        if sym:
                            by_day[day_str]["symbols"].append(sym)
                        precip = nxt.get("details", {}).get("precipitation_amount", 0.0) or 0.0
                        by_day[day_str]["precip"] += precip

                forecast = []
                for day_str in sorted(by_day.keys()):
                    info = by_day[day_str]
                    if not info["temps"]:
                        continue
                    main_sym = info["symbols"][len(info["symbols"]) // 2] if info["symbols"] else "cloudy"
                    clean_cond = (
                        main_sym.split("_")[0]
                        .replace("partlycloudy", "Partly cloudy")
                        .replace("clearsky", "Clear sky")
                        .replace("lightrain", "Light rain")
                        .replace("heavyrain", "Heavy rain")
                        .capitalize()
                    )
                    rain_pct = min(95, int(info["precip"] * 20)) if info["precip"] > 0 else (30 if "rain" in main_sym else 5)
                    forecast.append(
                        {
                            "date": day_str,
                            "temp_min_c": round(min(info["temps"]), 1),
                            "temp_max_c": round(max(info["temps"]), 1),
                            "rain_chance_pct": rain_pct,
                            "condition": clean_cond,
                        }
                    )
                if forecast:
                    return {
                        "city": resolved_city,
                        "country": country,
                        "source": "met.no",
                        "forecast": forecast,
                    }
        except Exception as exc:
            print(f"[Weather] MET Norway fallback failed: {exc}", file=sys.stderr, flush=True)

    return {
        "city": resolved_city,
        "error": "Weather providers temporarily unavailable on server.",
    }

@mcp.tool()
async def get_flight_info(
    origin_iata: str,
    destination_iata: str,
    start_date: str,
    end_date: str,
) -> dict:
    """
    Generate a direct Skyscanner flight search URL and estimate average round-trip
    flight prices between origin_iata (e.g., 'TLV') and destination_iata (e.g., 'BCN').
    Dates must be YYYY-MM-DD.
    """
    try:
        dep = datetime.strptime(start_date, "%Y-%m-%d").strftime("%y%m%d")
        ret = datetime.strptime(end_date, "%Y-%m-%d").strftime("%y%m%d")
    except ValueError:
        return {"error": "Dates must be in YYYY-MM-DD format."}

    origin = origin_iata.strip().lower()
    dest = destination_iata.strip().lower()
    skyscanner_url = (
        f"https://www.skyscanner.com/transport/flights/{origin}/{dest}/{dep}/{ret}/"
    )

    client = _get_tavily_client()
    query = f"average round trip flight price from {origin_iata.upper()} to {destination_iata.upper()} in {start_date[:7]}"
    search_res = await asyncio.to_thread(
        client.search, query=query, search_depth="basic", max_results=3
    )

    price_snippets = [
        {"title": r.get("title"), "snippet": r.get("content", "")[:250]}
        for r in search_res.get("results", [])
    ]

    return {
        "origin": origin_iata.upper(),
        "destination": destination_iata.upper(),
        "start_date": start_date,
        "end_date": end_date,
        "skyscanner_url": skyscanner_url,
        "price_estimates": price_snippets,
    }


@mcp.tool()
async def search_local_places(query: str, city: str) -> dict:
    """
    Search for specific local places, shops (e.g., Uniqlo, Adidas), restaurants,
    or day-trip hiking trails near a specific area in the city.
    """
    client = _get_tavily_client()
    full_query = f"{query} in {city} location hours reviews"
    result = await asyncio.to_thread(
        client.search, query=full_query, search_depth="basic", max_results=4
    )

    places = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "snippet": r.get("content", "")[:300],
        }
        for r in result.get("results", [])
    ]
    return {"query": full_query, "places": places}

@mcp.tool()
def search_sports_and_tickets(city: str, start_date: str, end_date: str) -> str:
    """
    Search for real live sports fixtures (football, basketball, etc.) taking place in the destination city
    during the exact trip dates, along with direct URLs to buy official tickets.
    """
    from datetime import datetime
    from tavily import TavilyClient

    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return json.dumps({"error": "TAVILY_API_KEY is missing"})

    try:
        dt_start = datetime.strptime(start_date, "%Y-%m-%d")
        month_year = dt_start.strftime("%B %Y")
    except ValueError:
        month_year = start_date

    client = TavilyClient(api_key=api_key)

    fixtures_query = (
        f"{city} home sports matches fixtures schedule {start_date} to {end_date} "
        f"{month_year} football basketball"
    )
    tickets_query = f"{city} buy official sports match tickets {month_year}"

    fixtures_res = client.search(query=fixtures_query, max_results=5)
    tickets_res = client.search(query=tickets_query, max_results=4)

    seen_urls: set[str] = set()
    ticket_links: list[dict[str, str]] = []
    snippets: list[dict[str, str]] = []

    for item in tickets_res.get("results", []) + fixtures_res.get("results", []):
        url = item.get("url", "")
        title = item.get("title", "")
        content = item.get("content", "")
        if url and url not in seen_urls:
            seen_urls.add(url)
            snippets.append({"title": title, "url": url, "snippet": content[:400]})
            if any(
                kw in (url + " " + title).lower()
                for kw in ["ticket", "entradas", "fcbarcelona", "stubhub", "viagogo", "seatgeek", "official", "fixture", "schedule"]
            ):
                ticket_links.append({"title": title, "url": url})

    return json.dumps(
        {
            "city": city,
            "start_date": start_date,
            "end_date": end_date,
            "ticket_links": ticket_links[:5],
            "results": snippets[:6],
        },
        ensure_ascii=False,
    )

if __name__ == "__main__":
    mcp.run(transport="stdio")