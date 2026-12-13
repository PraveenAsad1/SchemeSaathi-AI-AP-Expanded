SCHEMESAATHI AI – UPDATED PROJECT

1. Install Python 3.10+.
2. Open PowerShell in this project folder.
3. Install dependencies:
   py -m pip install -r requirements.txt
4. Configure keys. EASIEST: copy ".env.example" to ".env" (same folder as app.py),
   open it in Notepad and fill in your values (AI API key, admin email/password,
   secret key). OR set them in the same PowerShell window:
   $env:ANTHROPIC_API_KEY="your-api-key"
   $env:ADMIN_EMAIL="admin@example.com"
   $env:ADMIN_PASSWORD="Choose-A-Strong-Password"
   $env:SECRET_KEY="Set-A-Long-Random-Secret-Key"
5. Start:
   py app.py
6. Open http://127.0.0.1:5000

AI ASSISTANT (API KEY)
The AI Assistant answers any question about schemes using a real AI model. It reads the scheme catalogue on this
website (including schemes added by the admin) and replies in the language the user writes in (English, Telugu,
Hindi, Tenglish). It remembers the earlier messages of the chat.
- Put ONE key in .env: ANTHROPIC_API_KEY (Claude), OPENAI_API_KEY (OpenAI) or GEMINI_API_KEY (Google Gemini).
  Optional: AI_PROVIDER and AI_MODEL to choose the provider/model.
- Restart the app after editing .env. The chat header shows "AI powered" when the key is working.
- If no key is set, or the AI service is unreachable, the assistant automatically falls back to the older
  built-in "basic mode" answers, so the page never breaks.
- The key is read only on the server. It is never sent to the browser. Do not share your .env file.

ADMIN-ADDED SCHEMES ARE PERMANENT
Schemes added from the Admin page are saved in the database AND in data/admin_schemes.json (PDFs stay in uploads/).
If the database is deleted or the project is started fresh, the schemes are restored automatically from
data/admin_schemes.json when the app starts. Keep the data/ and uploads/ folders when you copy the project.

NAVIGATION
The homepage retains the original hero/banner design and top navigation now contains only Admin Login, Login and Register. Explore Schemes, AI Assistant, Eligibility and Benefits are separate pages reached from the homepage quick-action cards (and direct URLs).

SCHEME CATALOGUE
- data/state_schemes.json contains the AP-focused state catalogue and two Telangana examples. It now also has three more Education schemes: PM-Vidyalaxmi (education loan), Central Sector Scholarship for College & University Students (CSSS) and AP Dokka Seethamma Mid-Day Meal (junior colleges). All three work in the Eligibility page too.
- Explore Schemes state filter behaviour:
  * All India: Central Government schemes only.
  * Andhra Pradesh: Central + Andhra Pradesh schemes.
  * Telangana: Central + the two Telangana examples.
- The supplied policy_clauses.jsonl, eligibility_cases.jsonl and applicants.csv datasets are preserved. The six original benchmark scheme groups remain available for policy-clause and eligibility demonstrations.
- Each state catalogue record includes a source URL and verification note. Some entries intentionally say to verify current rules because benefits, amounts and eligibility may change. The catalogue is not an official eligibility decision service.

ADMIN
Admin Login uses ADMIN_EMAIL and ADMIN_PASSWORD environment variables. Admin can upload PDF reference files into data/uploads. Uploading a PDF does not automatically publish its contents. To publish a verified scheme card, add a structured record to data/state_schemes.json. Do not add personal or confidential documents.

IMPORTANT
The homepage Login and Register controls remain front-end demonstration modals; production user authentication and user profiles are not implemented in this build. The admin login is separate. Keep SECRET_KEY and admin credentials private. Use HTTPS and a production WSGI server before public deployment.

v5 CHANGES (ADMIN + USER MODULES)
1. Admin > User Search History (/admin/search-history): every user who has logged in, with logins, searches,
   applied schemes and PDF downloads. Click a name to open /admin/search-history/<id>: what they searched,
   which schemes they opened, PDFs, eligibility checks and AI questions. When a user opens a scheme's
   official link it shows "Applied for this scheme" with the link.
2. Recent Searches / Most Searched Schemes now work. Explore Schemes search was filtering only in the browser,
   so nothing was saved. Searches are now saved (1.2 s after typing stops, Enter, or leaving the box) through
   /api/activity. Typing "kis" -> "kisan samman" is saved as one search. Most Searched also counts detail views.
3. Every admin sidebar module is its own page: /admin/overview, /admin/analytics, /admin/search-history,
   /admin/add-scheme, /admin/users, /admin/assistant-queries, /admin/documents, /admin/login-history.
4. User > My Activity (/my-activity, link in every user page's top menu): searches, schemes searched/opened/
   applied, downloaded PDFs (with "Download again" for eligible schemes), eligibility checks, AI questions.
5. Explore Schemes, Benefits and AI Eligibility Checker share one banner (static/css/page-hero.css for Benefits and
   Eligibility): the homepage India Gate image with a navy overlay and a tricolour edge.
New database table: user_activity (created automatically on start; existing data is kept).
