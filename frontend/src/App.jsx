import { useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
const COMPACT_LAYOUT_QUERY = "(max-width: 1023px)";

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

const markdownComponents = {
  table({ children }) {
    return (
      <div className="table-scroll">
        <table>{children}</table>
      </div>
    );
  },
};

function formatDateOffset(daysFromToday) {
  const d = new Date();
  d.setDate(d.getDate() + daysFromToday);
  return d.toISOString().split("T")[0];
}

function isCompactLayout() {
  return window.matchMedia(COMPACT_LAYOUT_QUERY).matches;
}

export default function App() {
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

  const [sessionId, setSessionId] = useState(null);
  const [meta, setMeta] = useState({});
  const [messages, setMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [isPlanning, setIsPlanning] = useState(false);
  const [isChatting, setIsChatting] = useState(false);
  const [error, setError] = useState("");
  const [plannerOpen, setPlannerOpen] = useState(true);

  const chatEndRef = useRef(null);
  const workspaceRef = useRef(null);
  const revealResultsRef = useRef(false);

  const hasTripContext = isPlanning || messages.length > 0 || Boolean(sessionId);

  useEffect(() => {
    if (messages.length > 1) {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages]);

  useEffect(() => {
    fetch(`${API_BASE}/health`).catch(() => {});
  }, []);

  useEffect(() => {
    if (!revealResultsRef.current || plannerOpen) return;
    revealResultsRef.current = false;
    workspaceRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [plannerOpen, isPlanning]);

  function toggleInterest(id) {
    setInterests((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  function collapsePlannerForResults() {
    if (!isCompactLayout()) return;
    revealResultsRef.current = true;
    setPlannerOpen(false);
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
    collapsePlannerForResults();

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
      setPlannerOpen(true);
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

  const hasMetaCards =
    meta.flight?.skyscanner_url ||
    meta.weather ||
    meta.sports?.ticket_links?.length > 0;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            ✈
          </span>
          <div className="brand-copy">
            <h1>AI Travel Concierge</h1>
            <p>סוכן תכנון טיולים מבוסס MCP + נתוני זמן אמת</p>
          </div>
        </div>
        {meta.model_used ? (
          <div className="header-badge" dir="ltr">
            ⚡ {meta.provider?.toUpperCase()} · {meta.model_used}
          </div>
        ) : (
          <div className="header-badge" dir="ltr">
            MCP Agent Ready
          </div>
        )}
      </header>

      <main className="app-grid">
        <section
          className={`planner-card ${plannerOpen ? "is-open" : "is-collapsed"}`}
          aria-label="הגדרות הטיול"
        >
          <button
            type="button"
            className="planner-summary"
            onClick={() => setPlannerOpen(true)}
          >
            <span className="planner-summary-text">
              <span className="planner-summary-kicker">Edit Trip</span>
              <span className="bidi-ltr planner-summary-route">
                {origin.trim() || "Origin"} ⇄ {destination.trim() || "Destination"}
              </span>
              {isPlanning ? (
                <span className="planner-summary-status">מתכנן את הטיול…</span>
              ) : (
                <span className="bidi-ltr planner-summary-meta">
                  {startDate} – {endDate} · {budget} {currency}
                </span>
              )}
            </span>
            <span className="planner-edit-label">ערוך חיפוש</span>
          </button>

          <div className="planner-body">
            <div className="planner-heading">
              <h2>הגדרות הטיול</h2>
              {hasTripContext && (
                <button
                  type="button"
                  className="show-results-btn"
                  onClick={() => setPlannerOpen(false)}
                >
                  הצג תוצאות
                </button>
              )}
            </div>

            <form onSubmit={handlePlanTrip}>
              <div className="form-row">
                <div className="form-group">
                  <label htmlFor="origin">מוצא</label>
                  <input
                    id="origin"
                    type="text"
                    value={origin}
                    onChange={(e) => setOrigin(e.target.value)}
                    placeholder="Tel Aviv"
                    autoComplete="off"
                    required
                  />
                </div>
                <div className="form-group">
                  <label htmlFor="destination">יעד (עיר באנגלית)</label>
                  <input
                    id="destination"
                    type="text"
                    value={destination}
                    onChange={(e) => setDestination(e.target.value)}
                    placeholder="Barcelona / Rome / Tokyo"
                    autoComplete="off"
                    required
                  />
                </div>
              </div>

              <div className="form-row">
                <div className="form-group">
                  <label htmlFor="start-date">תאריך התחלה</label>
                  <input
                    id="start-date"
                    type="date"
                    dir="ltr"
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    required
                  />
                </div>
                <div className="form-group">
                  <label htmlFor="end-date">תאריך חזרה</label>
                  <input
                    id="end-date"
                    type="date"
                    dir="ltr"
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    required
                  />
                </div>
              </div>

              <div className="form-group">
                <label htmlFor="budget">תקציב כולל</label>
                <div className="budget-combo">
                  <input
                    id="budget"
                    type="number"
                    dir="ltr"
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
                <label htmlFor="vibe">אופי הטיול</label>
                <select id="vibe" value={vibe} onChange={(e) => setVibe(e.target.value)}>
                  <option value="Balanced (City + Nature)">מאוזן (עיר + טבע)</option>
                  <option value="Fast-paced City Explorer">עירוני וקצב מהיר</option>
                  <option value="Nature & Outdoor Adventure">טבע וטיולים</option>
                  <option value="Food, Culture & Chill">אוכל, תרבות ורגוע</option>
                </select>
              </div>

              <div className="form-group">
                <span className="field-label" id="interests-label">
                  תחומי עניין
                </span>
                <div className="chips-wrap" role="group" aria-labelledby="interests-label">
                  {INTEREST_OPTIONS.map((opt) => {
                    const active = interests.includes(opt.id);
                    return (
                      <button
                        type="button"
                        key={opt.id}
                        className={`chip ${active ? "active" : ""}`}
                        aria-pressed={active}
                        onClick={() => toggleInterest(opt.id)}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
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
                  <label htmlFor="drive-range">טווח נסיעה יומי מקסימלי</label>
                  <select
                    id="drive-range"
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
                <label htmlFor="notes">הערות נוספות (אופציונלי)</label>
                <textarea
                  id="notes"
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
                {isPlanning ? "הסוכן מתכנן את הטיול..." : "בנה מסלול עם AI"}
              </button>
            </form>
          </div>
        </section>

        <section className="workspace" ref={workspaceRef} aria-live="polite">
          {error && (
            <div className="error-banner" role="alert">
              <span className="error-mark" aria-hidden="true">
                !
              </span>
              <p>{error}</p>
            </div>
          )}

          {!isPlanning && messages.length === 0 && (
            <div className="welcome-box">
              <p className="eyebrow">Travel Concierge</p>
              <h2>מתכנן הטיולים החכם שלך מוכן</h2>
              <p>
                מלא את פרטי הטיול ולחץ על הכפתור. הסוכן יתחבר אוטומטית לשרת ה-MCP,
                ישלוף נתוני אמת ויבנה לך תוכנית יום-אחר-יום עם תקציב מותאם.
              </p>
              <div className="feature-pills">
                <div className="feature-pill">
                  <strong>תחזית חיה</strong>
                  <span>התאמת ימי טיול וטבע למזג האוויר הצפוי מ-Open-Meteo</span>
                </div>
                <div className="feature-pill">
                  <strong>קישורי טיסה</strong>
                  <span>חילוץ קישור Skyscanner מדויק לתאריכים והערכת מחיר</span>
                </div>
                <div className="feature-pill">
                  <strong>ספורט וכרטיסים</strong>
                  <span>חיפוש משחקים חיים וקישורי כרטיסים בזמן אמת</span>
                </div>
              </div>
            </div>
          )}

          {isPlanning && (
            <div className="planning-state">
              <div className="loading-box">
                <div className="spinner" aria-hidden="true" />
                <div>
                  <strong>הסוכן בפעולה...</strong>
                  <p>
                    מתחבר לשרת ה-MCP, בודק תחזית מזג אוויר, טיסות, משחקים וכרטיסים
                    (כ-15–30 שניות).
                  </p>
                </div>
              </div>
              <div className="skeleton-stack" aria-hidden="true">
                <div className="skeleton-card">
                  <span className="sk-line sk-short" />
                  <span className="sk-line sk-title" />
                  <span className="sk-pill" />
                </div>
                <div className="skeleton-card">
                  <span className="sk-line sk-short" />
                  <div className="sk-tiles">
                    <span />
                    <span />
                    <span />
                    <span />
                  </div>
                </div>
                <div className="skeleton-card skeleton-itinerary">
                  <span className="sk-line sk-short" />
                  <span className="sk-line" />
                  <span className="sk-line" />
                  <span className="sk-line sk-mid" />
                  <span className="sk-line" />
                  <span className="sk-line sk-mid" />
                </div>
              </div>
            </div>
          )}

          {hasMetaCards && (
            <div className="meta-grid">
              {meta.flight?.skyscanner_url && (
                <article className="meta-card meta-card--flight">
                  <div className="meta-card-title">
                    <span>טיסות לתאריכים שנבחרו</span>
                    <span className="meta-source" dir="ltr">
                      MCP Tool
                    </span>
                  </div>
                  <div className="flight-route" dir="ltr">
                    <span>{meta.flight.origin}</span>
                    <span className="flight-arrow" aria-hidden="true">
                      ⇄
                    </span>
                    <span>{meta.flight.destination}</span>
                  </div>
                  <a
                    href={meta.flight.skyscanner_url}
                    target="_blank"
                    rel="noreferrer"
                    className="skyscanner-link"
                  >
                    בדוק מחירים ב-Skyscanner
                    <span className="bidi-ltr" aria-hidden="true">
                      ↗
                    </span>
                  </a>
                </article>
              )}

              {meta.sports?.ticket_links?.length > 0 && (
                <article className="meta-card meta-card--sports">
                  <div className="meta-card-title">
                    <span>אירועי ספורט וכרטיסים</span>
                    <span className="meta-source" dir="ltr">
                      Live Search
                    </span>
                  </div>
                  <div className="ticket-links-list">
                    {meta.sports.ticket_links.slice(0, 3).map((link, idx) => (
                      <a
                        key={idx}
                        href={link.url}
                        target="_blank"
                        rel="noreferrer"
                        className="ticket-link-item"
                        dir="ltr"
                      >
                        <span className="ticket-link-title">{link.title}</span>
                        <span className="bidi-ltr ticket-arrow" aria-hidden="true">
                          ↗
                        </span>
                      </a>
                    ))}
                  </div>
                </article>
              )}

              {meta.weather && (
                <article className="meta-card meta-card--weather">
                  <div className="meta-card-title">
                    <span className="meta-card-heading">
                      <span>מזג אוויר</span>
                      <span className="bidi-ltr weather-city">
                        {meta.weather.city || destination}
                      </span>
                    </span>
                    <span className="meta-source" dir="ltr">
                      Open-Meteo
                    </span>
                  </div>
                  {Array.isArray(meta.weather.forecast) &&
                  meta.weather.forecast.length > 0 ? (
                    <div className="weather-days">
                      {meta.weather.forecast.map((day) => (
                        <div className="weather-day" key={day.date}>
                          <strong className="bidi-ltr">{String(day.date || "").slice(5)}</strong>
                          <div className="bidi-ltr weather-temp">
                            {Math.round(day.temp_min_c)}°–{Math.round(day.temp_max_c)}°C
                          </div>
                          <div className="weather-detail">
                            <span className="bidi-ltr">💧 {day.rain_chance_pct}%</span>
                            <span className="weather-condition">{day.condition}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="weather-note">
                      {meta.weather.note ||
                        meta.weather.error ||
                        "התאריכים מחוץ לטווח 14 הימים לתחזית חיה."}
                    </p>
                  )}
                </article>
              )}
            </div>
          )}

          {messages.length > 0 && (
            <div className="chat-feed">
              {messages.map((msg, idx) => (
                <article key={idx} className={`msg-card ${msg.role}`}>
                  <div className="msg-role">
                    {msg.role === "assistant"
                      ? idx === 0
                        ? "תוכנית הטיול שלך"
                        : "קונסיירז' AI"
                      : "אתה"}
                  </div>

                  {msg.tools && msg.tools.length > 0 && (
                    <div className="tools-used-bar">
                      {msg.tools.map((t, tIdx) => (
                        <span className="tool-tag" key={tIdx} dir="ltr">
                          {t.tool}
                        </span>
                      ))}
                    </div>
                  )}

                  {msg.role === "assistant" ? (
                    <div className="markdown-body">
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={markdownComponents}
                      >
                        {msg.content}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <div className="user-text">{msg.content}</div>
                  )}
                </article>
              ))}

              {isChatting && (
                <div className="loading-box loading-box--chat">
                  <div className="spinner" aria-hidden="true" />
                  <span>הקונסיירז' בודק מול הכלים ומנסח תשובה...</span>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>
          )}

          {sessionId && !isPlanning && (
            <div className="chat-composer-card">
              <div className="quick-prompts" aria-label="הצעות להמשך">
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
                  aria-label="הודעה לקונסיירז'"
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
