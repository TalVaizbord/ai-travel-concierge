import { useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const CURRENCY_OPTIONS = [
  { code: "ILS", label: "₪ ILS" },
  { code: "USD", label: "$ USD" },
  { code: "EUR", label: "€ EUR" },
  { code: "GBP", label: "£ GBP" },
];

const INTEREST_OPTIONS = [
  { id: "live sports events", label: "🏟️ אירועי ספורט" },
  { id: "local food", label: "🍽️ אוכל מקומי" },
  { id: "hiking and nature", label: "🥾 טבע והייקינג" },
  { id: "shopping", label: "🛍️ שופינג" },
  { id: "nightlife and concerts", label: "🎵 הופעות וחיי לילה" },
  { id: "history and museums", label: "🏛️ היסטוריה ומוזיאונים" },
];

const QUICK_FOLLOWUPS = [
  "איפה יש מסעדת בשרים או אוכל מקומי מומלץ ליד המרכז?",
  "אפשר להחליף את יום 2 ליום קליל יותר עם שופינג?",
  "יש חנויות מותגים (כמו Uniqlo / Nike) באזור המומלץ?",
];

function formatDateOffset(daysFromToday) {
  const d = new Date();
  d.setDate(d.getDate() + daysFromToday);
  return d.toISOString().split("T")[0];
}

export default function App() {
  // Form state
  const [origin, setOrigin] = useState("Tel Aviv");
  const [destination, setDestination] = useState("Barcelona");
  const [startDate, setStartDate] = useState(() => formatDateOffset(3));
  const [endDate, setEndDate] = useState(() => formatDateOffset(6));
  const [budget, setBudget] = useState(5000);
  const [currency, setCurrency] = useState("ILS");
  const [vibe, setVibe] = useState("Balanced (City + Nature)");
  const [interests, setInterests] = useState([
    "live sports events",
    "local food",
    "hiking and nature",
  ]);
  const [hasRentalCar, setHasRentalCar] = useState(true);
  const [maxDriveRange, setMaxDriveRange] = useState("up to 1.5 hours");
  const [notes, setNotes] = useState("");

  // Agent & Chat state
  const [sessionId, setSessionId] = useState(null);
  const [meta, setMeta] = useState({});
  const [messages, setMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [isPlanning, setIsPlanning] = useState(false);
  const [isChatting, setIsChatting] = useState(false);
  const [error, setError] = useState("");

  const chatEndRef = useRef(null);

  useEffect(() => {
    if (messages.length > 1) {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages]);

  useEffect(() => {
    fetch(`${API_BASE}/health`).catch(() => {});
  }, []);

  function toggleInterest(id) {
    setInterests((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  async function handlePlanTrip(e) {
    e.preventDefault();
    if (!destination.trim()) {
      setError("נא להזין עיר יעד.");
      return;
    }

    setError("");
    setIsPlanning(true);
    setSessionId(null);
    setMeta({});
    setMessages([]);

    try {
      const res = await fetch(`${API_BASE}/api/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          origin: origin.trim(),
          destination: destination.trim(),
          start_date: startDate,
          end_date: endDate,
          budget: Number(budget) || 5000,
          currency,
          vibe,
          interests,
          has_rental_car: hasRentalCar,
          max_drive_range: hasRentalCar ? maxDriveRange : "city only",
          notes,
        }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "שגיאה בבניית המסלול מהשרת");
      }

      setSessionId(data.session_id);
      setMeta(data.meta || {});
      setMessages([
        {
          role: "assistant",
          content: data.reply,
          tools: data.tools_used || [],
        },
      ]);
    } catch (err) {
      setError(
        err.message ||
          "לא ניתן להתחבר לשרת ה-Backend. ודא ש-uvicorn רץ על פורט 8000."
      );
    } finally {
      setIsPlanning(false);
    }
  }

  async function sendConciergeMessage(textToSend) {
    const cleanText = textToSend.trim();
    if (!cleanText || !sessionId || isChatting) return;

    setError("");
    setChatInput("");
    setIsChatting(true);
    setMessages((prev) => [...prev, { role: "user", content: cleanText }]);

    try {
      const res = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          message: cleanText,
        }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "שגיאה בשליחת הודעה לקונסיירז'");
      }

      if (data.meta) {
        setMeta(data.meta);
      }
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.reply,
          tools: data.tools_used || [],
        },
      ]);
    } catch (err) {
      setError(err.message || "שגיאה בתקשורת עם השרת.");
    } finally {
      setIsChatting(false);
    }
  }

  function handleChatSubmit(e) {
    e.preventDefault();
    sendConciergeMessage(chatInput);
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-icon">✈️</span>
          <div>
            <h1>AI Travel Concierge</h1>
            <p>סוכן תכנון טיולים מבוסס MCP + נתוני זמן אמת</p>
          </div>
        </div>
        {meta.model_used ? (
          <div className="header-badge">
            ⚡ {meta.provider?.toUpperCase()} · {meta.model_used}
          </div>
        ) : (
          <div className="header-badge">MCP Agent Ready</div>
        )}
      </header>

      <main className="app-grid">
        {/* Sidebar: Trip Planner Form */}
        <section className="planner-card">
          <h2>הגדרות הטיול</h2>
          <form onSubmit={handlePlanTrip}>
            <div className="form-row">
              <div className="form-group">
                <label>מוצא</label>
                <input
                  type="text"
                  value={origin}
                  onChange={(e) => setOrigin(e.target.value)}
                  placeholder="Tel Aviv"
                  required
                />
              </div>
              <div className="form-group">
                <label>יעד (עיר באנגלית)</label>
                <input
                  type="text"
                  value={destination}
                  onChange={(e) => setDestination(e.target.value)}
                  placeholder="Barcelona / Rome / Tokyo"
                  required
                />
              </div>
            </div>

            <div className="form-row">
              <div className="form-group">
                <label>תאריך התחלה</label>
                <input
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  required
                />
              </div>
              <div className="form-group">
                <label>תאריך חזרה</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  required
                />
              </div>
            </div>

            <div className="form-group">
              <label>תקציב כולל</label>
              <div className="budget-combo">
                <input
                  type="number"
                  min={50}
                  step={50}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  required
                />
                <select
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value)}
                  aria-label="מטבע"
                >
                  {CURRENCY_OPTIONS.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="form-group">
              <label>אופי הטיול</label>
              <select value={vibe} onChange={(e) => setVibe(e.target.value)}>
                <option value="Balanced (City + Nature)">מאוזן (עיר + טבע)</option>
                <option value="Fast-paced City Explorer">עירוני וקצב מהיר</option>
                <option value="Nature & Outdoor Adventure">טבע וטיולים</option>
                <option value="Food, Culture & Chill">אוכל, תרבות ורגוע</option>
              </select>
            </div>

            <div className="form-group">
              <label>תחומי עניין</label>
              <div className="chips-wrap">
                {INTEREST_OPTIONS.map((opt) => (
                  <button
                    type="button"
                    key={opt.id}
                    className={`chip ${interests.includes(opt.id) ? "active" : ""}`}
                    onClick={() => toggleInterest(opt.id)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <label className="toggle-row">
              <input
                type="checkbox"
                checked={hasRentalCar}
                onChange={(e) => setHasRentalCar(e.target.checked)}
              />
              <span>שוכר רכב בטיול (מאפשר יציאה לטבע מחוץ לעיר)</span>
            </label>

            {hasRentalCar && (
              <div className="form-group">
                <label>טווח נסיעה יומי מקסימלי</label>
                <select
                  value={maxDriveRange}
                  onChange={(e) => setMaxDriveRange(e.target.value)}
                >
                  <option value="up to 45 minutes">עד 45 דקות</option>
                  <option value="up to 1.5 hours">עד שעה וחצי</option>
                  <option value="up to 2.5 hours">עד שעתיים וחצי</option>
                </select>
              </div>
            )}

            <div className="form-group">
              <label>הערות נוספות (אופציונלי)</label>
              <textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="למשל: מחפש משחק ספציפי, כשרות, טיול עם חברים..."
              />
            </div>

            <button
              type="submit"
              className="primary-btn"
              disabled={isPlanning || isChatting}
            >
              {isPlanning ? "הסוכן מתכנן את הטיול..." : "🚀 בנה מסלול עם AI"}
            </button>
          </form>
        </section>

        {/* Main Workspace */}
        <section className="workspace">
          {error && <div className="error-banner">⚠️ {error}</div>}

          {!isPlanning && messages.length === 0 && (
            <div className="welcome-box">
              <h2>מתכנן הטיולים החכם שלך מוכן</h2>
              <p>
                מלא את פרטי הטיול בצד ימין ולחץ על הכפתור. הסוכן יתחבר אוטומטית לשרת
                ה-MCP, ישלוף נתוני אמת ויבנה לך תוכנית יום-אחר-יום עם תקציב מותאם.
              </p>
              <div className="feature-pills">
                <div className="feature-pill">
                  <strong>🌤️ תחזית חיה (Open-Meteo)</strong>
                  <span>התאמת ימי טיול וטבע למזג האוויר הצפוי</span>
                </div>
                <div className="feature-pill">
                  <strong>✈️ קישורי טיסה (Skyscanner)</strong>
                  <span>חילוץ קישור מדויק לתאריכים והערכת מחיר</span>
                </div>
                <div className="feature-pill">
                  <strong>🏟️ ספורט, אירועים וכרטיסים</strong>
                  <span>חיפוש משחקים חיים וקישורי כרטיסים בזמן אמת</span>
                </div>
              </div>
            </div>
          )}

          {isPlanning && (
            <div className="loading-box">
              <div className="spinner" />
              <div>
                <strong>הסוכן בפעולה...</strong>
                <div style={{ fontSize: "0.85rem", color: "#94a3b8", marginTop: 4 }}>
                  מתחבר לשרת ה-MCP, בודק תחזית מזג אוויר, טיסות, משחקים וכרטיסים
                  (כ-15–30 שניות).
                </div>
              </div>
            </div>
          )}

          {/* Meta Dashboard Cards (Flights + Weather + Sports Tickets) */}
          {(meta.flight || meta.weather || meta.sports?.ticket_links?.length > 0) && (
            <div className="meta-grid">
              {meta.flight?.skyscanner_url && (
                <div className="meta-card">
                  <div className="meta-card-title">
                    <span>✈️ טיסות לתאריכים שנבחרו</span>
                    <span>MCP Tool</span>
                  </div>
                  <div className="flight-route">
                    {meta.flight.origin} ⇄ {meta.flight.destination}
                  </div>
                  <a
                    href={meta.flight.skyscanner_url}
                    target="_blank"
                    rel="noreferrer"
                    className="skyscanner-link"
                  >
                    בדוק מחירים ב-Skyscanner ↗
                  </a>
                </div>
              )}

              {meta.weather && (
                <div className="meta-card">
                  <div className="meta-card-title">
                    <span>
                      🌤️ מזג אוויר — {meta.weather.city || destination}
                    </span>
                    <span>Open-Meteo</span>
                  </div>
                  {Array.isArray(meta.weather.forecast) &&
                  meta.weather.forecast.length > 0 ? (
                    <div className="weather-days">
                      {meta.weather.forecast.map((day) => (
                        <div className="weather-day" key={day.date}>
                          <strong>{day.date.slice(5)}</strong>
                          <div>
                            {Math.round(day.temp_min_c)}°–{Math.round(day.temp_max_c)}°C
                          </div>
                          <div style={{ color: "#94a3b8" }}>
                            💧 {day.rain_chance_pct}% · {day.condition}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="weather-note">
                      {meta.weather.note || meta.weather.error || "התאריכים מחוץ לטווח 14 הימים לתחזית חיה."}
                    </p>
                  )}
                </div>
              )}

              {meta.sports?.ticket_links?.length > 0 && (
                <div className="meta-card">
                  <div className="meta-card-title">
                    <span>🏟️ אירועי ספורט וכרטיסים</span>
                    <span>Live Search</span>
                  </div>
                  <div className="ticket-links-list">
                    {meta.sports.ticket_links.slice(0, 3).map((link, idx) => (
                      <a
                        key={idx}
                        href={link.url}
                        target="_blank"
                        rel="noreferrer"
                        className="ticket-link-item"
                      >
                        <span className="ticket-link-title">{link.title}</span>
                        <span>↗</span>
                      </a>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Itinerary & Concierge Chat Feed */}
          {messages.length > 0 && (
            <div className="chat-feed">
              {messages.map((msg, idx) => (
                <article key={idx} className={`msg-card ${msg.role}`}>
                  <div className="msg-role">
                    {msg.role === "assistant"
                      ? idx === 0
                        ? "🤖 תוכנית הטיול שלך"
                        : "🤖 קונסיירז' AI"
                      : "👤 אתה"}
                  </div>

                  {msg.tools && msg.tools.length > 0 && (
                    <div className="tools-used-bar">
                      {msg.tools.map((t, tIdx) => (
                        <span className="tool-tag" key={tIdx}>
                          🔧 {t.tool}
                        </span>
                      ))}
                    </div>
                  )}

                  {msg.role === "assistant" ? (
                    <div className="markdown-body">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>
                        {msg.content}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <div>{msg.content}</div>
                  )}
                </article>
              ))}

              {isChatting && (
                <div className="loading-box">
                  <div className="spinner" />
                  <span>הקונסיירז' בודק מול הכלים ומנסח תשובה...</span>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>
          )}

          {/* Follow-up Concierge Chat Bar */}
          {sessionId && !isPlanning && (
            <div className="chat-composer-card">
              <div className="quick-prompts">
                {QUICK_FOLLOWUPS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    className="quick-btn"
                    disabled={isChatting}
                    onClick={() => sendConciergeMessage(q)}
                  >
                    {q}
                  </button>
                ))}
              </div>
              <form className="chat-form" onSubmit={handleChatSubmit}>
                <input
                  type="text"
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder="שאל את הקונסיירז' (מסעדות, שינוי יום, חנויות, תחבורה)..."
                  disabled={isChatting}
                />
                <button type="submit" disabled={isChatting || !chatInput.trim()}>
                  שלח
                </button>
              </form>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}