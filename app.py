import os
import re
import json
import csv
import sqlite3
import secrets

from datetime import datetime
from pathlib import Path
from functools import wraps
from contextlib import contextmanager

from flask import (
    Flask, render_template, request, jsonify,
    redirect, url_for, session, flash
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from werkzeug.utils import secure_filename

from pypdf import PdfReader

# Imported early: it also loads the optional .env file (API keys, admin login).
import ai_client


# ==================================================
# 1. APP CONFIGURATION
# ==================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "schemesaathi-demo-secret-key"
)

app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
INSTANCE = ROOT / "instance"
UPLOAD_FOLDER = ROOT / "uploads"

DATA.mkdir(exist_ok=True)
INSTANCE.mkdir(exist_ok=True)
UPLOAD_FOLDER.mkdir(exist_ok=True)

DB_PATH = INSTANCE / "schemesaathi_users.db"

ADMIN_EMAIL = os.environ.get(
    "ADMIN_EMAIL",
    "admin@schemesaathi.local"
)

ADMIN_PASSWORD = os.environ.get(
    "ADMIN_PASSWORD",
    "Admin@123"
)

ALLOWED_CATEGORIES = [
    "Farmers",
    "Education",
    "Health Care",
    "Women",
    "Household"
]


# ==================================================
# 2. DATABASE CONNECTION
# ==================================================

@contextmanager
def get_db():

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def init_db():

    with get_db() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT DEFAULT 'user',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS login_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                email TEXT,
                login_time TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS scheme_searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                search_query TEXT,
                scheme_id TEXT,
                scheme_name TEXT,
                searched_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS assistant_queries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                category TEXT,
                question TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS eligibility_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                scheme_id TEXT,
                scheme_name TEXT,
                benchmark_label TEXT,
                similarity INTEGER,
                checked_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Per-user activity: scheme detail views, "applied" (official link
        # opened) and downloaded PDFs. Searches stay in scheme_searches.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                activity_type TEXT NOT NULL,
                scheme_id TEXT,
                scheme_name TEXT,
                detail TEXT,
                link_url TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS policy_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT UNIQUE NOT NULL,
                uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS uploaded_schemes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scheme_id TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                state TEXT NOT NULL,
                category TEXT NOT NULL,
                summary TEXT,
                benefits TEXT,
                eligibility TEXT,
                documents TEXT,
                how_to_apply TEXT,
                source_url TEXT,
                pdf_filename TEXT,
                extracted_text TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)


def migrate_users_table():
    """Add approval columns to an existing users table.

    Accounts that already exist are marked 'approved' so current users
    are not locked out. New registrations are saved as 'pending'.
    """
    with get_db() as conn:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(users)")
        }

        if "status" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN status TEXT DEFAULT 'approved'"
            )

        if "decided_at" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN decided_at TEXT"
            )


# Existing database records are preserved.
init_db()
migrate_users_table()


# ==================================================
# 2B. PERMANENT COPY OF ADMIN-ADDED SCHEMES
# ==================================================
# Schemes added by the admin are stored in the database AND mirrored to
# data/admin_schemes.json. If the database is ever recreated (fresh folder,
# deleted instance/ folder, new copy of the project), the schemes are
# restored from the JSON file at start-up, so they never disappear.

ADMIN_SCHEMES_FILE = DATA / "admin_schemes.json"

ADMIN_SCHEME_COLUMNS = [
    "scheme_id", "name", "state", "category", "summary", "benefits",
    "eligibility", "documents", "how_to_apply", "source_url",
    "pdf_filename", "extracted_text", "created_at"
]


def backup_admin_schemes():

    with get_db() as conn:

        rows = conn.execute(
            "SELECT " + ", ".join(ADMIN_SCHEME_COLUMNS)
            + " FROM uploaded_schemes ORDER BY id"
        ).fetchall()

    records = [dict(row) for row in rows]

    # Write to a temporary file first so a crash cannot corrupt the backup.
    temp = ADMIN_SCHEMES_FILE.with_suffix(".tmp")

    temp.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    temp.replace(ADMIN_SCHEMES_FILE)


def restore_admin_schemes():

    if ADMIN_SCHEMES_FILE.exists():

        try:
            saved = json.loads(
                ADMIN_SCHEMES_FILE.read_text(encoding="utf-8")
            )
        except (json.JSONDecodeError, OSError):
            saved = []

        with get_db() as conn:

            for item in saved if isinstance(saved, list) else []:

                if not item.get("scheme_id") or not item.get("name"):
                    continue

                conn.execute(
                    "INSERT OR IGNORE INTO uploaded_schemes ("
                    + ", ".join(ADMIN_SCHEME_COLUMNS)
                    + ") VALUES ("
                    + ", ".join("?" for _ in ADMIN_SCHEME_COLUMNS) + ")",
                    [
                        item.get(col)
                        or (
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            if col == "created_at" else None
                        )
                        for col in ADMIN_SCHEME_COLUMNS
                    ]
                )

                if item.get("pdf_filename"):

                    conn.execute(
                        "INSERT OR IGNORE INTO policy_documents (filename) "
                        "VALUES (?)",
                        (item["pdf_filename"],)
                    )

    # Keep the file in step with the database (also covers schemes that
    # were added before this backup existed).
    backup_admin_schemes()


restore_admin_schemes()


# ==================================================
# 3. PDF TEXT EXTRACTION
# ==================================================

def extract_pdf_text(pdf_path):

    try:

        reader = PdfReader(str(pdf_path))

        pages = []

        for page in reader.pages:

            text = page.extract_text() or ""

            if text.strip():
                pages.append(text)

        return "\n".join(pages).strip()

    except Exception as error:

        print("PDF extraction error:", error)

        return ""


# ==================================================
# 4. SCHEME ID GENERATION
# ==================================================

def make_scheme_id(name):

    value = re.sub(
        r"[^A-Za-z0-9]+",
        "_",
        name.upper()
    )

    return value.strip("_")


# ==================================================
# 5. DATASET LOADING
# ==================================================

def read_jsonl(filename):

    path = DATA / filename

    records = []

    if not path.exists():
        return records

    with path.open(encoding="utf-8") as file:

        for line in file:

            if not line.strip():
                continue

            try:
                records.append(json.loads(line))

            except json.JSONDecodeError:
                continue

    return records


CLAUSES = read_jsonl("policy_clauses.jsonl")

CASES = read_jsonl("eligibility_cases.jsonl")


def read_applicants():

    path = DATA / "applicants.csv"

    if not path.exists():
        return []

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as file:

        return list(csv.DictReader(file))


APPLICANTS = read_applicants()


def read_state_schemes():

    path = DATA / "state_schemes.json"

    if not path.exists():
        return []

    try:

        with path.open(encoding="utf-8") as file:

            data = json.load(file)

        if isinstance(data, list):
            return data

        if isinstance(data, dict):
            return data.get("schemes", [])

    except (json.JSONDecodeError, OSError):
        return []

    return []


STATE_SCHEMES = read_state_schemes()


# ==================================================
# 6. CENTRAL GOVERNMENT SCHEMES
# ==================================================

SCHEME_META = {

    "PMKISAN": {
        "official_url": "https://pmkisan.gov.in/",
        "official_name": "PM-KISAN official portal",
        "documents": "Aadhaar, land ownership records and a bank account seeded for DBT.",
        "how_to_apply": "Farmers may self-register on the PM-KISAN portal or through a Common Service Centre; State nodal officers verify land records.",
        "icon": "🌾",
        "category": "Farmers",
        "summary": (
            "Income support for eligible landholding "
            "farmer families."
        )
    },

    "PMJAY": {
        "official_url": "https://pmjay.gov.in/",
        "official_name": "Ayushman Bharat PM-JAY official portal",
        "documents": "Aadhaar card or ration card for verification at an empanelled hospital's Ayushman Mitra help desk.",
        "how_to_apply": "Visit an empanelled hospital's Ayushman Mitra help desk with your Aadhaar or ration card for verification.",
        "icon": "✚",
        "category": "Health Care",
        "summary": (
            "Health assurance support for eligible households."
        )
    },

    "NSAP_IGNOAPS": {
        "official_url": "https://nsap.nic.in/",
        "official_name": "National Social Assistance Programme (NSAP) portal",
        "documents": "Age proof (Aadhaar, voter ID or school certificate) and BPL certification from the Gram Panchayat/Municipality.",
        "how_to_apply": "Apply through your Gram Panchayat / Municipal office; the pension is paid monthly by DBT to a bank or post office account.",
        "icon": "👵",
        "category": "Household",
        "summary": (
            "Old-age pension support for eligible people "
            "from BPL households."
        )
    },

    "PMAYG": {
        "official_url": "https://pmayg.nic.in/",
        "official_name": "PMAY-G official portal",
        "documents": "Aadhaar, MGNREGA job card number and bank account details.",
        "how_to_apply": "Beneficiaries are selected from the SECC/Awaas+ list after Gram Sabha verification; contact your Gram Panchayat.",
        "icon": "🏠",
        "category": "Household",
        "summary": (
            "Rural housing assistance for eligible households."
        )
    },

    "PMUY": {
        "official_url": "https://www.pmuy.gov.in/",
        "official_name": "PM Ujjwala Yojana official portal",
        "documents": "Aadhaar, BPL/ration card proof and a filled KYC form.",
        "how_to_apply": "Submit the KYC form with Aadhaar and BPL/ration card proof to your nearest LPG distributor.",
        "icon": "🔥",
        "category": "Women",
        "summary": (
            "LPG connection support for eligible adult women "
            "in BPL households."
        )
    },

    "SSY": {
        "official_url": "https://www.indiapost.gov.in/",
        "official_name": "India Post (Sukanya Samriddhi accounts)",
        "documents": "Birth certificate of the girl child, plus ID and address proof of the parent/guardian.",
        "how_to_apply": "Open the account at any post office or authorised bank branch with the girl child's birth certificate and guardian KYC.",
        "icon": "👧",
        "category": "Women",
        "summary": (
            "Small-savings account for an eligible girl child."
        )
    }

}


def get_scheme_name(scheme_id):

    rows = [
        clause for clause in CLAUSES
        if clause.get("scheme_id") == scheme_id
    ]

    if rows:

        return rows[0].get(
            "scheme_name",
            scheme_id
        )

    return scheme_id


SCHEME_NAMES = {
    sid: get_scheme_name(sid)
    for sid in SCHEME_META
}


# ==================================================
# 7. CATEGORY NORMALIZATION
# ==================================================

def normalize_category(scheme):

    if scheme.get("category") in ALLOWED_CATEGORIES:
        return scheme["category"]

    scheme_id = str(
        scheme.get("id", "")
    ).upper()

    original = str(
        scheme.get("category", "")
    ).lower()

    if any(word in scheme_id for word in [
        "FARMER", "ANNADATA", "FISHER"
    ]):
        return "Farmers"

    if any(word in scheme_id for word in [
        "STREE", "WOMEN", "DEEPAM", "PMUY", "SSY"
    ]):
        return "Women"

    if any(word in scheme_id for word in [
        "TALLIKI", "EPASS", "EDUCATION"
    ]):
        return "Education"

    if any(word in scheme_id for word in [
        "VAIDYA", "HEALTH", "PMJAY"
    ]):
        return "Health Care"

    if any(word in scheme_id for word in [
        "BHAROSA", "POVERTY", "PENSION", "PMAY"
    ]):
        return "Household"

    if "agriculture" in original or "farmer" in original:
        return "Farmers"

    if "education" in original or "scholarship" in original:
        return "Education"

    if "health" in original or "medical" in original:
        return "Health Care"

    if "women" in original or "family" in original:
        return "Women"

    if any(word in original for word in [
        "housing",
        "social welfare",
        "pension",
        "household",
        "poverty"
    ]):
        return "Household"

    return "Household"



def _strip_prefix(text):

    return re.sub(
        r"^\s*(Benefit|Documents required|Documents|Definition)\s*:\s*",
        "",
        str(text or "").replace("[SYNTHETIC AMENDMENT]", ""),
        flags=re.I
    ).strip()


def central_details(scheme_id, meta):
    """Build benefits / eligibility / documents / how-to-apply for the
    six central schemes from the policy clauses currently in force."""

    rows = [
        c for c in CLAUSES
        if c.get("scheme_id") == scheme_id
        and not c.get("effective_to")
    ]

    def pick(*types):
        return [
            _strip_prefix(c.get("text", ""))
            for c in rows
            if c.get("clause_type") in types
        ]

    main_first = sorted(
        [c for c in rows if c.get("clause_type") == "benefit"],
        key=lambda c: 0 if str(c.get("clause_id", "")).endswith("-B") else 1
    )

    benefits = " ".join(
        _strip_prefix(c.get("text", "")) for c in main_first
    )

    required = pick("eligibility_criterion")
    excluded = pick("exclusion_criterion")

    eligibility = " ".join(required)

    if excluded:
        eligibility += (
            " Not eligible: " + " ".join(excluded)
        )

    return {
        "benefits": benefits,
        "eligibility": eligibility.strip(),
        "documents": meta.get("documents", ""),
        "how_to_apply": meta.get("how_to_apply", "")
    }


# ==================================================
# 8. COMBINED SCHEME LIST
# ==================================================

def scheme_list():

    result = []

    # A. CENTRAL GOVERNMENT SCHEMES

    for scheme_id, meta in SCHEME_META.items():

        rows = [
            clause for clause in CLAUSES
            if clause.get("scheme_id") == scheme_id
        ]

        details = central_details(scheme_id, meta)

        result.append({

            "id": scheme_id,

            "name": SCHEME_NAMES.get(
                scheme_id,
                scheme_id
            ),

            "state": "Central Government",

            "category": meta["category"],

            "icon": meta["icon"],

            "summary": meta["summary"],

            "clause_count": len(rows),

            "versions": sorted({
                c.get("version", "")
                for c in rows
                if c.get("version")
            }),

            "benefits": details["benefits"],

            "eligibility": details["eligibility"],

            "documents": details["documents"],

            "how_to_apply": details["how_to_apply"],

            "status": (
                "Simplified project policy dataset; "
                "verify official guidelines."
            ),

            "source_url": meta.get("official_url", ""),

            "source_name": meta.get(
                "official_name",
                "Official source"
            )

        })

    # B. EXISTING ANDHRA PRADESH SCHEMES

    for original in STATE_SCHEMES:

        scheme = dict(original)

        state = str(
            scheme.get("state", "")
        ).strip()

        if state.lower() not in ("andhra pradesh", "central government"):
            continue

        scheme_id = str(
            scheme.get(
                "id",
                scheme.get("scheme_id", "")
            )
        )

        result.append({

            **scheme,

            "id": scheme_id,

            "name": scheme.get(
                "name",
                scheme.get("scheme_name", scheme_id)
            ),

            "state": (
                "Central Government"
                if state.lower() == "central government"
                else "Andhra Pradesh"
            ),

            "category": normalize_category(scheme),

            "icon": scheme.get("icon", "📋"),

            "summary": scheme.get(
                "summary",
                "Scheme information is being updated."
            ),

            "benefits": scheme.get("benefits", ""),

            "eligibility": scheme.get("eligibility", ""),

            "documents": scheme.get("documents", ""),

            "how_to_apply": scheme.get("how_to_apply", ""),

            "status": scheme.get(
                "status",
                "Verify current official guidelines."
            ),

            "source_url": scheme.get("source_url", ""),

            "source_name": scheme.get(
                "source_name",
                "Official source"
            )

        })

    # C. NEW SCHEMES ADDED BY ADMIN

    with get_db() as conn:

        new_schemes = conn.execute("""
            SELECT *
            FROM uploaded_schemes
            ORDER BY id DESC
        """).fetchall()

    for row in new_schemes:

        scheme = dict(row)

        result.append({

            "id": scheme["scheme_id"],

            "name": scheme["name"],

            "state": scheme["state"],

            "category": scheme["category"],

            "icon": "📋",

            "summary": scheme["summary"] or "",

            "benefits": scheme["benefits"] or "",

            "eligibility": scheme["eligibility"] or "",

            "documents": scheme["documents"] or "",

            "how_to_apply": scheme["how_to_apply"] or "",

            "status": "Added by administrator",

            "source_url": scheme["source_url"] or "",

            "source_name": "Admin uploaded PDF",

            "pdf_filename": scheme["pdf_filename"] or "",

            "extracted_text": scheme["extracted_text"] or ""

        })

    return result


# ==================================================
# 9. DATABASE ACTIVITY LOGGING
# ==================================================

def match_scheme_for_query(query, schemes=None):
    """Return the scheme that best matches a free-text search, or None."""

    query_lower = str(query or "").strip().lower()

    if len(query_lower) < 2:
        return None

    schemes = schemes if schemes is not None else scheme_list()

    # 1. Name or id contains the full query.
    for scheme in schemes:
        if (query_lower in scheme.get("name", "").lower()
                or query_lower in str(scheme.get("id", "")).lower()):
            return scheme

    # 2. Best word overlap with the scheme name (ignoring small words).
    stop = {"scheme", "yojana", "the", "for", "and", "of", "pm", "ap"}
    words = [
        w for w in re.findall(r"[a-z0-9]+", query_lower)
        if len(w) > 2 and w not in stop
    ]

    if not words:
        return None

    best, best_score = None, 0

    for scheme in schemes:
        name = scheme.get("name", "").lower()
        score = sum(1 for w in words if w in name)
        if score > best_score:
            best, best_score = scheme, score

    return best if best_score else None


def log_scheme_search(query, scheme_id=None):

    query = str(query or "").strip()[:200]

    if not query:
        return

    schemes = scheme_list()

    matched = None

    if scheme_id:
        matched = next(
            (s for s in schemes if str(s.get("id")) == str(scheme_id)),
            None
        )

    if matched is None:
        matched = match_scheme_for_query(query, schemes)

    user_id = session.get("user_id")

    with get_db() as conn:

        # Typing "kis" -> "kisan" -> "kisan samman" should be ONE search,
        # so a refinement of the user's last search (within 2 minutes)
        # updates that row instead of adding a new one.
        last = conn.execute("""
            SELECT id, search_query
            FROM scheme_searches
            WHERE user_id IS ?
              AND searched_at >= datetime('now', '-2 minutes')
            ORDER BY id DESC
            LIMIT 1
        """, (user_id,)).fetchone()

        if last and (
            query.lower().startswith(last["search_query"].lower())
            or last["search_query"].lower().startswith(query.lower())
        ):
            conn.execute("""
                UPDATE scheme_searches
                SET search_query = ?, scheme_id = ?, scheme_name = ?,
                    searched_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                query if len(query) >= len(last["search_query"])
                else last["search_query"],
                matched.get("id") if matched else None,
                matched.get("name") if matched else None,
                last["id"]
            ))
            return

        conn.execute("""
            INSERT INTO scheme_searches
            (user_id, search_query, scheme_id, scheme_name)
            VALUES (?, ?, ?, ?)
        """, (
            user_id,
            query,
            matched.get("id") if matched else None,
            matched.get("name") if matched else None
        ))


ACTIVITY_TYPES = ("view", "apply", "download")


def log_user_activity(activity_type, scheme_id=None, scheme_name=None,
                      detail=None, link_url=None):

    if activity_type not in ACTIVITY_TYPES:
        return

    user_id = session.get("user_id")

    with get_db() as conn:

        # Do not record the same view/apply twice within 10 minutes.
        if activity_type in ("view", "apply"):
            dup = conn.execute("""
                SELECT 1 FROM user_activity
                WHERE user_id IS ? AND activity_type = ? AND scheme_id IS ?
                  AND created_at >= datetime('now', '-10 minutes')
                LIMIT 1
            """, (user_id, activity_type, scheme_id)).fetchone()
            if dup:
                return

        conn.execute("""
            INSERT INTO user_activity
            (user_id, activity_type, scheme_id, scheme_name, detail, link_url)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            user_id, activity_type, scheme_id,
            (scheme_name or "")[:250] or None,
            (detail or "")[:300] or None,
            (link_url or "")[:500] or None
        ))


def get_user_activity(user_id):
    """Everything one user did: searches, views, applies, downloads..."""

    with get_db() as conn:

        searches = conn.execute("""
            SELECT search_query, scheme_id, scheme_name, searched_at
            FROM scheme_searches
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 200
        """, (user_id,)).fetchall()

        activity = conn.execute("""
            SELECT activity_type, scheme_id, scheme_name, detail,
                   link_url, created_at
            FROM user_activity
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 300
        """, (user_id,)).fetchall()

        assistant = conn.execute("""
            SELECT category, question, created_at
            FROM assistant_queries
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 100
        """, (user_id,)).fetchall()

        checks = conn.execute("""
            SELECT scheme_id, scheme_name, benchmark_label, similarity,
                   checked_at
            FROM eligibility_checks
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 100
        """, (user_id,)).fetchall()

        logins = conn.execute("""
            SELECT login_time FROM login_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 20
        """, (user_id,)).fetchall()

    applied_ids = {
        a["scheme_id"] for a in activity if a["activity_type"] == "apply"
    }

    # One row per scheme the user looked at (searched, viewed or applied).
    schemes = {}

    def touch(scheme_id, name, when, kind):
        if not name:
            return
        key = scheme_id or name
        row = schemes.setdefault(key, {
            "scheme_id": scheme_id, "scheme_name": name,
            "last_seen": when, "searched": 0, "viewed": 0,
            "applied": key in applied_ids, "apply_link": None
        })
        row[kind] += 1
        if when and (not row["last_seen"] or when > row["last_seen"]):
            row["last_seen"] = when

    for s in searches:
        touch(s["scheme_id"], s["scheme_name"], s["searched_at"], "searched")

    for a in activity:
        if a["activity_type"] == "view":
            touch(a["scheme_id"], a["scheme_name"], a["created_at"], "viewed")
        elif a["activity_type"] == "apply":
            touch(a["scheme_id"], a["scheme_name"], a["created_at"], "viewed")
            key = a["scheme_id"] or a["scheme_name"]
            if key in schemes:
                schemes[key]["applied"] = True
                schemes[key]["apply_link"] = (
                    schemes[key]["apply_link"] or a["link_url"]
                )

    scheme_rows = sorted(
        schemes.values(), key=lambda r: r["last_seen"] or "", reverse=True
    )

    return {
        "searches": searches,
        "views": [a for a in activity if a["activity_type"] == "view"],
        "applied": [a for a in activity if a["activity_type"] == "apply"],
        "downloads": [a for a in activity if a["activity_type"] == "download"],
        "assistant": assistant,
        "checks": checks,
        "logins": logins,
        "schemes": scheme_rows,
    }


def log_assistant_query(category, question):

    with get_db() as conn:

        conn.execute("""
            INSERT INTO assistant_queries
            (user_id, category, question)
            VALUES (?, ?, ?)
        """, (

            session.get("user_id"),

            category,

            question

        ))


# ==================================================
# 10. AUTHENTICATION DECORATORS
# ==================================================

def user_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if session.get("role") != "user":

            flash("Please login to continue.")

            return redirect(url_for("home"))

        # If the admin rejects a user while they are logged in,
        # the session stops working immediately.
        with get_db() as conn:

            row = conn.execute(
                "SELECT status FROM users WHERE id = ?",
                (session.get("user_id"),)
            ).fetchone()

        if not row or row["status"] != "approved":

            session.clear()

            flash(
                "You are rejected. The admin has not approved your account.",
                "rejected"
            )

            return redirect(url_for("home"))

        return function(*args, **kwargs)

    return wrapper


def csrf_token():

    if "csrf" not in session:

        session["csrf"] = secrets.token_hex(16)

    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


def admin_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if session.get("role") != "admin":

            flash("Admin login required.")

            return redirect(url_for("admin_login"))

        return function(*args, **kwargs)

    return wrapper


# ==================================================
# 11. HOMEPAGE
# ==================================================

@app.route("/")
def home():

    return render_template("index.html")


# ==================================================
# 12. USER REGISTRATION
# ==================================================

@app.route("/register", methods=["POST"])
def register():

    full_name = request.form.get(
        "full_name", ""
    ).strip()

    email = request.form.get(
        "email", ""
    ).strip().lower()

    password = request.form.get(
        "password", ""
    )

    if not full_name or not email or not password:

        flash("Please fill all registration fields.")

        return redirect(url_for("home"))

    if len(password) < 6:

        flash("Password must contain at least 6 characters.")

        return redirect(url_for("home"))

    try:

        with get_db() as conn:

            conn.execute("""
                INSERT INTO users
                (full_name, email, password, role, status, created_at)
                VALUES (?, ?, ?, 'user', 'pending', ?)
            """, (

                full_name,

                email,

                generate_password_hash(password),

                # Older databases have created_at NOT NULL without a
                # default, so the value is always supplied explicitly.
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            ))

        flash(
            "Registration successful! Your details have been sent to the "
            "admin. You can login after the admin approves your account.",
            "success"
        )

    except sqlite3.IntegrityError:

        flash("This email is already registered.")

    return redirect(url_for("home"))


# ==================================================
# 13. USER LOGIN
# ==================================================

@app.route("/login", methods=["POST"])
def login():

    email = request.form.get(
        "email", ""
    ).strip().lower()

    password = request.form.get(
        "password", ""
    )

    with get_db() as conn:

        user = conn.execute("""
            SELECT *
            FROM users
            WHERE email = ? AND role = 'user'
        """, (email,)).fetchone()

        if user and check_password_hash(
            user["password"],
            password
        ):

            status = user["status"] or "approved"

            if status == "rejected":

                flash(
                    "You are rejected. The admin has not approved "
                    "your registration.",
                    "rejected"
                )

                return redirect(url_for("home"))

            if status == "pending":

                flash(
                    "Your account is waiting for admin approval. "
                    "Please try again later.",
                    "pending"
                )

                return redirect(url_for("home"))

            session.clear()

            session["user_id"] = user["id"]

            session["user_name"] = user["full_name"]

            session["role"] = "user"

            conn.execute("""
                INSERT INTO login_history
                (user_id, email)
                VALUES (?, ?)
            """, (
                user["id"],
                email
            ))

            flash("Login successful. Welcome!", "success")

            # UPDATED:
            # Successful user login opens Explore Schemes.
            return redirect(url_for("home"))

    flash("Invalid email or password.", "error")

    return redirect(url_for("home"))


# ==================================================
# 14. USER LOGOUT
# ==================================================

@app.route("/logout")
def logout():

    session.clear()

    flash("You have been logged out.")

    return redirect(url_for("home"))


# ==================================================
# 15. ADMIN LOGIN
# ==================================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        if (

            email == ADMIN_EMAIL.lower()

            and secrets.compare_digest(
                password,
                ADMIN_PASSWORD
            )

        ):

            session.clear()

            session["role"] = "admin"

            session["admin_email"] = ADMIN_EMAIL

            flash("Admin login successful.")

            return redirect(url_for("admin"))

        flash("Invalid admin email or password.")

    return render_template("admin_login.html")


# ==================================================
# 16. ADMIN DASHBOARD WITH ANALYTICS
# ==================================================

ADMIN_PAGES = {
    "overview": "Overview",
    "analytics": "Analytics",
    "search-history": "User Search History",
    "add-scheme": "Add New Scheme",
    "users": "Registered Users",
    "assistant-queries": "AI Queries",
    "documents": "Documents",
    "login-history": "Login History",
}


def admin_counts(conn):

    def one(sql):
        return conn.execute(sql).fetchone()[0]

    return {
        "total_searches": one("SELECT COUNT(*) FROM scheme_searches"),
        "total_assistant_queries": one(
            "SELECT COUNT(*) FROM assistant_queries"),
        "total_eligibility_checks": one(
            "SELECT COUNT(*) FROM eligibility_checks"),
        "total_applied": one(
            "SELECT COUNT(*) FROM user_activity "
            "WHERE activity_type = 'apply'"),
        "total_downloads": one(
            "SELECT COUNT(*) FROM user_activity "
            "WHERE activity_type = 'download'"),
        "eligible_benchmark_matches": one("""
            SELECT COUNT(*)
            FROM eligibility_checks
            WHERE LOWER(COALESCE(benchmark_label, '')) LIKE '%eligible%'
              AND LOWER(COALESCE(benchmark_label, ''))
                  NOT LIKE '%ineligible%'
              AND LOWER(COALESCE(benchmark_label, ''))
                  NOT LIKE '%not eligible%'
              AND LOWER(COALESCE(benchmark_label, ''))
                  NOT LIKE '%not_eligible%'
        """),
    }


def admin_search_insights(conn, limit=10):
    """Most searched schemes (searches + detail views) and recent searches."""

    most_searched = conn.execute("""
        SELECT scheme_name,
               SUM(searches) AS search_count,
               SUM(views) AS view_count,
               SUM(searches) + SUM(views) AS total
        FROM (
            SELECT scheme_id, scheme_name, 1 AS searches, 0 AS views
            FROM scheme_searches
            WHERE scheme_name IS NOT NULL
            UNION ALL
            SELECT scheme_id, scheme_name, 0, 1
            FROM user_activity
            WHERE activity_type IN ('view', 'apply')
              AND scheme_name IS NOT NULL
        )
        GROUP BY COALESCE(scheme_id, scheme_name)
        ORDER BY total DESC, scheme_name
        LIMIT ?
    """, (limit,)).fetchall()

    recent_searches = conn.execute("""
        SELECT s.search_query, s.scheme_name, s.searched_at,
               s.user_id, u.full_name
        FROM scheme_searches s
        LEFT JOIN users u ON u.id = s.user_id
        ORDER BY s.id DESC
        LIMIT ?
    """, (limit,)).fetchall()

    most_applied = conn.execute("""
        SELECT scheme_name, COUNT(DISTINCT user_id) AS user_count
        FROM user_activity
        WHERE activity_type = 'apply' AND scheme_name IS NOT NULL
        GROUP BY COALESCE(scheme_id, scheme_name)
        ORDER BY user_count DESC
        LIMIT ?
    """, (limit,)).fetchall()

    return most_searched, recent_searches, most_applied


def admin_chart_data(conn, days=14):
    """Everything the admin graphs need, as plain JSON-friendly data."""

    from datetime import timedelta, timezone

    today = datetime.now(timezone.utc).date()
    day_list = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    keys = [d.isoformat() for d in day_list]
    labels = [d.strftime("%d %b") for d in day_list]

    def per_day(sql):
        counts = {k: 0 for k in keys}
        for row in conn.execute(sql, (keys[0],)).fetchall():
            if row[0] in counts:
                counts[row[0]] = row[1]
        return [counts[k] for k in keys]

    trend = {
        "labels": labels,
        "searches": per_day("""
            SELECT substr(searched_at, 1, 10) d, COUNT(*) FROM scheme_searches
            WHERE substr(searched_at, 1, 10) >= ? GROUP BY d"""),
        "assistant": per_day("""
            SELECT substr(created_at, 1, 10) d, COUNT(*) FROM assistant_queries
            WHERE substr(created_at, 1, 10) >= ? GROUP BY d"""),
        "eligibility": per_day("""
            SELECT substr(checked_at, 1, 10) d, COUNT(*) FROM eligibility_checks
            WHERE substr(checked_at, 1, 10) >= ? GROUP BY d"""),
        "logins": per_day("""
            SELECT substr(login_time, 1, 10) d, COUNT(*) FROM login_history
            WHERE substr(login_time, 1, 10) >= ? GROUP BY d"""),
    }

    ai_categories = [
        {"label": (r[0] or "General"), "value": r[1]}
        for r in conn.execute("""
            SELECT category, COUNT(*) FROM assistant_queries
            GROUP BY category ORDER BY COUNT(*) DESC""").fetchall()
    ]

    eligibility_by_scheme = [
        {"label": r[0], "value": r[1]}
        for r in conn.execute("""
            SELECT scheme_name, COUNT(*) FROM eligibility_checks
            WHERE scheme_name IS NOT NULL
            GROUP BY COALESCE(scheme_id, scheme_name)
            ORDER BY COUNT(*) DESC LIMIT 8""").fetchall()
    ]

    results = {"Eligible": 0, "Not eligible": 0}
    for (label,) in conn.execute(
            "SELECT benchmark_label FROM eligibility_checks").fetchall():
        text = (label or "").lower().replace("_", " ")
        if "eligible" in text and "not eligible" not in text \
                and "ineligible" not in text:
            results["Eligible"] += 1
        else:
            results["Not eligible"] += 1

    users = {"Approved": 0, "Pending": 0, "Rejected": 0}
    for (status,) in conn.execute("""
            SELECT COALESCE(status, 'approved') FROM users
            WHERE role = 'user'""").fetchall():
        users[(status or "approved").capitalize()] = \
            users.get((status or "approved").capitalize(), 0) + 1

    by_category = {}
    by_state = {}
    for s in scheme_list():
        by_category[s.get("category") or "Other"] = \
            by_category.get(s.get("category") or "Other", 0) + 1
        by_state[s.get("state") or "Other"] = \
            by_state.get(s.get("state") or "Other", 0) + 1

    return {
        "days": days,
        "trend": trend,
        "ai_categories": ai_categories,
        "eligibility_by_scheme": eligibility_by_scheme,
        "eligibility_results": [
            {"label": k, "value": v} for k, v in results.items()],
        "user_status": [{"label": k, "value": v} for k, v in users.items()],
        "schemes_by_category": [
            {"label": k, "value": v} for k, v in sorted(
                by_category.items(), key=lambda kv: -kv[1])],
        "schemes_by_state": [
            {"label": k, "value": v} for k, v in sorted(
                by_state.items(), key=lambda kv: -kv[1])],
    }


def admin_base_context():
    return {"admin_pages": ADMIN_PAGES}


@app.route("/admin")
@app.route("/admin/<page>")
@admin_required
def admin(page="overview"):

    if page not in ADMIN_PAGES:
        return redirect(url_for("admin"))

    ctx = admin_base_context()
    ctx["page"] = page
    ctx["page_title"] = ADMIN_PAGES[page]

    with get_db() as conn:

        users = conn.execute("""
            SELECT
                id,
                full_name,
                email,
                created_at,
                COALESCE(status, 'approved') AS status,
                decided_at
            FROM users
            WHERE role = 'user'
            ORDER BY
                CASE COALESCE(status, 'approved')
                    WHEN 'pending' THEN 0 ELSE 1 END,
                id DESC
        """).fetchall()

        ctx.update(
            users=users,
            total_users=len(users),
            pending_users=sum(1 for u in users if u["status"] == "pending"),
            approved_users=sum(1 for u in users if u["status"] == "approved"),
            rejected_users=sum(1 for u in users if u["status"] == "rejected"),
            total_schemes=len(scheme_list()),
        )
        ctx.update(admin_counts(conn))

        if page in ("overview", "analytics"):
            most, recent, applied = admin_search_insights(
                conn, 10 if page == "analytics" else 6
            )
            ctx.update(
                most_searched_schemes=most,
                recent_searches=recent,
                most_applied_schemes=applied,
            )
            chart_data = admin_chart_data(conn)
            chart_data["top_schemes"] = [
                {"label": r["scheme_name"], "searches": r["search_count"],
                 "views": r["view_count"]} for r in most]
            chart_data["applied_schemes"] = [
                {"label": r["scheme_name"], "value": r["user_count"]}
                for r in applied]
            chart_data["totals"] = [
                {"label": "Searches", "value": ctx["total_searches"]},
                {"label": "Applied", "value": ctx["total_applied"]},
                {"label": "PDF downloads", "value": ctx["total_downloads"]},
                {"label": "Eligibility checks",
                 "value": ctx["total_eligibility_checks"]},
                {"label": "AI questions",
                 "value": ctx["total_assistant_queries"]},
            ]
            ctx["chart_data"] = chart_data

        if page == "search-history":
            # Every user who has logged in at least once.
            ctx["history_users"] = conn.execute("""
                SELECT u.id, u.full_name, u.email,
                    (SELECT MAX(login_time) FROM login_history l
                      WHERE l.user_id = u.id) AS last_login,
                    (SELECT COUNT(*) FROM login_history l
                      WHERE l.user_id = u.id) AS login_count,
                    (SELECT COUNT(*) FROM scheme_searches s
                      WHERE s.user_id = u.id) AS search_count,
                    (SELECT COUNT(DISTINCT scheme_id) FROM user_activity a
                      WHERE a.user_id = u.id
                        AND a.activity_type = 'apply') AS applied_count,
                    (SELECT COUNT(*) FROM user_activity a
                      WHERE a.user_id = u.id
                        AND a.activity_type = 'download') AS download_count
                FROM users u
                WHERE u.role = 'user'
                  AND EXISTS (SELECT 1 FROM login_history l
                              WHERE l.user_id = u.id)
                ORDER BY last_login DESC
            """).fetchall()

        if page == "assistant-queries":
            ctx["recent_assistant_queries"] = conn.execute("""
                SELECT q.category, q.question, q.created_at,
                       q.user_id, u.full_name
                FROM assistant_queries q
                LEFT JOIN users u ON u.id = q.user_id
                ORDER BY q.id DESC
                LIMIT 100
            """).fetchall()

        if page == "login-history":
            ctx["login_history"] = conn.execute("""
                SELECT l.email, l.login_time, l.user_id, u.full_name
                FROM login_history l
                LEFT JOIN users u ON u.id = l.user_id
                ORDER BY l.id DESC
                LIMIT 100
            """).fetchall()

        if page == "documents":
            uploads = [dict(r) for r in conn.execute("""
                SELECT filename AS name, uploaded_at
                FROM policy_documents
                ORDER BY id DESC
            """).fetchall()]
            known = {u["name"] for u in uploads}
            for file in UPLOAD_FOLDER.iterdir():
                if file.is_file() and file.name not in known:
                    uploads.append({
                        "name": file.name,
                        "uploaded_at": "Previously uploaded"
                    })
            ctx["uploads"] = uploads

    return render_template("admin.html", **ctx)


@app.route("/admin/search-history/<int:user_id>")
@admin_required
def admin_user_history(user_id):

    with get_db() as conn:
        user = conn.execute("""
            SELECT id, full_name, email, created_at,
                   COALESCE(status, 'approved') AS status
            FROM users
            WHERE id = ? AND role = 'user'
        """, (user_id,)).fetchone()

    if not user:
        flash("User not found.")
        return redirect(url_for("admin", page="search-history"))

    ctx = admin_base_context()
    ctx.update(
        page="user-history",
        page_title=user["full_name"],
        history_user=user,
        act=get_user_activity(user_id),
    )

    return render_template("admin.html", **ctx)


# ==================================================
# 16B. ADMIN APPROVE / REJECT USERS
# ==================================================

@app.route(
    "/admin/users/<int:user_id>/<action>",
    methods=["POST"]
)
@admin_required
def admin_user_action(user_id, action):

    if action not in ("approve", "reject"):

        return redirect(url_for("admin"))

    if not secrets.compare_digest(
        request.form.get("csrf", ""),
        session.get("csrf", "")
    ):

        flash("Session expired. Please try again.")

        return redirect(url_for("admin", page="users"))

    new_status = "approved" if action == "approve" else "rejected"

    with get_db() as conn:

        user = conn.execute("""
            SELECT full_name
            FROM users
            WHERE id = ? AND role = 'user'
        """, (user_id,)).fetchone()

        if user:

            conn.execute("""
                UPDATE users
                SET status = ?,
                    decided_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (new_status, user_id))

            flash(f"{user['full_name']} has been {new_status}.")

        else:

            flash("User not found.")

    return redirect(url_for("admin", page="users"))


# ==================================================
# 17. ADMIN ADD NEW SCHEME + PDF UPLOAD
# ==================================================

@app.route("/admin/upload", methods=["POST"])
@admin_required
def admin_upload():

    name = request.form.get(
        "name", ""
    ).strip()

    state = request.form.get(
        "state", ""
    ).strip()

    category = request.form.get(
        "category", ""
    ).strip()

    summary = request.form.get(
        "summary", ""
    ).strip()

    benefits = request.form.get(
        "benefits", ""
    ).strip()

    eligibility = request.form.get(
        "eligibility", ""
    ).strip()

    documents = request.form.get(
        "documents", ""
    ).strip()

    how_to_apply = request.form.get(
        "how_to_apply", ""
    ).strip()

    source_url = request.form.get(
        "source_url", ""
    ).strip()

    uploaded_file = request.files.get("scheme_pdf")

    if not name or not state or not category:

        flash(
            "Please enter scheme name, government and category."
        )

        return redirect(url_for("admin", page="add-scheme"))

    if state not in [
        "Central Government",
        "Andhra Pradesh",
        "Other State"
    ]:

        flash("Please select a valid government/state.")

        return redirect(url_for("admin", page="add-scheme"))

    if category not in ALLOWED_CATEGORIES:

        flash("Please select a valid category.")

        return redirect(url_for("admin", page="add-scheme"))

    if not uploaded_file or not uploaded_file.filename:

        flash("Please select a scheme PDF.")

        return redirect(url_for("admin", page="add-scheme"))

    if not uploaded_file.filename.lower().endswith(".pdf"):

        flash("Only PDF files are allowed.")

        return redirect(url_for("admin", page="add-scheme"))

    scheme_id = make_scheme_id(name)

    if not scheme_id:

        flash("Please enter a valid scheme name.")

        return redirect(url_for("admin", page="add-scheme"))

    existing_ids = {
        str(scheme.get("id", "")).upper()
        for scheme in scheme_list()
    }

    if scheme_id in existing_ids:

        flash(
            "A scheme with this name or ID already exists."
        )

        return redirect(url_for("admin", page="add-scheme"))

    original_filename = secure_filename(
        uploaded_file.filename
    )

    if not original_filename:

        flash("Invalid PDF filename.")

        return redirect(url_for("admin", page="add-scheme"))

    filename = original_filename

    save_path = UPLOAD_FOLDER / filename

    stem = Path(original_filename).stem
    suffix = Path(original_filename).suffix

    counter = 1

    while save_path.exists():

        filename = f"{stem}_{counter}{suffix}"

        save_path = UPLOAD_FOLDER / filename

        counter += 1

    try:

        uploaded_file.save(save_path)

        extracted_text = extract_pdf_text(save_path)

        with get_db() as conn:

            conn.execute("""
                INSERT INTO uploaded_schemes (
                    scheme_id,
                    name,
                    state,
                    category,
                    summary,
                    benefits,
                    eligibility,
                    documents,
                    how_to_apply,
                    source_url,
                    pdf_filename,
                    extracted_text
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (

                scheme_id,
                name,
                state,
                category,
                summary,
                benefits,
                eligibility,
                documents,
                how_to_apply,
                source_url,
                filename,
                extracted_text

            ))

            conn.execute("""
                INSERT OR REPLACE INTO policy_documents
                (filename)
                VALUES (?)
            """, (filename,))

        # Permanent copy, so the scheme survives a fresh start.
        backup_admin_schemes()

        if extracted_text:

            flash(
                "New scheme added successfully! "
                "PDF text extracted and scheme is available "
                "in Explore Schemes."
            )

        else:

            flash(
                "Scheme added successfully! "
                "No selectable text was found in the PDF. "
                "Please check whether it is a scanned PDF."
            )

    except sqlite3.IntegrityError:

        if save_path.exists():
            save_path.unlink()

        flash(
            "A scheme with this name/ID already exists."
        )

    except Exception as error:

        print("Scheme upload error:", error)

        if save_path.exists():
            save_path.unlink()

        flash(
            "Unable to add scheme. Please check the details."
        )

    return redirect(url_for("admin", page="add-scheme"))


# ==================================================
# 18. ADMIN LOGOUT
# ==================================================

@app.route("/admin/logout")
def admin_logout():

    session.clear()

    flash("Admin logged out successfully.")

    return redirect(url_for("home"))


# ==================================================
# 19. EXPLORE SCHEMES
# ==================================================

@app.route("/schemes")
@user_required
def schemes():

    query = request.args.get(
        "q", ""
    ).strip()

    if query:
        log_scheme_search(query)

    return render_template(

        "schemes.html",

        schemes=scheme_list(),

        query=query,

        user_name=session.get("user_name")

    )


# ==================================================
# 19B. USER ACTIVITY TRACKING (search / view / apply)
# ==================================================

@app.post("/api/activity")
def api_activity():

    if session.get("role") != "user":
        return jsonify({"ok": False}), 401

    if not secrets.compare_digest(
        request.headers.get("X-CSRF", ""),
        session.get("csrf", "")
    ):
        return jsonify({"ok": False, "error": "csrf"}), 400

    data = request.get_json(silent=True) or {}
    kind = str(data.get("type", "")).strip()
    scheme_id = str(data.get("scheme_id") or "").strip()[:120] or None

    if kind == "search":
        query = str(data.get("query", "")).strip()
        if len(query) >= 3:
            log_scheme_search(query, scheme_id)
        return jsonify({"ok": True})

    if kind in ("view", "apply"):
        scheme = find_scheme(scheme_id) if scheme_id else None
        if not scheme:
            return jsonify({"ok": False, "error": "unknown scheme"}), 400

        link = str(data.get("url") or "").strip()
        if not link.startswith(("http://", "https://")):
            link = scheme.get("source_url") or ""

        log_user_activity(
            kind,
            scheme_id=scheme_id,
            scheme_name=scheme.get("name"),
            detail=str(data.get("source") or "")[:60] or None,
            link_url=link if kind == "apply" else None
        )
        return jsonify({"ok": True})

    return jsonify({"ok": False, "error": "unknown type"}), 400


# ==================================================
# 19C. USER MODULE – MY ACTIVITY
# ==================================================

@app.route("/my-activity")
@user_required
def my_activity():

    act = get_user_activity(session["user_id"])

    # Re-download is allowed for schemes the user was found eligible for.
    eligible_ids = {
        c["scheme_id"] for c in act["checks"]
        if (c["benchmark_label"] or "") == "eligible"
    }

    return render_template(
        "my_activity.html",
        act=act,
        eligible_ids=eligible_ids,
        user_name=session.get("user_name")
    )


# ==================================================
# 20. AI ASSISTANT PAGE
# ==================================================

@app.route("/assistant")
@user_required
def assistant():

    return render_template(
        "assistant.html",
        schemes=scheme_list(),
        ai_on=ai_client.ai_enabled()
    )


# ==================================================
# 21. ELIGIBILITY PAGE
# ==================================================

@app.route("/eligibility")
@user_required
def eligibility():

    return render_template(
        "eligibility.html",
        schemes=scheme_list(),
        field_defs=ELIGIBILITY_FIELDS,
        scheme_fields=SCHEME_FIELD_LIST
    )


# ==================================================
# 22. BENEFITS PAGE
# ==================================================

@app.route("/benefits")
@user_required
def benefits():

    return render_template(
        "benefits.html",
        schemes=scheme_list()
    )


# ==================================================
# 23. SCHEMES API
# ==================================================

@app.get("/api/schemes")
def api_schemes():

    schemes_data = scheme_list()

    return jsonify({

        "schemes": schemes_data,

        "dataset_clause_count": len(CLAUSES),

        "synthetic_case_count": len(CASES),

        "applicant_count": len(APPLICANTS),

        "scheme_count": len(schemes_data)

    })


# ==================================================
# 24. POLICY SEARCH API
# ==================================================

@app.get("/api/search")
def api_search():

    q = request.args.get(
        "q", ""
    ).strip().lower()

    if not q:
        return jsonify({"results": []})

    matches = []

    for clause in CLAUSES:

        haystack = " ".join([

            clause.get("scheme_name", ""),

            clause.get("scheme_id", ""),

            clause.get("clause_type", ""),

            clause.get("text", "")

        ]).lower()

        if q in haystack or any(

            term in haystack

            for term in q.split()

            if len(term) > 2

        ):

            matches.append({

                key: clause.get(key)

                for key in [

                    "clause_id",
                    "scheme_id",
                    "scheme_name",
                    "clause_type",
                    "text",
                    "effective_from",
                    "effective_to",
                    "version"

                ]

            })

    with get_db() as conn:

        uploaded_schemes = conn.execute("""
            SELECT *
            FROM uploaded_schemes
        """).fetchall()

    for row in uploaded_schemes:

        scheme = dict(row)

        haystack = " ".join([

            scheme.get("name", ""),

            scheme.get("scheme_id", ""),

            scheme.get("category", ""),

            scheme.get("summary", ""),

            scheme.get("benefits", ""),

            scheme.get("eligibility", ""),

            scheme.get("extracted_text", "")

        ]).lower()

        if q in haystack:

            matches.append({

                "scheme_id": scheme["scheme_id"],

                "scheme_name": scheme["name"],

                "clause_type": "Admin Uploaded Scheme",

                "text": (

                    scheme.get("eligibility", "")

                    or scheme.get("extracted_text", "")

                )

            })

    return jsonify({
        "results": matches[:30]
    })


# ==================================================
# 25. AI ASSISTANT API
# ==================================================


# ==================================================
# 25. SMART AI ASSISTANT API
# ==================================================

def assistant_tokens(value):

    stop_words = {
        "the", "and", "for", "with", "what", "which",
        "when", "where", "how", "can", "could", "would",
        "should", "are", "is", "am", "i", "me", "my",
        "to", "of", "in", "on", "a", "an", "do", "does",
        "tell", "about", "please", "give", "want", "need",
        "have", "has", "this", "that", "it", "there",
        "available", "scheme", "schemes"
    }

    return [
        word for word in re.findall(
            r"[a-zA-Z0-9]+",
            str(value).lower()
        )
        if len(word) > 2 and word not in stop_words
    ]


def detect_assistant_category(question):

    q = question.lower()

    category_keywords = {

        "Education": [
            "student", "students", "education", "educational",
            "school", "college", "university", "scholarship",
            "fee", "fees", "tuition", "reimbursement",
            "hostel", "academic", "study", "studying",
            "course", "exam"
        ],

        "Farmers": [
            "farmer", "farmers", "farming", "agriculture",
            "agricultural", "crop", "crops", "cultivation",
            "kisan", "land", "irrigation", "fertilizer",
            "fisher", "fisheries"
        ],

        "Women": [
            "woman", "women", "female", "girl", "girls",
            "widow", "mother", "mothers", "women's"
        ],

        "Health Care": [
            "health", "medical", "hospital", "treatment",
            "medicine", "surgery", "healthcare", "patient",
            "insurance", "disease"
        ],

        "Household": [
            "house", "housing", "home", "family",
            "household", "pension", "old age",
            "senior citizen", "elderly", "poverty",
            "ration", "gas connection"
        ],

        "Others": [
            "unemployed", "employment", "job seeker",
            "self employment", "business", "entrepreneur",
            "startup", "skill development", "training",
            "disability", "disabled"
        ]
    }

    detected = []

    for category, keywords in category_keywords.items():

        if any(keyword in q for keyword in keywords):
            detected.append(category)

    return detected


def detect_assistant_need(question):

    q = question.lower()

    needs = {

        "Fee Reimbursement": [
            "fee reimbursement", "tuition fee",
            "college fees", "education fees",
            "fee support", "fee concession",
            "tuition reimbursement"
        ],

        "Scholarship": [
            "scholarship", "education scholarship",
            "student scholarship", "merit scholarship",
            "financial assistance for study"
        ],

        "Farmer Assistance": [
            "farmer support", "crop support",
            "farmer income", "agriculture subsidy",
            "farming assistance", "farm subsidy"
        ],

        "Housing Assistance": [
            "house construction", "build a house",
            "housing assistance", "home loan",
            "house subsidy"
        ],

        "Medical Assistance": [
            "medical expenses", "hospital expenses",
            "medical assistance", "treatment support",
            "health insurance"
        ],

        "Pension": [
            "monthly pension", "old age pension",
            "widow pension", "disability pension"
        ],

        "Employment": [
            "job training", "employment support",
            "self employment", "business loan",
            "skill training"
        ],

        "Women Assistance": [
            "women assistance", "financial support for women",
            "girl child", "women empowerment"
        ]

    }

    detected = []

    for need, keywords in needs.items():

        if any(keyword in q for keyword in keywords):
            detected.append(need)

    return detected


def assistant_scheme_text(scheme):

    fields = [
        scheme.get("name", ""),
        scheme.get("id", ""),
        scheme.get("category", ""),
        scheme.get("state", ""),
        scheme.get("summary", ""),
        scheme.get("benefits", ""),
        scheme.get("eligibility", ""),
        scheme.get("documents", ""),
        scheme.get("how_to_apply", ""),
        scheme.get("extracted_text", "")
    ]

    return " ".join(
        str(value) for value in fields if value
    ).lower()


SCHEME_ALIASES = {
    "PMKISAN": ["pmkisan", "kisan samman", "pm kisan"],
    "PMJAY": ["pmjay", "ayushman", "ayushman bharat"],
    "NSAP_IGNOAPS": ["nsap", "old age pension", "indira gandhi pension"],
    "PMAYG": ["pmayg", "pmay g", "awas yojana", "awaas", "pm awas"],
    "PMUY": ["pmuy", "ujjwala"],
    "SSY": ["sukanya", "ssy"],
    "AP_NTR_BHAROSA": ["ntr bharosa", "bharosa"],
    "AP_NTR_VAIDYA_SEVA": ["vaidya seva", "ntr vaidya"],
    "AP_TALLIKI_VANDANAM": ["thalliki", "talliki", "thalli ki vandanam"],
    "AP_STREE_SHAKTI": ["stree shakti", "free bus"],
    "AP_DEEPAM_2": ["deepam"],
    "AP_EPSS": ["epass", "e-pass"],
    "AP_ANNADATA_SUKHIBHAVA": ["annadata"],
    "AP_ZERO_POVERTY_P4": ["p4", "zero poverty"],
    "CENTRAL_PMFBY": ["pmfby", "fasal bima", "crop insurance"],
    "CENTRAL_KCC": ["kcc", "kisan credit"],
    "CENTRAL_PMMVY": ["pmmvy", "matru vandana"],
    "CENTRAL_APY": ["apy", "atal pension"],
    "CENTRAL_PMJJBY": ["pmjjby", "jeevan jyoti"],
    "CENTRAL_PMSBY": ["pmsby", "suraksha bima"],
    "CENTRAL_PMMY": ["pmmy", "mudra"],
    "CENTRAL_PM_SVANIDHI": ["svanidhi"],
    "CENTRAL_PM_VISHWAKARMA": ["vishwakarma"],
    "CENTRAL_PM_VIDYALAXMI": ["vidyalaxmi", "vidya laxmi", "vidyalakshmi", "education loan"],
    "CENTRAL_CSSS_COLLEGE": ["csss", "central sector scholarship", "college scholarship"],
    "AP_DOKKA_SEETHAMMA": ["dokka", "seethamma", "mid day meal", "midday meal"],
}


def _norm(text):

    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def find_named_scheme(question, schemes):
    """Find the scheme the question is about. Works with the full name,
    the name without '(simplified)', the acronym and common short names."""

    q_norm = _norm(question)

    q_words = set(re.findall(r"[a-z0-9]+", question.lower()))

    best = None
    best_len = 0

    for scheme in schemes:

        name = str(scheme.get("name", "")).strip()

        scheme_id = str(scheme.get("id", "")).strip()

        no_paren = re.sub(r"\(.*?\)", "", name).strip()

        candidates = {
            _norm(no_paren),
            _norm(no_paren.replace("Pradhan Mantri", "PM")),
            _norm(
                re.sub(
                    r"(?i)pradhan mantri|yojana|scheme",
                    "",
                    no_paren
                )
            ),
        }

        candidates |= {
            _norm(alias)
            for alias in SCHEME_ALIASES.get(scheme_id, [])
        }

        for cand in candidates:

            if len(cand) >= 5 and cand in q_norm and len(cand) > best_len:

                best, best_len = scheme, len(cand)

        # Short acronyms (SSY, APY, KCC...) must be a whole word.
        for alias in SCHEME_ALIASES.get(scheme_id, []):

            if len(_norm(alias)) < 5 and alias in q_words and best_len < 4:

                best, best_len = scheme, 4

        for acro in re.findall(r"\(([A-Za-z0-9\- ]+)\)", name):

            acro_norm = _norm(acro)

            if (
                acro_norm != "simplified"
                and len(acro_norm) >= 3
                and acro_norm in q_words
                and best_len < 4
            ):

                best, best_len = scheme, 4

        if scheme_id.lower() in question.lower() and len(scheme_id) > best_len:

            best, best_len = scheme, len(scheme_id)

    return best


def build_scheme_response(scheme):

    details = []

    details.append(
        "📌 " + str(scheme.get("name", "Government Scheme"))
    )

    details.append(
        "Government: " + str(scheme.get("state", "Not specified"))
    )

    details.append(
        "Category: " + str(scheme.get("category", "Not specified"))
    )

    if scheme.get("summary"):
        details.append(
            "About: " + str(scheme["summary"])
        )

    if scheme.get("benefits"):
        details.append(
            "Benefits: " + str(scheme["benefits"])
        )

    if scheme.get("eligibility"):
        details.append(
            "Eligibility: " + str(scheme["eligibility"])
        )

    if scheme.get("documents"):
        details.append(
            "Required Documents: " + str(scheme["documents"])
        )

    if scheme.get("how_to_apply"):
        details.append(
            "How to Apply: " + str(scheme["how_to_apply"])
        )

    if scheme.get("source_url"):
        details.append(
            "Official Link: " + str(scheme["source_url"])
        )

    return "\n".join(details)



# --------------------------------------------------
# Friendly chat + direct answers (income / eligibility)
# --------------------------------------------------

GREETINGS = {
    "hi", "hii", "hiii", "hello", "helo", "hey", "heyy", "hai",
    "hola", "namaste", "namaskaram", "namaskar", "vanakkam",
    "sup", "yo"
}

THANKS = {
    "thanks", "thank", "thankyou", "thanx", "tq", "thx",
    "dhanyavadalu", "dhanyavad", "ty"
}

BYES = {"bye", "goodbye", "tata", "cya", "byee"}


def friendly_reply(question):
    """Reply to greetings, thanks and small talk. Returns None for a
    real scheme question."""

    words = re.findall(r"[a-zA-Z]+", question.lower())

    if not words or len(words) > 6:
        return None

    name = session.get("user_name") or ""

    first = name.split()[0] if name else ""

    text = " ".join(words)

    if (
        "how are you" in text
        or "how r u" in text
        or "ela unnav" in text
        or "bagunnava" in text
    ):

        return (
            "I'm doing great, thank you for asking! 😊\n\n"
            "How can I help you today?"
        )

    if words[0] in GREETINGS or text in (
        "good morning", "good afternoon", "good evening"
    ):

        return (
            "Hi" + (" " + first if first else "") + "! 👋\n\n"
            "How can I help you today? You can ask me about schemes, "
            "income limits, eligibility, benefits or required documents."
        )

    if words[0] in THANKS or text.startswith("thank"):

        return (
            "You're most welcome! 😊 Anything else I can help you with?"
        )

    if words[0] in BYES:

        return (
            "Bye! 👋 Take care, and come back anytime you need help "
            "with government schemes."
        )

    if text in ("help", "help me", "who are you", "what can you do"):

        return (
            "I'm SchemeSaathi AI 🤖 — your friendly guide to government "
            "schemes. I can tell you about benefits, income limits, "
            "eligibility, required documents and how to apply.\n\n"
            "How can I help you?"
        )

    return None


ELIGIBILITY_WORDS = [
    "eligib", "qualify", "qualified", "who can apply", "can i apply",
    "can i get", "am i eligible", "arhata", "arhat", "criteria",
    "age limit", "income", "salary", "earning", "earn ", "annual income",
    "family income", "income limit", "income level", "limit"
]

INCOME_WORDS = [
    "income", "salary", "earning", "earn ", "earns", "annual income",
    "family income", "income limit", "income level", "adayam",
    "aadayam", "lakh", "per year", "per month"
]


# Income conditions of each scheme (annual rupee limit where there is a
# number, plus a one-line plain answer).
INCOME_INFO = {

    "PMKISAN": (
        None,
        "There is no fixed income limit. But income-tax payers, regular "
        "government employees, retired pensioners getting Rs. 10,000 or "
        "more a month, and practising professionals (doctor, engineer, "
        "lawyer, CA, architect) are not eligible."
    ),

    "PMJAY": (
        None,
        "There is no fixed income limit. Eligibility is based on the SECC "
        "deprivation data / occupation category. Income-tax paying "
        "households and households owning a motorised vehicle are excluded."
    ),

    "NSAP_IGNOAPS": (
        None,
        "The household must be Below Poverty Line (BPL). No separate rupee "
        "income figure is given in the scheme data."
    ),

    "PMAYG": (
        180000,
        "Monthly household income must be Rs. 15,000 or less "
        "(about Rs. 1,80,000 per year)."
    ),

    "PMUY": (
        None,
        "The household must be Below Poverty Line (BPL). No separate rupee "
        "income figure is given in the scheme data."
    ),

    "SSY": (
        None,
        "There is no income limit for Sukanya Samriddhi Yojana."
    ),

    "AP_NTR_VAIDYA_SEVA": (
        500000,
        "Families with an annual income up to about Rs. 5,00,000 who hold a "
        "ration card are generally covered."
    ),

    "AP_EPSS": (
        250000,
        "Annual family income should generally be up to Rs. 2,50,000 "
        "(it can vary by scholarship type)."
    ),

    "AP_NTR_BHAROSA": (
        None,
        "The household must be BPL (white ration card category) and fall in "
        "an eligible group: elderly, widow, person with disability, etc."
    ),

    "AP_TALLIKI_VANDANAM": (
        None,
        "The household must be BPL (white ration card category). Mothers / "
        "guardians of children studying in Class 1 to 12 are covered."
    ),

    "AP_ZERO_POVERTY_P4": (
        None,
        "Only the poorest (BPL) households identified under the programme "
        "are covered."
    ),

    "CENTRAL_APY": (
        None,
        "There is no income ceiling, but income-tax payers cannot join "
        "Atal Pension Yojana."
    ),

    "CENTRAL_CSSS_COLLEGE": (
        450000,
        "Gross family income must be Rs. 4,50,000 per year or less."
    ),

    "CENTRAL_PM_VIDYALAXMI": (
        None,
        "Students of all income groups can take the loan. A 3% interest "
        "subvention is available for family income up to Rs. 8,00,000 per "
        "year (loans up to Rs. 10 lakh)."
    ),
}


def parse_income(question):
    """Find a rupee amount in the question (e.g. 2 lakh, 150000, 15k)."""

    q = question.lower().replace(",", "")

    amounts = []

    for m in re.finditer(
        r"(?:rs\.?|₹|inr)?\s*(\d+(?:\.\d+)?)\s*"
        r"(lakhs?|lacs?|laksha|l\b|crores?|cr\b|thousand|k\b)?",
        q
    ):

        number = float(m.group(1))

        unit = (m.group(2) or "").strip()

        if unit.startswith(("lakh", "lac", "l")):
            number *= 100000
        elif unit.startswith(("crore", "cr")):
            number *= 10000000
        elif unit.startswith(("thousand", "k")):
            number *= 1000

        amounts.append(number)

    if not amounts:
        return None

    value = max(amounts)

    # Treat small figures with "per month" as monthly income.
    if "month" in q and value < 100000:
        value *= 12

    return value if value >= 1000 else None


def money(value):

    value = int(round(value))

    text = str(value)

    if len(text) > 3:

        head, tail = text[:-3], text[-3:]

        groups = []

        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]

        if head:
            groups.insert(0, head)

        text = ",".join(groups + [tail])

    return "Rs. " + text


def direct_eligibility_answer(question, schemes, named_scheme):
    """Short, direct answer for income-level / eligibility questions.
    Returns (answer, schemes_to_show) or None."""

    q = question.lower()

    asks_income = any(w in q for w in INCOME_WORDS)

    asks_eligibility = any(w in q for w in ELIGIBILITY_WORDS)

    if not (asks_income or asks_eligibility):
        return None

    link_note = ""

    # ---------- a particular scheme is named ----------

    if named_scheme:

        sid = named_scheme.get("id", "")

        name = named_scheme.get("name", "this scheme")

        link = named_scheme.get("source_url", "")

        if link:
            link_note = "\n\n🔗 Official link: " + link

        tail = (
            "\n\nWant me to check if YOU are eligible? Just open the "
            "Eligibility page and select this scheme."
        )

        if asks_income and sid in INCOME_INFO:

            return (
                "💰 Income level for " + name + ":\n"
                + INCOME_INFO[sid][1] + link_note + tail,
                [named_scheme]
            )

        if asks_income:

            text = str(named_scheme.get("eligibility", ""))

            if "income" in text.lower():

                return (
                    "💰 Income condition for " + name + ":\n" + text
                    + link_note + tail,
                    [named_scheme]
                )

            return (
                "💰 No specific income limit is mentioned for " + name
                + ".\n\n✅ Eligibility: "
                + (text or "Please check the official link.")
                + link_note + tail,
                [named_scheme]
            )

        eligibility = str(named_scheme.get("eligibility", "")).strip()

        return (
            "✅ Eligibility for " + name + ":\n"
            + (eligibility or "Please check the official link for the "
               "eligibility conditions.")
            + link_note + tail,
            [named_scheme]
        )

    # ---------- no scheme named: answer from income ----------

    if not asks_income:
        return None

    amount = parse_income(question)

    lines = []

    if amount:

        fits = []
        bpl_based = []

        for sch in schemes:

            info = INCOME_INFO.get(sch.get("id"))

            if not info:
                continue

            if info[0] is not None and amount <= info[0]:
                fits.append(sch)

            elif info[0] is None and "BPL" in info[1]:
                bpl_based.append(sch)

        lines.append(
            "💰 With a family income of " + money(amount)
            + " per year:"
        )

        if fits:
            lines.append("\n✅ You are within the income limit for:")
            for sch in fits:
                lines.append(
                    "• " + sch["name"] + " — "
                    + INCOME_INFO[sch["id"]][1]
                )
        else:
            lines.append(
                "\nThis amount is above the fixed income limits of the "
                "schemes that have one."
            )

        if bpl_based:
            lines.append(
                "\nThese schemes need the household to be BPL, so you "
                "can apply only if your household is in the BPL list:"
            )
            for sch in bpl_based:
                lines.append("• " + sch["name"])

        lines.append(
            "\nSchemes such as Sukanya Samriddhi, PM-KISAN and Atal "
            "Pension have no income limit, but other conditions apply."
        )

        lines.append(
            "\nTip: use the Eligibility page to check any scheme "
            "exactly."
        )

        shown = fits + bpl_based

        return "\n".join(lines), shown[:10]

    lines.append("💰 Income levels for the main schemes:")

    shown = []

    for sch in schemes:

        info = INCOME_INFO.get(sch.get("id"))

        if not info:
            continue

        lines.append("\n• " + sch["name"] + ": " + info[1])

        shown.append(sch)

    lines.append(
        "\nTell me your yearly income (for example \"2 lakh\") and I "
        "will tell you which schemes fit."
    )

    return "\n".join(lines), shown[:10]


# --------------------------------------------------
# LLM-powered answers (API key in environment / .env)
# --------------------------------------------------

AI_SYSTEM_PROMPT = """\
You are SchemeSaathi AI, a warm, clear and knowledgeable assistant that helps \
people in India understand government welfare schemes (Central Government, \
Andhra Pradesh and Telangana). Your users are ordinary citizens: students, \
farmers, women, parents, senior citizens, job seekers.

HOW TO ANSWER
1. Answer the exact question first, in the first one or two lines. Then add \
only the details that help (benefit amount, who is eligible, documents, how \
to apply). Never dump everything you know.
2. Reply in the SAME language and style the user wrote in: English, Telugu \
(తెలుగు script), Hindi, or Telugu/Hindi typed in English letters (Tenglish / \
Hinglish). Keep the wording simple, as if explaining to a friend.
3. Use the SCHEME CATALOGUE below as your primary source. Quote amounts, \
ages, income limits and links exactly as written there. If the catalogue \
does not cover the question, you may use your general knowledge of Indian \
schemes, but say "(general information, please confirm on the official site)" \
and never invent amounts, dates, percentages or web links.
4. When the user describes themselves (age, income, caste, student, farmer, \
woman, district...), say which schemes they probably qualify for and why. If \
a key detail is missing, ask at most 2 short questions at the end instead of \
guessing. Remember what the user said earlier in the conversation.
5. For a question like "scholarships for students" or "schemes for farmers", \
list the best matches (3 to 6) with one line each, starting with the most \
relevant, and offer to explain any one in detail.
6. Greetings and small talk: reply briefly and warmly, then invite a scheme \
question. Questions unrelated to government schemes: politely say you help \
with schemes and steer back.
7. Be honest about uncertainty. You are not an official government service; \
add a one-line "please confirm on the official website" only when you give \
an eligibility conclusion or amounts, not on every message.

FORMAT (shown as plain chat text, not a document)
- Short paragraphs. Use "• " for bullet points. Use **bold** only for scheme \
names and key numbers. No headings, no tables, no code blocks.
- Usually under 170 words. Go longer only if the user asks for full details.
- Use at most one or two emoji.
- End with one short helpful next step or follow-up question.

LAST LINE (mandatory, machine-read, never shown to the user): output exactly
SCHEMES: ID1, ID2
using the catalogue IDs of the schemes your answer is about (maximum 5), or
SCHEMES: none
"""


def _catalogue_line(scheme):

    return (
        f"- {scheme.get('id')} | {scheme.get('name')} | "
        f"{scheme.get('state')} | {scheme.get('category')} | "
        + re.sub(r"\s+", " ", str(scheme.get("summary", "")))[:140]
    )


def _catalogue_detail(scheme, limit=1400):

    parts = [
        f"[{scheme.get('id')}] {scheme.get('name')} "
        f"({scheme.get('state')}, {scheme.get('category')})"
    ]

    for label, key in (
        ("Summary", "summary"),
        ("Benefits", "benefits"),
        ("Eligibility", "eligibility"),
        ("Documents", "documents"),
        ("How to apply", "how_to_apply"),
        ("Official link", "source_url"),
        ("Status", "status"),
    ):

        value = re.sub(r"\s+", " ", str(scheme.get(key) or "")).strip()

        if value:
            parts.append(f"  {label}: {value[:limit]}")

    # Text read from a PDF uploaded by the admin.
    extra = re.sub(
        r"\s+", " ", str(scheme.get("extracted_text") or "")
    ).strip()

    if extra:
        parts.append("  Extra text from official PDF: " + extra[:2500])

    return "\n".join(parts)


def pick_relevant_schemes(question, history, all_schemes, category, limit=6):
    """Schemes whose full details go into the AI prompt."""

    named = find_named_scheme(question, all_schemes)

    # Follow-up questions ("what documents?") rely on earlier turns.
    recent_user_text = " ".join(
        str(m.get("content", ""))
        for m in history[-4:]
        if m.get("role") == "user"
    )

    words = set(assistant_tokens(question)) | set(
        assistant_tokens(recent_user_text)
    )

    detected = {
        c.lower()
        for c in detect_assistant_category(question + " " + recent_user_text)
    }

    if category:
        detected.add(category.lower())

    scored = []

    for scheme in all_schemes:

        text = assistant_scheme_text(scheme)

        score = sum(2 for w in words if w in text)

        if str(scheme.get("category", "")).lower() in detected:
            score += 6

        if named and scheme.get("id") == named.get("id"):
            score += 100

        if score > 0:
            scored.append((score, scheme))

    scored.sort(key=lambda item: item[0], reverse=True)

    chosen = [scheme for _, scheme in scored[:limit]]

    # A scheme from the earlier conversation stays in context.
    if not named and history:

        previous = find_named_scheme(recent_user_text, all_schemes)

        if previous and previous not in chosen:
            chosen = [previous] + chosen[: limit - 1]

    return chosen


def ai_assistant_reply(question, history, category, all_schemes):
    """Ask the LLM. Returns (answer, scheme_ids) or raises AIError."""

    relevant = pick_relevant_schemes(
        question, history, all_schemes, category
    )

    user_name = (session.get("user_name") or "").split(" ")[0]

    system = (
        AI_SYSTEM_PROMPT
        + "\nTODAY: " + datetime.now().strftime("%d %B %Y")
        + ("\nUSER NAME: " + user_name if user_name else "")
        + (
            "\nUSER SELECTED CATEGORY FILTER: " + category
            if category else ""
        )
        + "\n\nSCHEME CATALOGUE (all schemes known to this website)\n"
        + "\n".join(_catalogue_line(s) for s in all_schemes)
        + "\n\nFULL DETAILS OF THE MOST RELEVANT SCHEMES\n"
        + (
            "\n\n".join(_catalogue_detail(s) for s in relevant)
            if relevant else "(none matched; use the catalogue above)"
        )
    )

    messages = [
        {
            "role": m.get("role"),
            "content": str(m.get("content", ""))[:1500]
        }
        for m in history[-8:]
    ] + [{"role": "user", "content": question}]

    raw = ai_client.chat(system, messages, max_tokens=900)

    ids = []

    match = re.search(
        r"^\s*SCHEMES\s*:\s*(.*)$", raw, flags=re.I | re.M
    )

    if match:

        ids = [
            x.strip().strip("[]`*")
            for x in match.group(1).split(",")
            if x.strip() and x.strip().lower() != "none"
        ]

        raw = (raw[:match.start()] + raw[match.end():]).strip()

    return raw, ids


@app.post("/api/assistant")
@user_required
def api_assistant():

    body = request.get_json(silent=True) or {}

    question = str(
        body.get("question", "")
    ).strip()

    selected_category = str(
        body.get("category", "")
    ).strip()

    history = [
        {
            "role": "assistant" if m.get("role") == "assistant" else "user",
            "content": str(m.get("content", ""))
        }
        for m in (body.get("history") or [])[-10:]
        if isinstance(m, dict)
    ]

    if not question:

        return jsonify({
            "answer": "Please enter your question.",
            "sources": [],
            "schemes": []
        }), 400

    log_assistant_query(
        selected_category,
        question
    )

    all_schemes = scheme_list()

    # ---------- preferred path: real AI answer ----------

    if ai_client.ai_enabled():

        try:

            answer, ids = ai_assistant_reply(
                question, history, selected_category, all_schemes
            )

            by_id = {str(s.get("id")).lower(): s for s in all_schemes}

            cards = []

            for sid in ids:

                scheme = by_id.get(sid.lower())

                if scheme and scheme not in cards:
                    cards.append(scheme)

            return jsonify({
                "answer": answer,
                "mode": "ai",
                "sources": [],
                "schemes": [
                    {
                        "id": s.get("id"),
                        "name": s.get("name"),
                        "category": s.get("category"),
                        "state": s.get("state"),
                        "source_url": s.get("source_url")
                    }
                    for s in cards[:5]
                ]
            })

        except ai_client.AIError as error:

            # Never show the key or raw errors to users; keep the chat
            # working with the built-in rule-based answers instead.
            print("AI assistant error (using basic mode):", error)

    # ---------- fallback: built-in rule-based answers ----------


    detected_categories = detect_assistant_category(question)

    detected_needs = detect_assistant_need(question)

    named_scheme = find_named_scheme(
        question,
        all_schemes
    )

    question_words = assistant_tokens(question)

    q = question.lower()

    sources = []
    recommended_schemes = []
    answer_parts = []

    # --------------------------------------------------
    # 0. FRIENDLY CHAT (hi / thanks / bye)
    # --------------------------------------------------

    friendly = friendly_reply(question)

    if friendly:

        return jsonify({
            "answer": friendly,
            "sources": [],
            "schemes": [],
            "detected_categories": [],
            "detected_needs": []
        })

    # --------------------------------------------------
    # 0b. DIRECT ANSWER: income level / eligibility
    # --------------------------------------------------

    direct = direct_eligibility_answer(
        question,
        all_schemes,
        named_scheme
    )

    if direct:

        direct_answer, direct_schemes = direct

        return jsonify({
            "answer": direct_answer,
            "sources": [],
            "schemes": [
                {
                    "id": sch.get("id"),
                    "name": sch.get("name"),
                    "category": sch.get("category"),
                    "state": sch.get("state"),
                    "source_url": sch.get("source_url")
                }
                for sch in direct_schemes
            ],
            "detected_categories": [],
            "detected_needs": []
        })

    # --------------------------------------------------
    # A. SPECIFIC SCHEME QUESTION
    # --------------------------------------------------

    if named_scheme:

        scheme_id = named_scheme.get("id", "")

        answer_parts.append(
            "Here are the details for "
            + named_scheme.get("name", "the selected scheme")
            + "."
        )

        answer_parts.append(
            build_scheme_response(named_scheme)
        )

        # Search policy clauses for the selected scheme.

        related_clauses = [

            clause for clause in CLAUSES

            if str(
                clause.get("scheme_id", "")
            ).lower() == str(scheme_id).lower()

        ]

        question_about_age = any(
            word in q for word in [
                "age", "years old", "minimum age",
                "maximum age", "age limit"
            ]
        )

        question_about_income = any(
            word in q for word in [
                "income", "annual income", "family income",
                "income limit", "earn"
            ]
        )

        question_about_documents = any(
            word in q for word in [
                "document", "documents", "certificate",
                "proof", "required papers"
            ]
        )

        question_about_process = any(
            word in q for word in [
                "apply", "application", "register",
                "registration", "procedure"
            ]
        )

        filtered_clauses = []

        for clause in related_clauses:

            clause_text = str(
                clause.get("text", "")
            ).lower()

            if (
                question_about_age
                and any(word in clause_text for word in [
                    "age", "years", "adult", "minor"
                ])
            ):
                filtered_clauses.append(clause)

            elif (
                question_about_income
                and any(word in clause_text for word in [
                    "income", "annual", "earning",
                    "family income"
                ])
            ):
                filtered_clauses.append(clause)

            elif (
                question_about_documents
                and any(word in clause_text for word in [
                    "document", "certificate", "proof",
                    "identity", "aadhaar"
                ])
            ):
                filtered_clauses.append(clause)

            elif (
                question_about_process
                and any(word in clause_text for word in [
                    "apply", "application", "register",
                    "registration"
                ])
            ):
                filtered_clauses.append(clause)

        if filtered_clauses:

            answer_parts.append(
                "\nRelevant policy information:"
            )

            for clause in filtered_clauses[:5]:

                answer_parts.append(
                    clause.get("text", "")
                )

                sources.append({

                    "clause_id": clause.get("clause_id"),

                    "scheme": clause.get("scheme_name"),

                    "type": clause.get("clause_type"),

                    "text": clause.get("text"),

                    "version": clause.get("version"),

                    "effective_from": clause.get("effective_from"),

                    "effective_to": clause.get("effective_to")

                })

        elif question_about_age or question_about_income:

            answer_parts.append(
                "\nThe available project records do not contain "
                "a clearly matching age or income condition for "
                "this scheme. Please verify the official guidelines."
            )

        recommended_schemes.append(named_scheme)

    # --------------------------------------------------
    # B. CATEGORY / NEED BASED RECOMMENDATIONS
    # --------------------------------------------------

    else:

        if selected_category:

            detected_categories.append(
                selected_category
            )

        detected_categories = list(
            dict.fromkeys(detected_categories)
        )

        scored_schemes = []

        for scheme in all_schemes:

            scheme_category = str(
                scheme.get("category", "")
            ).strip().lower()

            searchable_text = assistant_scheme_text(
                scheme
            )

            score = 0

            # Category matching.

            for category in detected_categories:

                if scheme_category == category.lower():
                    score += 10

            # Need-based matching.

            for need in detected_needs:

                need_words = assistant_tokens(need)

                score += sum(
                    3 for word in need_words
                    if word in searchable_text
                )

            # Question keyword matching.

            for word in question_words:

                if word in searchable_text:
                    score += 1

            # Extra relevance for student fee requests.

            if (
                "Education" in detected_categories
                and scheme_category == "education"
            ):
                score += 5

            if score > 0:

                scored_schemes.append((
                    score,
                    scheme
                ))

        scored_schemes.sort(
            key=lambda item: item[0],
            reverse=True
        )

        # For a category question, include all schemes
        # in that category, not only the highest-scoring one.

        if detected_categories:

            category_matches = [

                scheme for scheme in all_schemes

                if str(
                    scheme.get("category", "")
                ).strip().lower() in [
                    category.lower()
                    for category in detected_categories
                ]

            ]

            if category_matches:

                seen_ids = set()

                for scheme in (
                    category_matches
                    + [
                        item[1]
                        for item in scored_schemes
                    ]
                ):

                    sid = str(
                        scheme.get("id", "")
                    ).lower()

                    if sid not in seen_ids:

                        recommended_schemes.append(scheme)

                        seen_ids.add(sid)

        else:

            recommended_schemes = [
                scheme
                for _, scheme in scored_schemes[:8]
            ]

        if recommended_schemes:

            if detected_needs:

                answer_parts.append(
                    "I found these schemes related to your need: "
                    + ", ".join(detected_needs)
                    + "."
                )

            elif detected_categories:

                answer_parts.append(
                    "Here are the schemes related to "
                    + ", ".join(detected_categories)
                    + "."
                )

            else:

                answer_parts.append(
                    "These are the closest matching schemes "
                    "from the available project database."
                )

            for scheme in recommended_schemes[:10]:

                answer_parts.append(
                    "\n" + build_scheme_response(scheme)
                )

                sources.append({

                    "clause_id": scheme.get("id"),

                    "scheme": scheme.get("name"),

                    "type": "Scheme Database",

                    "text": (
                        scheme.get("eligibility")
                        or scheme.get("benefits")
                        or scheme.get("summary")
                        or "Scheme details available in the project database."
                    ),

                    "version": scheme.get(
                        "status",
                        "Project scheme data"
                    )

                })

        else:

            # Search policy clauses if category matching
            # did not produce any scheme.

            clause_matches = []

            for clause in CLAUSES:

                clause_text = " ".join([

                    str(clause.get("scheme_name", "")),

                    str(clause.get("scheme_id", "")),

                    str(clause.get("clause_type", "")),

                    str(clause.get("text", ""))

                ]).lower()

                score = sum(
                    1 for word in question_words
                    if word in clause_text
                )

                if score:
                    clause_matches.append((
                        score,
                        clause
                    ))

            clause_matches.sort(
                key=lambda item: item[0],
                reverse=True
            )

            for _, clause in clause_matches[:5]:

                answer_parts.append(
                    clause.get("scheme_name", "Policy information")
                    + ": "
                    + clause.get("text", "")
                )

                sources.append({

                    "clause_id": clause.get("clause_id"),

                    "scheme": clause.get("scheme_name"),

                    "type": clause.get("clause_type"),

                    "text": clause.get("text"),

                    "version": clause.get("version")

                })

    # --------------------------------------------------
    # C. FINAL RESPONSE
    # --------------------------------------------------

    if answer_parts:

        answer = "\n\n".join(answer_parts)

        answer += (

            "\n\nNote: Recommendations are based on the "
            "scheme and policy information available in this "
            "project. Eligibility and application conditions "
            "must be verified with the official government "
            "department. This is not an official approval."

        )

    else:

        answer = (

            "Sorry, I couldn't find a matching scheme for that 🙏\n\n"
            "Could you tell me whether you are a student, farmer, "
            "woman, senior citizen or job seeker, or describe the "
            "help you need? I'll find the right schemes for you. 😊"

        )

    return jsonify({

        "answer": answer,

        "sources": sources,

        "schemes": [

            {
                "id": scheme.get("id"),
                "name": scheme.get("name"),
                "category": scheme.get("category"),
                "state": scheme.get("state"),
                "summary": scheme.get("summary"),
                "benefits": scheme.get("benefits"),
                "eligibility": scheme.get("eligibility"),
                "documents": scheme.get("documents"),
                "how_to_apply": scheme.get("how_to_apply"),
                "source_url": scheme.get("source_url")
            }

            for scheme in recommended_schemes[:10]

        ],

        "detected_categories": detected_categories,

        "detected_needs": detected_needs

    })


# ==================================================
# 26. ELIGIBILITY API
# ==================================================
#
# Rule-based check for the six schemes that have policy clauses in
# data/policy_clauses.jsonl. The rules follow the clause versions that
# are in force today (PM-KISAN v2, PMAY-G v2, all others v1).
# The dataset is a simplified project benchmark, not official guidance.

YES_NO = ["Yes", "No"]

ELIGIBILITY_FIELDS = {
    "age": {"label": "Age (years)", "type": "number", "min": 0, "max": 120},
    "gender": {"label": "Gender", "type": "select",
               "options": ["Female", "Male", "Other"]},
    "annual_income": {"label": "Annual family income (₹)", "type": "number", "min": 0},
    "occupation": {"label": "Occupation", "type": "select", "options": [
        "Farmer", "Agricultural Labourer", "Self Employed", "Private Employee",
        "Government Employee",
        "Government Employee (Class IV / Group D)",
        "Professional (Doctor / Engineer / Lawyer / CA / Architect)",
        "Fisherman / Fisherwoman", "Street Vendor",
        "Artisan / Craftsperson (traditional trade)",
        "Unemployed", "Other"]},
    "land_holding": {"label": "Do you own agricultural land in your name?",
                     "type": "select", "options": YES_NO},
    "land_acres": {"label": "Land owned (acres)", "type": "number", "min": 0,
                   "step": "any", "when": ["land_holding", "Yes"]},
    "income_tax_payer": {"label": "Did anyone in the family pay income tax last year?",
                         "type": "select", "options": YES_NO},
    "monthly_pension": {"label": "Monthly pension received (₹, 0 if none)",
                        "type": "number", "min": 0},
    "owns_motor_vehicle": {"label": "Does the family own a motorised vehicle?",
                           "type": "select", "options": YES_NO},
    "household_bpl": {"label": "Is the household Below Poverty Line (BPL)?",
                      "type": "select", "options": YES_NO},
    "secc_deprived": {"label": "Is the household listed as deprived in SECC?",
                      "type": "select", "options": YES_NO},
    "area": {"label": "Area of residence", "type": "select",
             "options": ["Rural", "Urban"]},
    "house_type": {"label": "Present house type", "type": "select",
                   "options": ["Houseless", "Kutcha", "Semi-pucca", "Pucca"]},
    "rooms": {"label": "Number of rooms in the house", "type": "number", "min": 0,
              "when": ["house_type", "Kutcha"]},
    "has_lpg_connection": {"label": "Does the household already have an LPG connection?",
                           "type": "select", "options": YES_NO},
    "has_girl_child": {"label": "Do you have a girl child?",
                       "type": "select", "options": YES_NO},
    "girl_child_age": {"label": "Age of the girl child (years)", "type": "number",
                       "min": 0, "max": 30, "when": ["has_girl_child", "Yes"]},
    "existing_ssy_accounts": {"label": "Sukanya Samriddhi accounts already held in the family",
                              "type": "number", "min": 0},

    # ---- fields used by the other (state / central) schemes ----
    "ap_resident": {"label": "Are you a resident (domicile) of Andhra Pradesh?",
                    "type": "select", "options": YES_NO},
    "has_bank_account": {"label": "Do you have a savings bank account?",
                         "type": "select", "options": YES_NO},
    "has_ration_card": {"label": "Does the household have a ration card?",
                        "type": "select", "options": YES_NO},
    "pension_category": {"label": "Which category do you belong to?", "type": "select",
                         "options": ["Elderly (60 years or above)", "Widow",
                                     "Person with disability",
                                     "Single woman / other vulnerable group",
                                     "None of these"]},
    "cultivates_land": {"label": "Do you cultivate agricultural land (as owner, tenant or sharecropper)?",
                        "type": "select", "options": YES_NO},
    "school_child": {"label": "Do you have a child studying in Class 1 to 12?",
                     "type": "select", "options": YES_NO},
    "is_student": {"label": "Are you currently a student (post-matric / college)?",
                   "type": "select", "options": YES_NO},
    "community": {"label": "Community", "type": "select",
                  "options": ["SC", "ST", "BC", "EBC", "Minority", "Other / OC"]},
    "pregnant_lactating": {"label": "Are you pregnant or a breastfeeding mother?",
                           "type": "select", "options": YES_NO},
    "first_child_or_girl": {"label": "Is this your first living child (or second child, if a girl)?",
                            "type": "select", "options": YES_NO,
                            "when": ["pregnant_lactating", "Yes"]},
    "non_farm_business": {"label": "Do you run or plan a non-farm business (trade, services, manufacturing)?",
                          "type": "select", "options": YES_NO},
    "has_vending_proof": {"label": "Do you have a vending certificate / letter of recommendation / survey ID?",
                          "type": "select", "options": YES_NO},

    # ---- education schemes ----
    "merit_admission_covered": {"label": "Are you admitted on merit (not management quota) to a top-ranked NIRF / government institution?",
                                "type": "select", "options": YES_NO},
    "above_80_percentile": {"label": "Did you score above the 80th percentile in your Class XII board stream?",
                            "type": "select", "options": YES_NO},
    "regular_degree_course": {"label": "Are you in a regular degree course (not distance / correspondence / diploma)?",
                              "type": "select", "options": YES_NO},
    "has_other_scholarship": {"label": "Do you already get another scholarship or fee reimbursement?",
                              "type": "select", "options": YES_NO},
    "govt_junior_college": {"label": "Do you study in a government junior (intermediate) college in Andhra Pradesh?",
                            "type": "select", "options": YES_NO},
}

SCHEME_FIELD_LIST = {
    "PMKISAN": ["occupation", "land_holding", "land_acres",
                "income_tax_payer", "monthly_pension"],
    "PMJAY": ["secc_deprived", "occupation", "owns_motor_vehicle",
              "income_tax_payer"],
    "NSAP_IGNOAPS": ["age", "household_bpl"],
    "PMAYG": ["area", "house_type", "rooms", "owns_motor_vehicle",
              "occupation", "income_tax_payer", "annual_income"],
    "PMUY": ["gender", "age", "household_bpl", "has_lpg_connection"],
    "SSY": ["has_girl_child", "girl_child_age", "existing_ssy_accounts"],

    # Andhra Pradesh schemes
    "AP_STREE_SHAKTI": ["ap_resident", "gender"],
    "AP_NTR_BHAROSA": ["ap_resident", "pension_category", "age", "household_bpl"],
    "AP_ANNADATA_SUKHIBHAVA": ["ap_resident", "cultivates_land", "occupation",
                               "income_tax_payer"],
    "AP_TALLIKI_VANDANAM": ["ap_resident", "school_child", "household_bpl"],
    "AP_DEEPAM_2": ["ap_resident", "gender", "has_ration_card", "has_lpg_connection"],
    "AP_NTR_VAIDYA_SEVA": ["ap_resident", "has_ration_card", "annual_income"],
    "AP_EPSS": ["ap_resident", "is_student", "community", "annual_income"],
    "AP_FARMER_REGISTRY": ["ap_resident", "cultivates_land"],
    "AP_FISHERIES_WELFARE": ["ap_resident", "occupation"],
    "AP_ZERO_POVERTY_P4": ["ap_resident", "household_bpl"],

    # Central schemes
    "CENTRAL_PMFBY": ["cultivates_land"],
    "CENTRAL_KCC": ["cultivates_land", "occupation"],
    "CENTRAL_PMMVY": ["gender", "age", "occupation", "pregnant_lactating",
                      "first_child_or_girl"],
    "CENTRAL_APY": ["age", "has_bank_account", "income_tax_payer"],
    "CENTRAL_PMJJBY": ["age", "has_bank_account"],
    "CENTRAL_PMSBY": ["age", "has_bank_account"],
    "CENTRAL_PMMY": ["age", "non_farm_business"],
    "CENTRAL_PM_SVANIDHI": ["occupation", "has_vending_proof"],
    "CENTRAL_PM_VISHWAKARMA": ["age", "occupation"],

    # Education schemes
    "CENTRAL_PM_VIDYALAXMI": ["is_student", "merit_admission_covered"],
    "CENTRAL_CSSS_COLLEGE": ["is_student", "above_80_percentile", "annual_income",
                             "regular_degree_course", "has_other_scholarship"],
    "AP_DOKKA_SEETHAMMA": ["is_student", "govt_junior_college"],
}

CORE_SCHEMES = ("PMKISAN", "PMJAY", "NSAP_IGNOAPS", "PMAYG", "PMUY", "SSY")

GOVT_JOBS = ("Government Employee", "Government Employee (Class IV / Group D)")

REGULAR_GOVT = "Government Employee"
PROFESSIONAL = "Professional (Doctor / Engineer / Lawyer / CA / Architect)"


def _num(values, key):
    return float(values[key])


def _check(ok, clause, passed_text, failed_text):
    return {"ok": bool(ok), "clause": clause,
            "passed": passed_text, "failed": failed_text}


def core_rules(scheme_id, v):

    if scheme_id == "PMKISAN":
        rules = [
            _check(v["land_holding"] == "Yes", "PMKISAN-v2-R1",
                   "You own cultivable agricultural land.",
                   "You do not own cultivable agricultural land in your name. "
                   "PM-KISAN is only for landholding farmer families."),
            _check(v["occupation"] != REGULAR_GOVT, "PMKISAN-v2-E1",
                   "No regular government employee in the household.",
                   "A serving or retired regular government employee in the "
                   "household is excluded from PM-KISAN."),
            _check(v["income_tax_payer"] == "No", "PMKISAN-v2-E2",
                   "You did not pay income tax last year.",
                   "Persons who paid income tax in the last assessment year "
                   "are excluded."),
            _check(_num(v, "monthly_pension") < 10000, "PMKISAN-v2-E3",
                   "Your monthly pension is below ₹10,000.",
                   "Retired pensioners drawing a monthly pension of ₹10,000 "
                   "or more are excluded."),
            _check(v["occupation"] != PROFESSIONAL, "PMKISAN-v2-E4",
                   "You are not a practising registered professional.",
                   "Practising professionals such as doctors, engineers, "
                   "lawyers, CAs and architects are excluded."),
        ]
        if v["land_holding"] == "Yes":
            rules.append(_check(
                _num(v, "land_acres") <= 5, "PMKISAN-v2-E5",
                "Your land holding is within the 5-acre limit.",
                "Households holding more than 5 acres of agricultural land "
                "are excluded under the current version of the rules."))
        return rules

    if scheme_id == "PMJAY":
        return [
            _check(v["secc_deprived"] == "Yes", "PMJAY-v1-R1",
                   "Your household is listed as deprived in SECC.",
                   "The household is not listed as deprived in the SECC "
                   "database, so it does not qualify for PM-JAY."),
            _check(v["occupation"] != REGULAR_GOVT, "PMJAY-v1-E1",
                   "No regular government employee already covered elsewhere.",
                   "Households with a regular government employee already "
                   "covered under another health scheme are excluded."),
            _check(v["owns_motor_vehicle"] == "No", "PMJAY-v1-E2",
                   "The household does not own a motorised vehicle.",
                   "Households owning a motorised vehicle are excluded."),
            _check(v["income_tax_payer"] == "No", "PMJAY-v1-E3",
                   "The household does not pay income tax.",
                   "Households of income tax payers are excluded."),
        ]

    if scheme_id == "NSAP_IGNOAPS":
        return [
            _check(_num(v, "age") >= 60, "NSAP_IGNOAPS-v1-R1",
                   "You are 60 years or older.",
                   "The applicant must be 60 years or older "
                   f"(entered age: {int(_num(v, 'age'))})."),
            _check(v["household_bpl"] == "Yes", "NSAP_IGNOAPS-v1-R2",
                   "Your household is below the poverty line.",
                   "The applicant must belong to a Below Poverty Line (BPL) "
                   "household."),
        ]

    if scheme_id == "PMAYG":
        houseless_or_kutcha = (
            v["house_type"] == "Houseless"
            or (v["house_type"] == "Kutcha" and _num(v, "rooms") <= 2)
        )
        if v["house_type"] in ("Semi-pucca", "Pucca"):
            house_reason = (f"The household already lives in a {v['house_type'].lower()} "
                            "house. Only houseless households or those in a kutcha "
                            "house with at most two rooms qualify.")
        else:
            house_reason = ("A kutcha house with more than two rooms does not qualify. "
                            "Only houseless households or kutcha houses with at most "
                            "two rooms are eligible.")
        return [
            _check(houseless_or_kutcha, "PMAYG-v2-R1",
                   "You are houseless or live in a kutcha house with two rooms or fewer.",
                   house_reason),
            _check(v["area"] == "Rural", "PMAYG-v2-R2",
                   "You live in a rural area.",
                   "PMAY-G assistance is available only for households in rural areas."),
            _check(v["owns_motor_vehicle"] == "No", "PMAYG-v2-E1",
                   "The household does not own a motorised vehicle.",
                   "Households owning a motorised two-, three- or four-wheeler "
                   "or fishing boat are excluded."),
            _check(v["occupation"] != REGULAR_GOVT, "PMAYG-v2-E2",
                   "No regular government employee in the household.",
                   "Households with a regular government employee are excluded."),
            _check(v["income_tax_payer"] == "No", "PMAYG-v2-E3",
                   "No family member pays income tax.",
                   "Households with a member paying income tax are excluded."),
            _check(_num(v, "annual_income") / 12 <= 15000, "PMAYG-v2-E4",
                   "Monthly household income is within ₹15,000.",
                   "Monthly household income (annual income ÷ 12 = "
                   f"₹{_num(v, 'annual_income') / 12:,.0f}) is above the "
                   "₹15,000 limit."),
        ]

    if scheme_id == "PMUY":
        return [
            _check(v["gender"] == "Female", "PMUY-v1-R1",
                   "The applicant is a woman.",
                   "The connection is given to adult women only."),
            _check(_num(v, "age") >= 18, "PMUY-v1-R1",
                   "The applicant is 18 years or older.",
                   "The applicant must be an adult (18 years or older)."),
            _check(v["household_bpl"] == "Yes", "PMUY-v1-R2",
                   "Your household is below the poverty line.",
                   "The applicant must belong to a BPL household."),
            _check(v["has_lpg_connection"] == "No", "PMUY-v1-E1",
                   "The household has no other LPG connection.",
                   "The household already has an LPG connection, so a new "
                   "connection cannot be given."),
        ]

    if scheme_id == "SSY":
        rules = [
            _check(v["has_girl_child"] == "Yes", "SSY-v1-R2",
                   "The family has a girl child.",
                   "A Sukanya Samriddhi account can only be opened for a girl child.")
        ]
        if v["has_girl_child"] == "Yes":
            rules.append(_check(
                _num(v, "girl_child_age") < 10, "SSY-v1-R3",
                "The girl child is below 10 years of age.",
                "The girl child must be below 10 years of age when the account "
                f"is opened (entered age: {_num(v, 'girl_child_age'):g})."))
        rules.append(_check(
            _num(v, "existing_ssy_accounts") < 2, "SSY-v1-E1",
            "The family is within the account limit.",
            "A family can hold at most two accounts (three if the second birth "
            "was twins or triplets); this family has already reached the limit."))
        return rules

    return []


def state_central_rules(scheme_id, v):
    """Indicative rules for the state and central schemes that come from
    the scheme catalogue (data/state_schemes.json)."""

    def resident():
        return _check(v.get("ap_resident") == "Yes", None,
                      "You are a resident of Andhra Pradesh.",
                      "This is an Andhra Pradesh scheme and is meant for "
                      "residents (domicile) of Andhra Pradesh.")

    def bpl():
        return _check(v.get("household_bpl") == "Yes", None,
                      "Your household is below the poverty line / eligible-category household.",
                      "The household must be below the poverty line (BPL / white ration card category).")

    def bank():
        return _check(v.get("has_bank_account") == "Yes", None,
                      "You have a savings bank account.",
                      "A savings bank account is required (premium / benefit is paid through it).")

    def age_between(low, high, label):
        a = int(_num(v, "age"))
        return _check(low <= a <= high, None,
                      f"Your age ({a}) is within the allowed {low}-{high} years.",
                      f"{label} requires an age of {low} to {high} years (entered age: {a}).")

    if scheme_id == "AP_STREE_SHAKTI":
        return [resident(),
                _check(v["gender"] in ("Female", "Other"), None,
                       "The scheme covers women, girls and transgender citizens.",
                       "Stree Shakti free travel is for women, girls and transgender citizens only.")]

    if scheme_id == "AP_NTR_BHAROSA":
        cat = v["pension_category"]
        rules = [resident(),
                 _check(cat != "None of these", None,
                        f"You belong to a pension category ({cat}).",
                        "The pension is for elderly persons, widows, persons with disability "
                        "or other notified vulnerable groups."),
                 bpl()]
        if cat.startswith("Elderly"):
            rules.append(_check(_num(v, "age") >= 60, None,
                                "You are 60 years or older.",
                                "Elderly pension requires an age of 60 years or above "
                                f"(entered age: {int(_num(v, 'age'))})."))
        return rules

    if scheme_id == "AP_ANNADATA_SUKHIBHAVA":
        return [resident(),
                _check(v["cultivates_land"] == "Yes", None,
                       "You cultivate agricultural land.",
                       "The scheme is for farmer households who cultivate agricultural land."),
                _check(v["occupation"] not in GOVT_JOBS[:1], None,
                       "No regular government employee in the household.",
                       "Households with a regular government employee are generally excluded "
                       "(similar to PM-KISAN conditions)."),
                _check(v["income_tax_payer"] == "No", None,
                       "No family member pays income tax.",
                       "Income-tax paying households are generally excluded.")]

    if scheme_id == "AP_TALLIKI_VANDANAM":
        return [resident(),
                _check(v["school_child"] == "Yes", None,
                       "You have a child studying in Class 1 to 12.",
                       "The benefit is for mothers/guardians of school-going children "
                       "(Class 1 to 12)."),
                bpl()]

    if scheme_id == "AP_DEEPAM_2":
        return [resident(),
                _check(v["gender"] == "Female", None,
                       "The applicant is a woman.",
                       "Deepam 2.0 is given to women beneficiaries of the household."),
                _check(v["has_ration_card"] == "Yes", None,
                       "The household has a ration card.",
                       "A ration card is required for Deepam 2.0."),
                _check(v["has_lpg_connection"] == "Yes", None,
                       "The household has an LPG connection.",
                       "Deepam 2.0 supports LPG cylinders, so the household must already "
                       "have an LPG connection.")]

    if scheme_id == "AP_NTR_VAIDYA_SEVA":
        inc = _num(v, "annual_income")
        return [resident(),
                _check(v["has_ration_card"] == "Yes", None,
                       "The household has a ration card.",
                       "A ration card is needed to be listed as a beneficiary family."),
                _check(inc <= 500000, None,
                       "Annual family income is within ₹5,00,000.",
                       f"Annual family income (₹{inc:,.0f}) is above the usual ₹5,00,000 limit.")]

    if scheme_id == "AP_EPSS":
        inc = _num(v, "annual_income")
        return [resident(),
                _check(v["is_student"] == "Yes", None,
                       "You are a student.",
                       "ePASS scholarships are for students in post-matric courses."),
                _check(v["community"] != "Other / OC", None,
                       f"Your community ({v['community']}) is covered.",
                       "ePASS scholarships are meant for SC, ST, BC, EBC and Minority "
                       "students; other categories are not covered."),
                _check(inc <= 250000, None,
                       "Annual family income is within ₹2,50,000.",
                       f"Annual family income (₹{inc:,.0f}) is above the usual ₹2,50,000 limit.")]

    if scheme_id == "AP_FARMER_REGISTRY":
        return [resident(),
                _check(v["cultivates_land"] == "Yes", None,
                       "You cultivate agricultural land.",
                       "Registration is for farmers who cultivate land.")]

    if scheme_id == "AP_FISHERIES_WELFARE":
        return [resident(),
                _check(v["occupation"] == "Fisherman / Fisherwoman", None,
                       "You are a fisher.",
                       "Fisheries welfare services are meant for fishers and fisher families.")]

    if scheme_id == "AP_ZERO_POVERTY_P4":
        return [resident(), bpl()]

    if scheme_id == "CENTRAL_PMFBY":
        return [_check(v["cultivates_land"] == "Yes", None,
                       "You cultivate land (owner, tenant or sharecropper are covered).",
                       "Crop insurance is for farmers who cultivate land and grow notified crops.")]

    if scheme_id == "CENTRAL_KCC":
        return [_check(v["cultivates_land"] == "Yes" or
                       v["occupation"] == "Fisherman / Fisherwoman", None,
                       "You are a cultivator or fisher.",
                       "Kisan Credit Card is for farmers (owners, tenants, sharecroppers) "
                       "and those in fisheries / animal husbandry.")]

    if scheme_id == "CENTRAL_PMMVY":
        rules = [_check(v["gender"] == "Female", None,
                        "The applicant is a woman.",
                        "PMMVY is for pregnant women and lactating mothers."),
                 _check(_num(v, "age") >= 19, None,
                        "You are 19 years or older.",
                        "The mother must be 19 years or older "
                        f"(entered age: {int(_num(v, 'age'))})."),
                 _check(v["pregnant_lactating"] == "Yes", None,
                        "You are pregnant or a breastfeeding mother.",
                        "The benefit is for pregnant or lactating mothers."),
                 _check(v["occupation"] not in GOVT_JOBS[:1], None,
                        "You are not a regular government employee.",
                        "Most regular government employees are excluded.")]
        if v["pregnant_lactating"] == "Yes":
            rules.append(_check(v["first_child_or_girl"] == "Yes", None,
                                "The child qualifies (first living child, or second girl child).",
                                "The benefit is for the first living child (and the second "
                                "child if it is a girl)."))
        return rules

    if scheme_id == "CENTRAL_APY":
        return [age_between(18, 40, "Atal Pension Yojana"), bank(),
                _check(v["income_tax_payer"] == "No", None,
                       "You are not an income tax payer.",
                       "Income tax payers are not eligible to join Atal Pension Yojana.")]

    if scheme_id == "CENTRAL_PMJJBY":
        return [age_between(18, 50, "PMJJBY"), bank()]

    if scheme_id == "CENTRAL_PMSBY":
        return [age_between(18, 70, "PMSBY"), bank()]

    if scheme_id == "CENTRAL_PMMY":
        return [_check(_num(v, "age") >= 18, None,
                       "You are 18 years or older.",
                       "The applicant must be an adult (18 years or older)."),
                _check(v["non_farm_business"] == "Yes", None,
                       "You have a non-farm business or business plan.",
                       "Mudra loans are for non-farm income-generating activities "
                       "(trade, services, manufacturing).")]

    if scheme_id == "CENTRAL_PM_SVANIDHI":
        return [_check(v["occupation"] == "Street Vendor", None,
                       "You are a street vendor.",
                       "PM SVANidhi is only for street vendors."),
                _check(v["has_vending_proof"] == "Yes", None,
                       "You have a vending certificate / recommendation / survey ID.",
                       "A vending certificate, letter of recommendation or survey "
                       "identification is required.")]

    if scheme_id == "CENTRAL_PM_VIDYALAXMI":
        return [_check(v["is_student"] == "Yes", None,
                       "You are a student.",
                       "PM-Vidyalaxmi is an education loan for students taking admission "
                       "in higher education."),
                _check(v["merit_admission_covered"] == "Yes", None,
                       "You are admitted on merit to a covered institution.",
                       "The loan is for students admitted on merit (not management quota) "
                       "to top-ranked NIRF institutions, top state government institutions "
                       "or Government of India institutions.")]

    if scheme_id == "CENTRAL_CSSS_COLLEGE":
        inc = _num(v, "annual_income")
        return [_check(v["is_student"] == "Yes", None,
                       "You are a college / university student.",
                       "The scholarship is for students in college or university courses."),
                _check(v["above_80_percentile"] == "Yes", None,
                       "You are above the 80th percentile in Class XII.",
                       "You must be above the 80th percentile of successful candidates "
                       "in your stream in the Class XII board exam."),
                _check(inc <= 450000, None,
                       "Annual family income is within ₹4,50,000.",
                       f"Annual family income (₹{inc:,.0f}) is above the ₹4,50,000 limit."),
                _check(v["regular_degree_course"] == "Yes", None,
                       "You are in a regular degree course.",
                       "Distance, correspondence and diploma courses are not covered."),
                _check(v["has_other_scholarship"] == "No", None,
                       "You do not receive another scholarship or fee reimbursement.",
                       "Students receiving another scholarship or fee reimbursement are "
                       "not eligible.")]

    if scheme_id == "AP_DOKKA_SEETHAMMA":
        return [_check(v["is_student"] == "Yes", None,
                       "You are a student.",
                       "The meal is for students."),
                _check(v["govt_junior_college"] == "Yes", None,
                       "You study in a government junior college in Andhra Pradesh.",
                       "The scheme covers students of government junior (intermediate) "
                       "colleges in Andhra Pradesh.")]

    if scheme_id == "CENTRAL_PM_VISHWAKARMA":
        return [_check(_num(v, "age") >= 18, None,
                       "You are 18 years or older.",
                       "The applicant must be 18 years or older."),
                _check(v["occupation"] == "Artisan / Craftsperson (traditional trade)", None,
                       "You work in a traditional craft / trade.",
                       "PM Vishwakarma is for artisans and craftspeople in the notified "
                       "traditional trades.")]

    return []


def eligibility_rules(scheme_id, v):

    if scheme_id in CORE_SCHEMES:
        return core_rules(scheme_id, v)

    return state_central_rules(scheme_id, v)


def find_scheme(scheme_id):

    return next(
        (x for x in scheme_list() if str(x.get("id")) == str(scheme_id)),
        None
    )


def split_documents(text):
    """Turn a 'documents' sentence into a checklist of items."""

    text = _strip_prefix(text).strip().rstrip(".")

    if not text:
        return []

    parts = re.split(r"\s*(?:;|,)\s*", text)

    items = []

    for part in parts:

        part = re.sub(r"^(and|or)\s+", "", part.strip(), flags=re.I)

        if part:
            items.append(part[0].upper() + part[1:])

    return items


def clean_text(value):
    """Plain text safe for the PDF's built-in font."""

    return (
        str(value or "")
        .replace("₹", "Rs. ")
        .replace("–", "-")
        .replace("—", "-")
        .replace("→", "->")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("✓", "")
        .encode("latin-1", "ignore")
        .decode("latin-1")
    )


@app.post("/api/eligibility")
@user_required
def api_eligibility():

    profile = request.get_json(silent=True) or {}

    scheme_id = str(profile.get("scheme_id", "")).strip()

    scheme = find_scheme(scheme_id)

    if not scheme:

        return jsonify({"error": "Please select a valid scheme."}), 400

    # Schemes added by the admin have no rule set. They are shown to the
    # user as "review" so that they read the conditions themselves.
    has_rules = scheme_id in SCHEME_FIELD_LIST

    # Collect the values the scheme needs and validate them.
    values = {}
    missing = []

    for key in SCHEME_FIELD_LIST.get(scheme_id, []):

        definition = ELIGIBILITY_FIELDS[key]

        condition = definition.get("when")

        if condition and str(profile.get(condition[0], "")) != condition[1]:
            continue

        raw = str(profile.get(key, "")).strip()

        if raw == "":
            missing.append(definition["label"])
            continue

        if definition["type"] == "select":

            if raw not in definition["options"]:
                return jsonify({"error": f"Invalid value for: {definition['label']}"}), 400

        else:

            try:
                number = float(raw)
            except ValueError:
                return jsonify({"error": f"Enter a valid number for: {definition['label']}"}), 400

            if number < 0:
                return jsonify({"error": f"{definition['label']} cannot be negative."}), 400

            raw = number

        values[key] = raw

    if missing:

        return jsonify({
            "error": "Please fill in: " + "; ".join(missing)
        }), 400

    # Fields that only exist when their condition is false get safe defaults.
    values.setdefault("land_holding", "No")

    rules = eligibility_rules(scheme_id, values) if has_rules else []

    failed = [r for r in rules if not r["ok"]]
    passed = [r for r in rules if r["ok"]]

    needs_review = not rules

    eligible = bool(rules) and not failed

    clauses_by_id = {c["clause_id"]: c for c in CLAUSES}

    reasons = [
        {
            "reason": r["failed"],
            "clause_id": r["clause"],
            "clause_text": clauses_by_id.get(r["clause"], {}).get("text", "")
        }
        for r in failed
    ]

    scheme_name = scheme.get("name", scheme_id)

    benefit = scheme.get("benefits", "")

    documents = split_documents(scheme.get("documents", ""))

    # Remember which schemes this user is eligible for, so that only
    # those can be downloaded.
    allowed = set(session.get("eligible_ids", []))

    if eligible:
        allowed.add(scheme_id)
    else:
        allowed.discard(scheme_id)

    session["eligible_ids"] = sorted(allowed)

    with get_db() as conn:

        conn.execute("""
            INSERT INTO eligibility_checks (
                user_id, scheme_id, scheme_name,
                benchmark_label, similarity
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            session.get("user_id"),
            scheme_id,
            scheme_name,
            "eligible" if eligible else (
                "review" if needs_review else "not eligible"
            ),
            round(100 * len(passed) / len(rules)) if rules else 0
        ))

    if scheme_id in CORE_SCHEMES:

        notice = (
            "This result is based on the simplified policy clauses in the "
            "project dataset. It is not an official government decision. "
            "Please verify the current rules with the responsible department."
        )

    else:

        notice = (
            "This is an indicative result based on the scheme summary in the "
            "catalogue. Final eligibility is decided by the responsible "
            "department, so please confirm on the official link."
        )

    return jsonify({
        "scheme": scheme_name,
        "scheme_id": scheme_id,
        "eligible": eligible,
        "needs_review": needs_review,
        "verdict": (
            "Eligible" if eligible
            else "Check Manually" if needs_review
            else "Not Eligible"
        ),
        "reasons": reasons,
        "met": [r["passed"] for r in passed],
        "benefit": benefit,
        "documents": documents,
        "how_to_apply": scheme.get("how_to_apply", ""),
        "eligibility_text": scheme.get("eligibility", ""),
        "official_url": scheme.get("source_url", ""),
        "official_name": scheme.get("source_name", ""),
        "download_url": (
            url_for("eligibility_download", scheme_id=scheme_id)
            if eligible else ""
        ),
        "notice": notice
    })


@app.get("/eligibility/download/<scheme_id>")
@user_required
def eligibility_download(scheme_id):

    if scheme_id not in session.get("eligible_ids", []):

        # After a new login the session list is empty, so also accept an
        # earlier "eligible" result saved for this user.
        with get_db() as conn:
            earlier = conn.execute("""
                SELECT 1 FROM eligibility_checks
                WHERE user_id = ? AND scheme_id = ?
                  AND benchmark_label = 'eligible'
                LIMIT 1
            """, (session.get("user_id"), scheme_id)).fetchone()

        if not earlier:

            flash("Please check your eligibility for this scheme first.")

            return redirect(url_for("eligibility"))

    scheme = find_scheme(scheme_id)

    if not scheme:
        return redirect(url_for("eligibility"))

    from io import BytesIO
    from flask import send_file
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    )
    from xml.sax.saxutils import escape

    def para(text):
        return escape(clean_text(text))

    base = getSampleStyleSheet()

    brand = ParagraphStyle(
        "brand", parent=base["Title"], fontSize=20, leading=24,
        textColor=colors.HexColor("#5548bd"), alignment=0, spaceAfter=2
    )
    sub = ParagraphStyle(
        "sub", parent=base["Normal"], fontSize=10, leading=14,
        textColor=colors.HexColor("#6b7488")
    )
    h2 = ParagraphStyle(
        "h2", parent=base["Heading2"], fontSize=13, leading=16,
        textColor=colors.HexColor("#202b45"), spaceBefore=14, spaceAfter=5
    )
    body = ParagraphStyle(
        "body", parent=base["Normal"], fontSize=10.5, leading=15
    )
    item = ParagraphStyle(
        "item", parent=body, leftIndent=14, bulletIndent=2, spaceAfter=2
    )
    small = ParagraphStyle(
        "small", parent=body, fontSize=8.5, leading=12,
        textColor=colors.HexColor("#6b7488")
    )

    story = [
        Paragraph("SchemeSaathi AI", brand),
        Paragraph("Eligibility Confirmation &amp; Application Guide", sub),
        Spacer(1, 10),
    ]

    name = clean_text(scheme.get("name", scheme_id))

    summary_rows = [
        ["Scheme", para(name)],
        ["Government", para(scheme.get("state", ""))],
        ["Category", para(scheme.get("category", ""))],
        ["Applicant", para(session.get("user_name", "User"))],
        ["Date checked", datetime.now().strftime("%d %b %Y")],
        ["Result", "ELIGIBLE"],
    ]

    table = Table(
        [[Paragraph("<b>%s</b>" % k, body), Paragraph(v, body)]
         for k, v in summary_rows],
        colWidths=[38 * mm, 128 * mm]
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0efff")),
        ("BACKGROUND", (1, -1), (1, -1), colors.HexColor("#e7f7ee")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d9d6f6")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)

    # Benefits
    story.append(Paragraph("Benefits", h2))
    story.append(Paragraph(
        para(scheme.get("benefits")
             or scheme.get("summary")
             or "Please see the official link for the latest benefits."),
        body
    ))

    # Documents
    story.append(Paragraph("Required documents to apply", h2))

    documents = split_documents(scheme.get("documents", ""))

    if documents:
        for doc in documents:
            story.append(Paragraph(para(doc), item, bulletText="[  ]"))
    else:
        story.append(Paragraph(
            "Please check the official link for the list of documents.", body
        ))

    # Eligibility
    if scheme.get("eligibility"):
        story.append(Paragraph("Eligibility conditions", h2))
        story.append(Paragraph(para(scheme["eligibility"]), body))

    # How to apply
    if scheme.get("how_to_apply"):
        story.append(Paragraph("How to apply", h2))
        story.append(Paragraph(para(scheme["how_to_apply"]), body))

    # Official link
    story.append(Paragraph("Official link", h2))

    url = scheme.get("source_url") or ""

    if url:
        story.append(Paragraph(
            '<link href="%s" color="#3b2fc4">%s</link>'
            % (escape(url, {'"': "&quot;"}), escape(url)),
            body
        ))
    else:
        story.append(Paragraph(
            "Official link not available. Please visit your nearest "
            "government office or the myScheme portal (www.myscheme.gov.in).",
            body
        ))

    story.append(Spacer(1, 16))
    story.append(Paragraph(
        "Disclaimer: This document is generated by SchemeSaathi AI from "
        "simplified scheme information and is not an official government "
        "approval or sanction. Final eligibility is decided by the "
        "responsible department. Please verify current rules and carry "
        "original documents when applying.",
        small
    ))

    buffer = BytesIO()

    SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=22 * mm, rightMargin=22 * mm,
        topMargin=20 * mm, bottomMargin=18 * mm,
        title=name + " - Eligibility Guide",
        author="SchemeSaathi AI"
    ).build(story)

    buffer.seek(0)

    filename = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "scheme"

    log_user_activity(
        "download",
        scheme_id=scheme_id,
        scheme_name=name,
        detail=f"{filename}_Eligibility_Guide.pdf"
    )

    return send_file(
        buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{filename}_Eligibility_Guide.pdf"
    )


# ==================================================
# 27. ADMIN ANALYTICS API
# ==================================================

@app.get("/api/admin/analytics")
@admin_required
def admin_analytics():

    with get_db() as conn:

        total_users = conn.execute("""
            SELECT COUNT(*)
            FROM users
            WHERE role = 'user'
        """).fetchone()[0]

        total_searches = conn.execute("""
            SELECT COUNT(*)
            FROM scheme_searches
        """).fetchone()[0]

        total_assistant_queries = conn.execute("""
            SELECT COUNT(*)
            FROM assistant_queries
        """).fetchone()[0]

        total_eligibility_checks = conn.execute("""
            SELECT COUNT(*)
            FROM eligibility_checks
        """).fetchone()[0]

        total_uploads = conn.execute("""
            SELECT COUNT(*)
            FROM policy_documents
        """).fetchone()[0]

        most_searched = conn.execute("""
            SELECT
                scheme_name,
                COUNT(*) AS search_count
            FROM scheme_searches
            WHERE scheme_name IS NOT NULL
            GROUP BY scheme_id, scheme_name
            ORDER BY search_count DESC
            LIMIT 10
        """).fetchall()

    return jsonify({

        "total_schemes": len(scheme_list()),

        "total_users": total_users,

        "total_searches": total_searches,

        "total_assistant_queries": total_assistant_queries,

        "total_eligibility_checks": total_eligibility_checks,

        "total_uploads": total_uploads,

        "most_searched_schemes": [

            dict(row) for row in most_searched

        ]

    })


# ==================================================
# 28. FILE SIZE ERROR HANDLER
# ==================================================

@app.errorhandler(413)
def file_too_large(error):

    flash("PDF is too large. Maximum allowed size is 16 MB.")

    return redirect(url_for("admin", page="add-scheme"))


# ==================================================
# 29. RUN APPLICATION
# ==================================================

if __name__ == "__main__":

    app.run(
        debug=True
    )