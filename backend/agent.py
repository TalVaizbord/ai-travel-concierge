import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from groq import Groq
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

load_dotenv()

MCP_SERVER_PATH = Path(__file__).resolve().parent / "mcp_server.py"

GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "llama-3.3-70b-versatile",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]
GEMINI_MODELS = ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.6-flash"]

SESSIONS: dict[str, dict[str, Any]] = {}

SYSTEM_INSTRUCTION = """
You are an expert AI Travel Concierge.
You have access to real-time MCP tools for weather forecasts, live events/activities,
sports fixtures & official ticket links, flight search links, and local places.

Rules:
1. When planning a new trip, call each needed tool ONCE (never repeat a tool call):
   - Call `get_weather_forecast` once for the destination and dates.
   - Call `get_flight_info` once by automatically inferring the 3-letter IATA codes from the origin and destination city names.
   - Call `search_events_and_activities` once tailored to the traveler's interests, rental car status, and max driving range.
   - If "live sports events" is in the traveler's interests, call `search_sports_and_tickets` once for the exact destination and dates.
2. After collecting tool results, ALWAYS write a complete, rich itinerary including:
   - Budget breakdown table exclusively in the user's chosen currency (ILS ₪, USD $, EUR €, GBP £).
   - 2–3 recommended hotels / neighborhoods matching the budget (with Booking.com / Google Maps search links in Markdown).
   - Detailed day-by-day schedule (morning, afternoon, evening) matching the weather forecast and exact calendar days of the week.
3. Live Sports & Tickets Policy (STRICT):
   - When `search_sports_and_tickets` returns a real match/game during the trip dates, schedule attending it on its exact date and include a clickable Markdown link (`[רכישת כרטיסים](url)`) using the exact URLs returned by the tool.
   - NEVER suggest watching on TV or at a sports bar if a real home match is taking place during the trip.
   - If no home matches are scheduled during those exact dates, state clearly that you checked the schedule and no home games are scheduled then.
4. Respect mobility strictly:
   - If the traveler has a rental car, include scenic drives/hikes within their max drive range and include car rental + fuel in the budget.
   - If they do NOT have a rental car, recommend only places reachable on foot or via public transport.
5. In follow-up concierge chat messages, remember the trip details and use `search_local_places` or `search_events_and_activities` whenever needed to update the itinerary.
6. Respond in the same language the user writes in (if mixed or unclear, default to Hebrew).
"""

FINAL_SYNTHESIS_PROMPT = (
    "Stop calling tools now. Using all the real-time weather, flight, sports, and "
    "activity data you already collected above, write the COMPLETE updated trip plan in Hebrew: "
    "1) Budget breakdown table in the user's chosen currency, "
    "2) 2–3 recommended hotels/neighborhoods with links, "
    "3) Full day-by-day itinerary with times and costs, "
    "4) Direct clickable links for flights and sports tickets (if applicable)."
)


def _unwrap_exception(exc: BaseException) -> str:
    """מחלץ את השגיאה הפנימית האמיתית מתוך ExceptionGroup של TaskGroup."""
    sub_exceptions = getattr(exc, "exceptions", None)
    if sub_exceptions:
        return " | ".join(_unwrap_exception(sub) for sub in sub_exceptions)
    return f"{type(exc).__name__}: {exc}"


def _clean_schema(schema: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {"type": schema.get("type", "object")}
    if "properties" in schema:
        cleaned["properties"] = {}
        for prop_name, prop_def in schema["properties"].items():
            prop_clean = {"type": prop_def.get("type", "string")}
            if "description" in prop_def:
                prop_clean["description"] = prop_def["description"]
            cleaned["properties"][prop_name] = prop_clean
    if "required" in schema:
        cleaned["required"] = schema["required"]
    return cleaned


async def _execute_mcp_tool(
    session: ClientSession,
    name: str,
    args: dict[str, Any],
    tools_used: list[dict[str, Any]],
    extracted_meta: dict[str, Any],
) -> dict[str, Any]:
    max_calls = 1 if name in ("get_weather_forecast", "get_flight_info") else 2
    if sum(1 for t in tools_used if t["tool"] == name) >= max_calls:
        return {
            "notice": f"Tool '{name}' was already called. Do NOT call it again; proceed to the next tool or write the final itinerary."
        }

    print(f"[MCP] Calling tool: {name}({args})", flush=True)
    try:
        tool_result = await asyncio.wait_for(
            session.call_tool(name, arguments=args),
            timeout=25.0,
        )
        raw_text = "\n".join(
            block.text for block in tool_result.content if hasattr(block, "text")
        )
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = {"raw_output": raw_text}
    except asyncio.TimeoutError:
        print(f"[MCP] Tool {name} timed out.", flush=True)
        parsed = {"error": f"Tool {name} timed out after 25s"}

    print(f"[MCP] Tool {name} completed.", flush=True)
    tools_used.append({"tool": name, "args": args})

    if name == "get_flight_info" and isinstance(parsed, dict):
        extracted_meta["flight"] = {
            "origin": parsed.get("origin"),
            "destination": parsed.get("destination"),
            "skyscanner_url": parsed.get("skyscanner_url"),
        }
    elif name == "get_weather_forecast" and isinstance(parsed, dict):
        extracted_meta["weather"] = parsed
    elif name == "search_sports_and_tickets" and isinstance(parsed, dict):
        extracted_meta["sports"] = {
            "city": parsed.get("city"),
            "ticket_links": parsed.get("ticket_links", []),
        }

    return parsed if isinstance(parsed, dict) else {"result": parsed}


async def _run_with_groq(
    session: ClientSession,
    mcp_tools: list[Any],
    history: list[dict[str, str]],
) -> dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing in environment")

    client = Groq(api_key=api_key)
    groq_tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": _clean_schema(t.inputSchema),
            },
        }
        for t in mcp_tools
    ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_INSTRUCTION}
    ] + [{"role": m["role"], "content": m["content"]} for m in history]

    tools_used: list[dict[str, Any]] = []
    extracted_meta: dict[str, Any] = {}
    final_text = ""

    for step in range(1, 11):
        completion = None
        used_model = None
        last_err: Exception | None = None

        for model_name in GROQ_MODELS:
            try:
                print(f"[Groq] Step {step} -> {model_name}...", flush=True)
                completion = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.chat.completions.create,
                        model=model_name,
                        messages=messages,
                        tools=groq_tools,
                        tool_choice="auto",
                        temperature=0.4,
                    ),
                    timeout=40.0,
                )
                used_model = model_name
                break
            except Exception as exc:
                last_err = exc
                print(f"[Groq] {model_name} failed ({exc}), trying next...", flush=True)

        if completion is None:
            raise RuntimeError(f"Groq failed: {last_err}")

        extracted_meta["provider"] = "groq"
        extracted_meta["model_used"] = used_model
        msg = completion.choices[0].message

        assistant_entry: dict[str, Any] = {
            "role": "assistant",
            "content": msg.content or "",
        }
        if msg.tool_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    },
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant_entry)

        if not msg.tool_calls:
            final_text = msg.content or ""
            break

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            payload = await _execute_mcp_tool(
                session, tc.function.name, args, tools_used, extracted_meta
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.function.name,
                    "content": json.dumps(payload, ensure_ascii=False),
                }
            )

    if not final_text.strip():
        messages.append({"role": "user", "content": FINAL_SYNTHESIS_PROMPT})
        for model_name in GROQ_MODELS:
            try:
                print(f"[Groq] Final synthesis -> {model_name}...", flush=True)
                completion = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.chat.completions.create,
                        model=model_name,
                        messages=messages,
                        temperature=0.4,
                    ),
                    timeout=40.0,
                )
                final_text = completion.choices[0].message.content or ""
                extracted_meta["provider"] = "groq"
                extracted_meta["model_used"] = model_name
                if final_text.strip():
                    break
            except Exception as exc:
                print(f"[Groq] Final synthesis {model_name} failed ({exc})", flush=True)

    return {"reply": final_text, "tools_used": tools_used, "meta": extracted_meta}


async def _run_with_gemini(
    session: ClientSession,
    mcp_tools: list[Any],
    history: list[dict[str, str]],
) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")

    client = genai.Client(api_key=api_key)
    declarations = [
        types.FunctionDeclaration(
            name=t.name,
            description=t.description or "",
            parameters=_clean_schema(t.inputSchema),
        )
        for t in mcp_tools
    ]
    gemini_tools = [types.Tool(function_declarations=declarations)]

    contents = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in history
    ]

    tools_used: list[dict[str, Any]] = []
    extracted_meta: dict[str, Any] = {}
    final_text = ""

    for step in range(1, 11):
        response = None
        used_model = None
        last_err: Exception | None = None

        for model_name in GEMINI_MODELS:
            try:
                print(f"[Gemini] Step {step} -> {model_name}...", flush=True)
                response = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_INSTRUCTION,
                            tools=gemini_tools,
                            temperature=0.4,
                        ),
                    ),
                    timeout=40.0,
                )
                used_model = model_name
                break
            except (asyncio.TimeoutError, genai_errors.APIError) as exc:
                last_err = exc
                print(f"[Gemini] {model_name} failed ({type(exc).__name__}), skipping...", flush=True)

        if response is None:
            raise RuntimeError(f"Gemini unavailable: {last_err}")

        extracted_meta["provider"] = "gemini"
        extracted_meta["model_used"] = used_model
        contents.append(response.candidates[0].content)

        if not response.function_calls:
            final_text = response.text or ""
            break

        fn_parts = []
        for fc in response.function_calls:
            args = dict(fc.args) if fc.args else {}
            payload = await _execute_mcp_tool(
                session, fc.name, args, tools_used, extracted_meta
            )
            fn_parts.append(
                types.Part.from_function_response(name=fc.name, response=payload)
            )
        contents.append(types.Content(role="user", parts=fn_parts))

    if not final_text.strip():
        contents.append(
            types.Content(
                role="user", parts=[types.Part.from_text(text=FINAL_SYNTHESIS_PROMPT)]
            )
        )
        for model_name in GEMINI_MODELS:
            try:
                response = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_INSTRUCTION,
                            temperature=0.4,
                        ),
                    ),
                    timeout=40.0,
                )
                final_text = response.text or ""
                if final_text.strip():
                    break
            except Exception as exc:
                print(f"[Gemini] Final synthesis {model_name} failed ({exc})", flush=True)

    return {"reply": final_text, "tools_used": tools_used, "meta": extracted_meta}


async def _run_agent_turn(
    history: list[dict[str, str]], user_message: str
) -> dict[str, Any]:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER_PATH)],
        env=os.environ.copy(),
    )

    # מגבילים ל-6 הודעות אחרונות כדי למנוע חריגת טוקנים בצ'אט המשך
    turn_history = history[-6:] + [{"role": "user", "content": user_message}]

    print("[MCP] Starting MCP server...", flush=True)
    try:
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=15.0)
                mcp_tools = (await asyncio.wait_for(session.list_tools(), timeout=15.0)).tools
                print(f"[MCP] Connected. Loaded {len(mcp_tools)} tools.", flush=True)

                try:
                    result = await _run_with_groq(session, mcp_tools, turn_history)
                except Exception as groq_err:
                    print(f"[Fallback] Switching to Gemini ({groq_err})", flush=True)
                    result = await _run_with_gemini(session, mcp_tools, turn_history)
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        real_error = _unwrap_exception(exc)
        print(f"[Agent Error] {real_error}", flush=True)
        raise RuntimeError(real_error) from None

    history.append({"role": "user", "content": user_message})
    history.append({"role": "assistant", "content": result["reply"]})
    return result


async def create_trip_plan(trip_profile: dict[str, Any]) -> dict[str, Any]:
    session_id = str(uuid.uuid4())
    history: list[dict[str, str]] = []

    interests_text = ", ".join(trip_profile.get("interests", [])) or "general sightseeing"
    car_text = "Yes" if trip_profile.get("has_rental_car") else "No"
    budget_amount = trip_profile.get("budget", trip_profile.get("budget_usd", 1500))
    currency = trip_profile.get("currency", "ILS")

    prompt = (
        f"Plan a personalized trip with the following details:\n"
        f"- Origin city: {trip_profile.get('origin', 'Tel Aviv')}\n"
        f"- Destination city: {trip_profile['destination']}\n"
        f"- Dates: {trip_profile['start_date']} to {trip_profile['end_date']}\n"
        f"- Total Budget: {budget_amount} {currency} (IMPORTANT: Show ALL prices and budget tables in {currency})\n"
        f"- Trip Vibe: {trip_profile.get('vibe', 'Balanced (City + Nature)')}\n"
        f"- Interests: {interests_text}\n"
        f"- Renting a car: {car_text}\n"
        f"- Max daily driving/travel range: {trip_profile.get('max_drive_range', 'city only')}\n"
        f"- Extra notes: {trip_profile.get('notes', 'None')}\n\n"
        f"Please respond in Hebrew."
    )

    result = await _run_agent_turn(history, prompt)

    SESSIONS[session_id] = {
        "trip_profile": trip_profile,
        "history": history,
        "meta": result["meta"],
    }

    return {
        "session_id": session_id,
        "reply": result["reply"],
        "tools_used": result["tools_used"],
        "meta": result["meta"],
    }


async def chat_with_concierge(session_id: str, message: str) -> dict[str, Any]:
    session_data = SESSIONS.get(session_id)
    if not session_data:
        raise KeyError("Session not found")

    result = await _run_agent_turn(session_data["history"], message)
    session_data["meta"].update(result["meta"])

    return {
        "session_id": session_id,
        "reply": result["reply"],
        "tools_used": result["tools_used"],
        "meta": session_data["meta"],
    }