"""
Application-wide constants.

The board slug lists (GREENHOUSE_COMPANIES, LEVER_COMPANIES, ASHBY_COMPANIES)
and LOCATIONS live in model/Companies.py so this file stays readable.

All SQL used by the application is defined here so the schema can be reviewed
in one place.
"""

from pathlib import Path

from model.Companies import (
    ASHBY_COMPANIES,
    GREENHOUSE_COMPANIES,
    LEVER_COMPANIES,
    LOCATIONS,
)

# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #

APPLICATION_NAME = "Application Helper"

# Anchored to the project root rather than the working directory so the
# application always opens the same database no matter where it is launched
# from (IDE, terminal, desktop shortcut).
PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATABASE = PROJECT_ROOT / "database" / "application_helper.db"

# --------------------------------------------------------------------------- #
# Networking
# --------------------------------------------------------------------------- #

HTTP_OK = 200
HTTP_NOT_FOUND = 404
HTTP_TOO_MANY_REQUESTS = 429

MAX_CONNECTIONS = 64

REQUEST_TIMEOUT = 20
CONNECT_TIMEOUT = 10

MAX_RETRIES = 3
RETRY_BACKOFF = 1.5
RETRY_STATUS = (408, 425, 429, 500, 502, 503, 504)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}

# --------------------------------------------------------------------------- #
# Job boards
# --------------------------------------------------------------------------- #

PLATFORM_GREENHOUSE = "Greenhouse"
PLATFORM_LEVER = "Lever"
PLATFORM_ASHBY = "Ashby"

GREENHOUSE_API_BASE = "https://boards-api.greenhouse.io/v1/boards"
LEVER_API_BASE = "https://api.lever.co/v0/postings"
ASHBY_API_BASE = "https://api.ashbyhq.com/posting-api/job-board"

# platform -> list of board slugs. Comment a line out to skip that platform.
BOARDS = {
    PLATFORM_GREENHOUSE: GREENHOUSE_COMPANIES,
    PLATFORM_LEVER: LEVER_COMPANIES,
    PLATFORM_ASHBY: ASHBY_COMPANIES,
}

# Greenhouse only returns job descriptions when asked, which makes each
# response roughly ten times larger. Leaving this on means job pages actually
# have content; turn it off for a faster, smaller scrape.
GREENHOUSE_INCLUDE_CONTENT = True

# Descriptions are stored as-is for display. A hard cap keeps a single
# pathological posting from bloating the database.
MAX_DESCRIPTION_CHARS = 40_000

# Empty list (or a list containing only "") means "keep every posting".
KEYWORDS = []

# Board refresh cadence, in seconds.
BOARD_MAX_AGE = 86_400

# A slug that 404s repeatedly is a board that no longer exists. Thousands of
# the configured slugs are dead, so they are parked instead of being retried
# on every refresh. This is the single largest refresh speed-up.
DEAD_BOARD_FAILURES = 3
DEAD_BOARD_MAX_AGE = 30 * 86_400

# How many jobs are buffered before being written to SQLite.
SCRAPER_DATABASE_BATCH_SIZE = 500

# --------------------------------------------------------------------------- #
# Geocoding
# --------------------------------------------------------------------------- #

GEOCODER_DATABASE_BATCH_SIZE = 25

# Nominatim's public service allows roughly one request per second.
GEOCODER_REQUEST_DELAY = 1.1
GEOCODER_REQUEST_TIMEOUT = 10

# Locations that can never be resolved to a pin. Checking them wastes a
# second each and pollutes the failure cache.
NON_GEOCODABLE_LOCATIONS = frozenset(
    {
        "",
        "anywhere",
        "distributed",
        "flexible",
        "global",
        "multiple locations",
        "n/a",
        "na",
        "none",
        "remote",
        "remote us",
        "remote usa",
        "unspecified",
        "various",
        "worldwide",
    }
)

# Failed lookups are cached, but not forever.
GEOCODER_FAILURE_MAX_AGE = 14 * 86_400

# --------------------------------------------------------------------------- #
# UI
# --------------------------------------------------------------------------- #

# Upper bound on rows held by the jobs table. Local search filters the loaded
# rows; the database filter narrows the query itself.
MAX_TABLE_ROWS = 20_000

SEARCH_DEBOUNCE_MS = 200

LOADING_HINTS = [
    "Initializing Application Helper...",
    "Connecting to job boards...",
    "Searching company career pages...",
    "Collecting listings from Greenhouse...",
    "Collecting listings from Lever...",
    "Collecting listings from Ashby...",
    "Filtering relevant opportunities...",
    "Analyzing job titles and keywords...",
    "Updating your job database...",
    "Preparing your results...",
    "Almost finished...",
]

HTML_BLOCK_TAGS = ["p", "br", "li", "div", "h1", "h2", "h3", "h4"]

# --------------------------------------------------------------------------- #
# SQL -- jobs
# --------------------------------------------------------------------------- #

# cityKey is stored rather than derived at query time so map markers and
# location pages are a single indexed lookup instead of a table scan.
CREATE_JOBS_TABLE = """
                    CREATE TABLE IF NOT EXISTS jobs (
                                                        id                  TEXT    PRIMARY KEY,
                                                        title               TEXT    NOT NULL DEFAULT '',
                                                        company             TEXT    NOT NULL DEFAULT '',
                                                        location            TEXT    NOT NULL DEFAULT '',
                                                        cityKey             TEXT    NOT NULL DEFAULT '',
                                                        url                 TEXT    NOT NULL DEFAULT '',
                                                        platform            TEXT    NOT NULL DEFAULT '',
                                                        description         TEXT    NOT NULL DEFAULT '',
                                                        rawDescription      TEXT    NOT NULL DEFAULT '',
                                                        pay                 TEXT    NOT NULL DEFAULT '',
                                                        firstPublished      TEXT    NOT NULL DEFAULT '',
                                                        lastUpdated         TEXT    NOT NULL DEFAULT '',
                                                        applicationDeadline TEXT    NOT NULL DEFAULT '',
                                                        score               REAL    NOT NULL DEFAULT 0.0,
                                                        "rank"              INTEGER NOT NULL DEFAULT 0,
                                                        seen                INTEGER NOT NULL DEFAULT 0
                    ) \
                    """

CREATE_JOBS_INDEXES = [
    'CREATE INDEX IF NOT EXISTS idxJobsCompany  ON jobs(company)',
    'CREATE INDEX IF NOT EXISTS idxJobsTitle    ON jobs(title)',
    'CREATE INDEX IF NOT EXISTS idxJobsLocation ON jobs(location)',
    'CREATE INDEX IF NOT EXISTS idxJobsCityKey  ON jobs(cityKey)',
    'CREATE INDEX IF NOT EXISTS idxJobsPlatform ON jobs(platform)',
    'CREATE INDEX IF NOT EXISTS idxJobsOrder    ON jobs(score DESC, "rank" DESC)',
]

# Re-scraping an existing posting refreshes its content but never clobbers the
# "seen" flag, and never blanks a description we already had.
UPSERT_JOB = """
             INSERT INTO jobs (
                 id, title, company, location, cityKey, url, platform,
                 description, rawDescription, pay,
                 firstPublished, lastUpdated, applicationDeadline,
                 score, "rank"
             )
             VALUES (
                        :id, :title, :company, :location, :cityKey, :url, :platform,
                        :description, :rawDescription, :pay,
                        :firstPublished, :lastUpdated, :applicationDeadline,
                        :score, :rank
                    )
                 ON CONFLICT(id) DO UPDATE SET
                 title               = excluded.title,
                                        company             = excluded.company,
                                        location            = excluded.location,
                                        cityKey             = excluded.cityKey,
                                        url                 = excluded.url,
                                        platform            = excluded.platform,
                                        description         = CASE WHEN excluded.description    <> ''
                                        THEN excluded.description    ELSE jobs.description    END,
    rawDescription      = CASE WHEN excluded.rawDescription <> ''
                               THEN excluded.rawDescription ELSE jobs.rawDescription END,
    pay                 = excluded.pay,
    firstPublished      = CASE WHEN jobs.firstPublished = ''
                               THEN excluded.firstPublished ELSE jobs.firstPublished END,
    lastUpdated         = excluded.lastUpdated,
    applicationDeadline = excluded.applicationDeadline,
    score               = excluded.score,
    "rank"              = excluded."rank" \
             """

# Columns needed to render the jobs table. Selecting these instead of
# SELECT * avoids pulling megabytes of stored HTML into the UI thread.
JOB_LIST_COLUMNS = (
    "id",
    "title",
    "company",
    "location",
    "cityKey",
    "platform",
    "pay",
    "url",
    "score",
    "seen",
)

# --------------------------------------------------------------------------- #
# SQL -- board cache
# --------------------------------------------------------------------------- #

CREATE_BOARD_CACHE_TABLE = """
                           CREATE TABLE IF NOT EXISTS board_cache (
                                                                      platform     TEXT    NOT NULL,
                                                                      company      TEXT    NOT NULL,
                                                                      lastScraped  REAL    NOT NULL DEFAULT 0,
                                                                      lastFailed   REAL    NOT NULL DEFAULT 0,
                                                                      failureCount INTEGER NOT NULL DEFAULT 0,
                                                                      jobCount     INTEGER NOT NULL DEFAULT 0,
                                                                      PRIMARY KEY (platform, company)
                               ) \
                           """

MARK_BOARD_SCRAPED = """
                     INSERT INTO board_cache (platform, company, lastScraped, jobCount)
                     VALUES (?, ?, ?, ?)
                         ON CONFLICT(platform, company) DO UPDATE SET
                         lastScraped  = excluded.lastScraped,
                                                               jobCount     = excluded.jobCount,
                                                               failureCount = 0 \
                     """

MARK_BOARD_FAILED = """
                    INSERT INTO board_cache (platform, company, lastFailed, failureCount)
                    VALUES (?, ?, ?, 1)
                        ON CONFLICT(platform, company) DO UPDATE SET
                        lastFailed   = excluded.lastFailed,
                                                              failureCount = board_cache.failureCount + 1 \
                    """

INITIALIZE_BOARD_CACHE = """
                         INSERT OR IGNORE INTO board_cache (platform, company, lastScraped)
                         SELECT platform, company, ?
                         FROM jobs
                         WHERE TRIM(platform) <> ''
                           AND TRIM(company) <> '' \
                         """

# --------------------------------------------------------------------------- #
# SQL -- locations
# --------------------------------------------------------------------------- #

# Keyed by cityKey, matching how the geocoder and map actually look locations
# up. latitude/longitude are nullable so failed lookups can be cached.
CREATE_LOCATIONS_TABLE = """
                         CREATE TABLE IF NOT EXISTS locations (
                                                                  cityKey     TEXT PRIMARY KEY,
                                                                  location    TEXT NOT NULL DEFAULT '',
                                                                  latitude    REAL,
                                                                  longitude   REAL,
                                                                  lastChecked REAL NOT NULL DEFAULT 0
                         ) \
                         """

UPSERT_LOCATION = """
                  INSERT INTO locations (cityKey, location, latitude, longitude, lastChecked)
                  VALUES (?, ?, ?, ?, ?)
                      ON CONFLICT(cityKey) DO UPDATE SET
                      location    = CASE WHEN excluded.location <> ''
                                                  THEN excluded.location ELSE locations.location END,
    latitude    = excluded.latitude,
    longitude   = excluded.longitude,
    lastChecked = excluded.lastChecked \
                  """

# One row per pinned city, with the number of postings there. Replaces
# loading every job into memory just to count them.
SELECT_MAP_MARKERS = """
                     SELECT
                         l.cityKey   AS cityKey,
                         l.location  AS location,
                         l.latitude  AS latitude,
                         l.longitude AS longitude,
                         COUNT(j.id) AS total
                     FROM locations AS l
                              JOIN jobs AS j ON j.cityKey = l.cityKey
                     WHERE l.latitude IS NOT NULL
                       AND l.longitude IS NOT NULL
                     GROUP BY l.cityKey, l.location, l.latitude, l.longitude
                     ORDER BY total DESC \
                     """

# --------------------------------------------------------------------------- #
# SQL -- resumes
# --------------------------------------------------------------------------- #

CREATE_RESUMES_TABLE = """
                       CREATE TABLE IF NOT EXISTS resumes (
                                                              id             INTEGER PRIMARY KEY AUTOINCREMENT,
                                                              filename       TEXT NOT NULL,
                                                              filepath       TEXT NOT NULL,
                                                              extracted_text TEXT,
                                                              upload_date    TEXT NOT NULL
                       ) \
                       """

CREATE_RESUME_ANALYSIS_TABLE = """
                               CREATE TABLE IF NOT EXISTS resume_analysis (
                                                                              id               INTEGER PRIMARY KEY AUTOINCREMENT,
                                                                              resume_id        INTEGER NOT NULL,
                                                                              summary          TEXT,
                                                                              skills           TEXT,
                                                                              missing_keywords TEXT,
                                                                              score            INTEGER,
                                                                              FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE CASCADE
                                   ) \
                               """

CREATE_RESUME_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idxResumeAnalysisResume "
    "ON resume_analysis(resume_id)",
]

RESUME_FILE_FILTER = (
    "Resume Files (*.pdf *.docx *.txt *.md *.rtf *.odt);;All Files (*)"
)

# --------------------------------------------------------------------------- #
# Resume parsing
# --------------------------------------------------------------------------- #

SECTION_NAMES = {
    "education": [
        "education",
        "academic background",
        "academics",
        "education and training",
    ],
    "experience": [
        "experience",
        "work experience",
        "employment",
        "employment history",
        "professional experience",
        "work history",
        "relevant experience",
    ],
    "projects": [
        "projects",
        "personal projects",
        "selected projects",
        "academic projects",
    ],
    "skills": [
        "skills",
        "technical skills",
        "technologies",
        "technical proficiencies",
        "core competencies",
        "tools",
    ],
    "certifications": [
        "certifications",
        "licenses",
        "licenses and certifications",
        "certificates",
    ],
    "summary": [
        "summary",
        "objective",
        "profile",
        "professional summary",
        "about me",
    ],
    "awards": ["awards", "honors", "achievements"],
}

# Recognises "Jul '19 - Current", "July 2019 - Present", "07/2019 - 12/2021"
# and "2019 - 2021".
#
# The leading and trailing guards stop a bare year from being pulled out of a
# longer token, so "$120,000 - 150,000" and "ID 20192-20205" are not read as
# employment dates.
DATE_PATTERN = r"""
(?<![\w$%/.\-])
(?P<start>
    (?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*['\u2019]?\d{2,4})
  | (?:\d{1,2}[/.\-]\d{4})
  | (?:\d{4})
)
\s*(?:[-\u2013\u2014]|\bto\b)\s*
(?P<end>
    Current|Present|Now|Ongoing
  | (?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*['\u2019]?\d{2,4})
  | (?:\d{1,2}[/.\-]\d{4})
  | (?:\d{4})
)
(?![\w%])
"""

# Words that identify the "job title" half of a header line such as
# "Acme Corp | Software Engineer". Used to decide which side of a separator
# holds the title, since resumes write the two halves in either order.
JOB_TITLE_HINTS = frozenset(
    {
        "accountant", "administrator", "advisor", "agent", "analyst",
        "apprentice", "architect", "artist", "assistant", "associate",
        "attendant", "ceo", "cfo", "chef", "chief", "clerk", "consultant",
        "coordinator", "coo", "counselor", "cto", "designer", "developer",
        "director", "driver", "editor", "engineer", "executive", "founder",
        "head", "instructor", "intern", "internship", "lead", "manager",
        "nurse", "officer", "operator", "paralegal", "partner", "president",
        "professor", "programmer", "recruiter", "representative", "researcher",
        "scientist", "specialist", "strategist", "supervisor", "teacher",
        "technician", "trainer", "tutor", "valet", "volunteer", "writer",
    }
)

EMAIL_PATTERN = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"

# Requires real phone punctuation so that year ranges and ID numbers are not
# picked up as phone numbers.
PHONE_PATTERN = r"""
(?<!\d)
(?:\+?1[\s.-]?)?
(?:\(\d{3}\)\s?|\d{3}[\s.-])
\d{3}[\s.-]\d{4}
(?!\d)
"""

SKILL_SPLIT_PATTERN = r"[,;/|\u2022\u00b7\u2013\u2014]|\s{3,}"