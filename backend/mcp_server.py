import asyncio
import os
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
    Get daily weather forecast for a city between start_date and end_date (YYYY-MM-DD).
    Use this to schedule outdoor activities and hiking on clear days.
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1. המרת שם עיר לקואורדינטות
        geo_resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "en", "format": "json"},
        )
        geo_data = geo_resp.json()
        if not geo_data.get("results"):
            return {"error": f"Could not find coordinates for city: {city}"}

        loc = geo_data["results"][0]
        lat, lon = loc["latitude"], loc["longitude"]

        # 2. בדיקה אם התאריכים בטווח התחזית החיה (עד 14 יום קדימה)
        today = date.today()
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
            end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            return {"error": "Dates must be in YYYY-MM-DD format."}

        days_ahead = (end_dt - today).days
        if days_ahead > 14 or start_dt < today:
            return {
                "city": loc["name"],
                "country": loc.get("country"),
                "note": (
                    "Exact live forecast is only available up to 14 days ahead. "
                    "Use typical seasonal weather for these dates when planning."
                ),
                "start_date": start_date,
                "end_date": end_date,
            }

        # 3. שליפת תחזית יומית מ-Open-Meteo
        weather_resp = await client.get(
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
        w_data = weather_resp.json().get("daily", {})

        forecast = []
        dates = w_data.get("time", [])
        for i, d in enumerate(dates):
            forecast.append(
                {
                    "date": d,
                    "temp_min_c": w_data["temperature_2m_min"][i],
                    "temp_max_c": w_data["temperature_2m_max"][i],
                    "rain_chance_pct": w_data["precipitation_probability_max"][i],
                    "condition": _weather_code_to_text(w_data["weathercode"][i]),
                }
            )

        return {
            "city": loc["name"],
            "country": loc.get("country"),
            "forecast": forecast,
        }


@mcp.tool()
async def search_events_and_activities(
    city: str,
    start_date: str,
    end_date: str,
    interests: str,
    has_rental_car: bool = False,
    max_drive_range: str = "city only",
) -> dict:
    """
    Search live events (sports matches, concerts, festivals), nature/hiking trails,
    and activities matching the traveler's dates, interests, and mobility.
    """
    client = _get_tavily_client()
    mobility_str = (
        f"accessible by car within {max_drive_range}"
        if has_rental_car
        else f"accessible by public transport ({max_drive_range})"
    )
    query = (
        f"{city} {interests} events sports concerts hiking things to do "
        f"between {start_date} and {end_date} {mobility_str}"
    )

    result = await asyncio.to_thread(
        client.search, query=query, search_depth="basic", max_results=5
    )

    items = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "snippet": r.get("content", "")[:350],
        }
        for r in result.get("results", [])
    ]
    return {"query_used": query, "results": items}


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