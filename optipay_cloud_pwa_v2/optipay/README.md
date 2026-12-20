# OptiPay — Combinatorial Payment Optimizer

אפליקציית Full-Stack ומנוע אופטימיזציה (MILP) לניהול ארנק חכם של גיפטקארדים, שוברים, קופונים, כרטיסי אשראי ומועדוני צרכנות בשוק הישראלי.

במקום שהמשתמש יזין ידנית רשימות חנויות מכבדות, המערכת מבוססת על **מאגר דאטה פנימי (Global Catalog)** המיוצג כגרף דו-צדדי $G=(C,M,E)$ בין 18 תבניות כרטיסים/שוברים ל-107 רשתות ישראליות (959 קשתות התאמה כולל חריגי אונליין/סניף פיזי).

---

## מבנה הפרויקט וחלוקת אחריות (5 סטודנטים)

```text
optipay/
├── solver/                    # סטודנט 1: מנוע אופטימיזציה MILP (Google OR-Tools)
│   ├── models.py              # חוזי Pydantic למנוע ופירוק הניקוד
│   ├── liquidity.py           # נזילות גלובלית ואישית מחושבת אוטומטית מהגרף
│   ├── milp_solver.py         # פותר MILP לפיצול תשלום, תפוגה, Dust, כפל, תקרות וארביטראז'
│   ├── lookahead_solver.py    # אופטימיזציה רב-תקופתית משותפת ל-2–5 קניות
│   └── benchmarks.py          # השוואה כמותית מול Greedy, FIFO-Expiry וברירת מחדל
├── backend/                   # סטודנט 2: שרת FastAPI, מסד נתונים ואינטגרציה
│   ├── main.py                # כל ה-Endpoints + הגשת Swagger ו-Frontend
│   ├── db_models.py           # סכמת SQLAlchemy מופרדת (Global Catalog + User Wallet)
│   ├── schema.sql             # DDL מלא ל-PostgreSQL כולל pg_trgm
│   ├── seed_db.py             # טעינה אידמפוטנטית של הקטלוג + משתמש דמו מוכן להדגמה
│   ├── auth.py                # אימות JWT + PBKDF2
│   └── services/
│       ├── payment_orchestrator.py  # תזמור DB + Solver + Cart-Padding + עדכון יתרות אטומי
│       └── search_service.py        # חיפוש Autocomplete Fuzzy בעברית/אנגלית
├── data/                      # סטודנט 3: מאגר השוק הישראלי, ETL ומחולל דאטה
│   ├── catalog_seed.json      # 107 רשתות, 18 תבניות, 959 קשתות, חוקי כפל ו-11 הצעות מועדונים
│   ├── catalog_loader.py      # מבנה נתונים CatalogGraph
│   ├── scraper_etl.py         # הוכחת היתכנות Scraper + Upsert אידמפוטנטי
│   └── synthetic_generator.py # מחולל ארנקים ותרחישי קנייה ל-Benchmarks
├── ingestion/                 # סטודנט 4: קליטה חכמה (SMS/OCR), רגישות ו-Explainability
│   ├── entity_resolution.py   # התאמת שמות עברית/אנגלית לתבניות הקטלוג
│   ├── sms_parser.py          # פרסר SMS היברידי (Regex ישראלי + Hook ל-LLM) עם Confidence
│   ├── ocr_parser.py          # מודול OCR לצילומי מסך
│   ├── cart_padding.py        # התראת השלמת סל (ניתוח רגישות סביב מינימום קופון)
│   └── explainability.py      # תרגום החלטת ה-Solver להסבר אנושי בעברית
├── frontend/                  # סטודנט 5: ממשק משתמש RTL מלא בעברית
│   ├── static_app/index.html  # אפליקציית SPA שלמה (מוגשת ישירות ב-/) ללא צורך ב-Build
│   └── src/                   # שלד React + Vite למי שרוצה לפתח ב-React
├── tests/                     # בדיקות יחידה ואינטגרציה מקצה לקצה
├── docs/                      # תוצאות Benchmarks וגרפים למצגת
├── docker-compose.yml         # הרמה מלאה של PostgreSQL 16 + Backend
├── run_local.py               # הרצה מקומית מיידית בפקודה אחת (SQLite)
└── run_benchmarks.py          # הרצת Benchmarks וייצוא גרף למצגת
```

---

## הרצה מהירה (לוקאלית, ללא Docker — תוך דקה)

```bash
cd optipay
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r backend/requirements.txt
python run_local.py
```

* **האפליקציה המלאה (עברית RTL):** `http://localhost:8000`
* **תיעוד API אינטראקטיבי (Swagger):** `http://localhost:8000/docs`
* **חשבון דמו מוכן מראש (נטען אוטומטית):** `demo@optipay.co.il` / `optipay123`

---

## הרצה עם Docker Compose (PostgreSQL 16 + FastAPI)

```bash
cd optipay
docker compose up --build
```

---

## הרצת בדיקות ו-Benchmarks למצגת

```bash
# הרצת כל הבדיקות (Solver, Ingestion, Catalog/ETL, ו-FastAPI E2E)
pytest -v

# הפקת טבלת השוואה וגרף PNG למצגת (נשמר ב-docs/benchmark_results.png)
python run_benchmarks.py
```

---

## תרחישי הדגמה מומלצים להצגה בסדנה

1. **פיצול תשלום + ארביטראז' מועדון (Terminal X, אונליין, 340 ₪):**
   ה-Solver משלב קופון 50 ₪ + Dream Card שפג בעוד 9 ימים + הצעת ארביטראז' מהייטקזון, תוך שמירה על ה-BuyMe ALL הנזיל.
2. **התראת השלמת סל — Cart-Padding (Terminal X, אונליין, 185 ₪):**
   המערכת מזהה שהוספת פריט ב-15 ₪ פותחת את קופון ה-50 ₪ מעל 200 ₪ ומקטינה את העלות נטו ב-35 ₪.
3. **סינון אונליין מול סניף פיזי (סופר-פארם / שופרסל / Terminal X):**
   החלפת מתג הערוץ מסננת בזמן אמת שוברים שתקפים רק בסניף פיזי.
4. **קליטה חכמה מ-SMS (בלשונית "הארנק שלי"):**
   לחיצה על אחת מהדוגמאות ממלאת אוטומטית את הטופס כולל Entity Resolution לקטלוג וציוני ביטחון לכל שדה.
5. **תכנון רב-תקופתי — Lookahead (בלשונית "תכנון קניות"):**
   פתרון משותף של 3 קניות שמונע בזבוז מוקדם של שובר גמיש.
