# 🚛 Spotter Backend - Weather-Aware Truck Routing API

Django REST Framework backend that provides route analysis with real-time weather risk assessment.

## 🔗 Links

- **Live API**: https://spotter-backend-ten.vercel.app
- **Frontend Repo**: https://github.com/TechMussab/spotter-frontend
- **Health Check**: https://spotter-backend-ten.vercel.app/api/health/

---

## 🛠️ Tech Stack

| Component | Technology |
|-----------|------------|
| Framework | Django 5.x |
| API | Django REST Framework |
| Geocoding | Nominatim (OpenStreetMap) |
| Routing | OSRM (Open Source Routing Machine) |
| Weather | Open-Meteo (Free, no API key) |
| Deployment | Vercel (Serverless) |

---

## 🚀 Local Setup

### Prerequisites
- Python 3.11+

### Installation

```bash
# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Copy environment file
cp .env.example .env

# Run migrations
python manage.py migrate

# Start development server
python manage.py runserver
```

Backend runs at: **http://localhost:8000**

---

## 📡 API Endpoints

### Health Check
```
GET /api/health/
```
```json
{"status": "ok"}
```

### Route Analysis
```
POST /api/routes/analyze/
Content-Type: application/json

{
  "origin": "Denver, CO",
  "destination": "Kansas City, MO",
  "departure_datetime": "2024-01-15T08:00:00",
  "load_weight_lbs": 45000,
  "sample_interval_miles": 25
}
```

**Parameters:**
| Field | Type | Required | Description |
|-------|------|----------|-------------|
| origin | string | Yes | Starting location |
| destination | string | Yes | End location |
| departure_datetime | ISO 8601 | Yes | Departure time (within 7 days) |
| load_weight_lbs | integer | Yes | Load weight (0–80,000 lbs) |
| sample_interval_miles | 10\|25\|50 | Yes | Checkpoint spacing |

**Response includes:**
- 3 route options with geometry
- Weather checkpoints along each route
- Risk assessment per checkpoint
- Route scoring and recommendation
- 48-hour weather heatmap grid

---

## 📁 Project Structure

```
backend/
├── core/                   # Django project settings
│   ├── settings.py         # Configuration
│   ├── urls.py             # Root URL config
│   └── wsgi.py             # WSGI application
├── routing/                # Main application
│   ├── services/           # Business logic
│   │   ├── geocoding.py    # Nominatim integration
│   │   ├── routing_engine.py  # OSRM integration
│   │   ├── weather_service.py # Open-Meteo integration
│   │   ├── risk_engine.py  # Risk classification
│   │   ├── route_scorer.py # Mileage aggregation
│   │   ├── recommender.py  # Route ranking
│   │   ├── heatmap_service.py # 48-hour grid builder
│   │   └── checkpoints.py  # Route sampling
│   ├── views.py            # API endpoints
│   ├── serializers.py      # Request validation
│   └── tests/              # Unit tests
├── requirements.txt        # Python dependencies
├── vercel.json             # Vercel deployment config
└── manage.py               # Django CLI
```

---

## 🧪 Running Tests

```bash
# Run all tests
python manage.py test routing.tests -v 2

# Run specific test class
python manage.py test routing.tests.RiskEngineWindThresholdTests

# Run with coverage
pip install coverage
coverage run manage.py test routing.tests
coverage report
```

---

## ⚠️ Risk Classification

### Weather Thresholds
| Risk Level | Wind (mph) | Rain (in/hr) | Snow (in/hr) |
|------------|------------|--------------|--------------|
| 🟢 Low | < 25 | < 0.10 | < 0.5 |
| 🟡 Moderate | 25–34 | 0.10–0.25 | 0.5–1.0 |
| 🟠 High | 35–44 | 0.25–0.50 | 1.0–2.0 |
| 🔴 Severe | 45–54 | 0.50–1.00 | 2.0–3.0 |
| 🟣 No Travel | ≥ 55 | > 1.00 | > 3.0 |

### Load Weight Rules
| Wind | Load Weight | Result |
|------|-------------|--------|
| ≥ 55 mph | Any | No Travel |
| 45–54 mph | > 30,000 lbs | No Travel |
| 35–44 mph | > 40,000 lbs | Escalate to Severe |

---

## 🌐 Deployment (Vercel)

The backend is deployed on Vercel as a serverless function.

### Environment Variables (Vercel Dashboard)
```
DJANGO_SECRET_KEY=your-secret-key
DJANGO_DEBUG=False
CORS_ALLOWED_ORIGINS=https://your-frontend-domain.vercel.app
```

### Deploy
```bash
# Install Vercel CLI
npm i -g vercel

# Deploy
vercel --prod
```

---

## 📄 License

MIT License
