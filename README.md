SmartSheet Desktop is a dependency-free Python/tkinter spreadsheet that combines a real formula engine with AI web research. Type items into the sheet, set a "Category by" rule, and the AI fills separate rows and columns with detailed, categorized facts and sources.
Features:
- Editable grid with cell addressing, formula bar and inline editing
- Formula engine with SUM, AVERAGE, IF, text/math functions and volatile NOW, TODAY, RAND, RANDBETWEEN
- AI cell functions: =ASK(), =RESEARCH(), =SEARCH(), =ENRICH(), =AI(), =WEB()
- Atomic one-fact-per-row output: Category | Item | Field | Value | Source
- Parallel web search, response caching, category filters and three sheet tabs
- CSV import/export, save/open sessions, light/dark theme, keyboard shortcuts
Run with python app.py (or double-click start.bat). Copy config.example.json to config.json and add an OpenAI-compatible API key (e.g. Groq) — config.json is gitignored so secrets stay local.
