from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agent import chat_with_concierge, create_trip_plan

app = FastAPI(
    title="AI Travel Concierge API",
    version="1.0.0",
)

# מאפשר ל-Frontend (React) לשלוח בקשות ל-API בלי חסימת CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class TripPlanRequest(BaseModel):
    origin: str = Field(default="Tel Aviv", description="Origin city")
    destination: str = Field(..., description="Destination city")
    start_date: str = Field(..., description="YYYY-MM-DD")
    end_date: str = Field(..., description="YYYY-MM-DD")
    budget: int = Field(default=5000, ge=50)
    currency: str = Field(default="ILS", description="ILS, USD, EUR, or GBP")
    vibe: str = Field(default="Balanced (City + Nature)")
    interests: list[str] = Field(default_factory=list)
    has_rental_car: bool = Field(default=False)
    max_drive_range: str = Field(default="city only")
    notes: str = Field(default="")


class ChatRequest(BaseModel):
    session_id: str
    message: str


@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "ai-travel-concierge"}


@app.post("/api/plan")
async def plan_trip(req: TripPlanRequest):
    try:
        return await create_trip_plan(req.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/chat")
async def concierge_chat(req: ChatRequest):
    try:
        return await chat_with_concierge(req.session_id, req.message)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found. Please create a new trip plan.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))