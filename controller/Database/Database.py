"""
SQLite persistence for scraped jobs and geocoded locations.

Each thread keeps one connection open rather than opening and closing a file
handle for every call. Combined with write-ahead logging this lets the
scraper write while the UI reads.

The board cache lets a refresh skip boards that were scraped recently, and
parks boards whose slug no longer exists so they are not retried forever.

Location caching is keyed on cityKey so that every job-location string
belonging to the same city shares one geocoded coordinate.
"""

import sqlite3
import threading
import time
from contextlib import contextmanager

from model.Constants import (
    BOARD_MAX_AGE,
    CREATE_BOARD_CACHE_TABLE,
    CREATE_JOBS_INDEXES,
    CREATE_JOBS_TABLE,
    CREATE_LOCATIONS_TABLE,
    DATABASE,
    DEAD_BOARD_FAILURES,
    DEAD_BOARD_MAX_AGE,
    GEOCODER_FAILURE_MAX_AGE,
    INITIALIZE_BOARD_CACHE,
    JOB_LIST_COLUMNS,
    MARK_BOARD_FAILED,
    MARK_BOARD_SCRAPED,
    SELECT_MAP_MARKERS,
    UPSERT_JOB,
    UPSERT_LOCATION,
)
# cityKey is re-exported here because several widgets reach for it through
# the database module.
from model.JobData import JobData, cityKey

_LOCAL = threading.local()


# --------------------------------------------------------------------------- #
# Connection
# --------------------------------------------------------------------------- #

def getThreadConnection():
    """
    Return this thread's SQLite connection, opening it on first use.

    Returns:
        SQLite connection configured for concurrent use.
    """

    myConnection = getattr(
        _LOCAL,
        "connection",
        None,
    )

    if myConnection is not None:
        return myConnection

    DATABASE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    myConnection = sqlite3.connect(
        DATABASE,
        timeout=30.0,
    )

    myConnection.row_factory = sqlite3.Row

    # Write-ahead logging lets the scraper write while the UI reads.
    myConnection.execute("PRAGMA journal_mode = WAL")
    myConnection.execute("PRAGMA synchronous = NORMAL")
    myConnection.execute("PRAGMA busy_timeout = 30000")
    myConnection.execute("PRAGMA temp_store = MEMORY")
    myConnection.execute("PRAGMA cache_size = -40000")
    myConnection.execute("PRAGMA foreign_keys = ON")

    _LOCAL.connection = myConnection

    return myConnection


def closeThreadConnection():
    """
    Close this thread's connection.

    Worker threads call this when they finish so connections do not
    accumulate for the life of the process.
    """

    myConnection = getattr(
        _LOCAL,
        "connection",
        None,
    )

    if myConnection is None:
        return

    try:
        myConnection.close()

    finally:
        _LOCAL.connection = None


@contextmanager
def getDatabaseConnection():
    """
    Yield this thread's connection inside a transaction.

    The transaction commits when the block exits successfully and rolls back
    if an exception is raised.

    Yields:
        SQLite database connection.
    """

    myConnection = getThreadConnection()

    try:

        yield myConnection

        myConnection.commit()

    except Exception:

        myConnection.rollback()

        raise


# --------------------------------------------------------------------------- #
# Initialization
# --------------------------------------------------------------------------- #

# Columns every table is expected to have. A database written by an older
# version is brought forward by adding whatever is missing, which is why a
# scrape against an old board_cache no longer fails with "no such column".
EXPECTED_COLUMNS = {
    "jobs": (
        ("cityKey", "TEXT NOT NULL DEFAULT ''"),
        ("description", "TEXT NOT NULL DEFAULT ''"),
        ("rawDescription", "TEXT NOT NULL DEFAULT ''"),
        ("pay", "TEXT NOT NULL DEFAULT ''"),
        ("firstPublished", "TEXT NOT NULL DEFAULT ''"),
        ("lastUpdated", "TEXT NOT NULL DEFAULT ''"),
        ("applicationDeadline", "TEXT NOT NULL DEFAULT ''"),
        ("score", "REAL NOT NULL DEFAULT 0.0"),
        ("rank", "INTEGER NOT NULL DEFAULT 0"),
        ("seen", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "board_cache": (
        ("lastScraped", "REAL NOT NULL DEFAULT 0"),
        ("lastFailed", "REAL NOT NULL DEFAULT 0"),
        ("failureCount", "INTEGER NOT NULL DEFAULT 0"),
        ("jobCount", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "locations": (
        ("location", "TEXT NOT NULL DEFAULT ''"),
        ("lastChecked", "REAL NOT NULL DEFAULT 0"),
    ),
    "resumes": (
        ("filename", "TEXT NOT NULL DEFAULT ''"),
        ("filepath", "TEXT NOT NULL DEFAULT ''"),
        ("extracted_text", "TEXT"),
        ("upload_date", "TEXT NOT NULL DEFAULT ''"),
    ),
    "resume_analysis": (
        ("summary", "TEXT"),
        ("skills", "TEXT"),
        ("missing_keywords", "TEXT"),
        ("score", "INTEGER"),
    ),
}


def getColumns(theConnection, theTable):
    """
    Return the column names of a table.

    Args:
        theConnection: Open connection.
        theTable: Table name.

    Returns:
        Set of column names, empty when the table does not exist.
    """

    myRows = theConnection.execute(
        f"PRAGMA table_info({theTable})"
    ).fetchall()

    return {
        myRow["name"]
        for myRow in myRows
    }


def addMissingColumns(theConnection, theTable):
    """
    Add any columns a newer version expects to an existing table.

    Tables that do not exist yet are left alone; they are created with the
    current definition immediately afterwards.

    Args:
        theConnection: Open connection.
        theTable: Table name.
    """

    myExisting = getColumns(
        theConnection,
        theTable,
    )

    if not myExisting:
        return

    for myColumn, myDefinition in EXPECTED_COLUMNS.get(theTable, ()):

        if myColumn in myExisting:
            continue

        # The identifier is always quoted so reserved words such as "rank"
        # are handled the same way as any other column.
        theConnection.execute(
            f'ALTER TABLE {theTable} '
            f'ADD COLUMN "{myColumn}" {myDefinition}'
        )


def migrateSchema(theConnection):
    """
    Bring an older database file up to the current schema.

    The previous locations table was keyed on the raw location string while
    every query used cityKey, so that table is rebuilt. Every other table
    gains whatever columns a newer version added, and jobs.cityKey is
    backfilled from the rows already stored.

    Args:
        theConnection: Open connection.
    """

    myLocationColumns = getColumns(
        theConnection,
        "locations",
    )

    if (
            myLocationColumns
            and "cityKey" not in myLocationColumns
    ):

        # The cache is derived data and cheap to rebuild, so the incompatible
        # table is simply replaced.
        theConnection.execute(
            "DROP TABLE locations"
        )

        theConnection.execute(
            CREATE_LOCATIONS_TABLE
        )

    myBoardColumns = getColumns(
        theConnection,
        "board_cache",
    )

    if (
            myBoardColumns
            and "failureCount" not in myBoardColumns
    ):

        # The old table declared lastScraped NOT NULL with no default, so a
        # failure row could not be inserted into it. Rebuilding is simpler
        # than patching columns on, and the refresh timestamps are kept.
        theConnection.execute(
            "ALTER TABLE board_cache RENAME TO board_cache_old"
        )

        theConnection.execute(
            CREATE_BOARD_CACHE_TABLE
        )

        theConnection.execute(
            """
            INSERT OR IGNORE INTO board_cache (platform, company, lastScraped)
            SELECT platform, company, lastScraped
            FROM board_cache_old
            """
        )

        theConnection.execute(
            "DROP TABLE board_cache_old"
        )

    myNeedsCityKey = (
            "cityKey" not in getColumns(
        theConnection,
        "jobs",
    )
    )

    for myTable in EXPECTED_COLUMNS:

        addMissingColumns(
            theConnection,
            myTable,
        )

    if myNeedsCityKey and getColumns(theConnection, "jobs"):

        myRows = theConnection.execute(
            "SELECT id, location FROM jobs"
        ).fetchall()

        theConnection.executemany(
            "UPDATE jobs SET cityKey = ? WHERE id = ?",
            [
                (
                    cityKey(myRow["location"]),
                    myRow["id"],
                )
                for myRow in myRows
            ],
        )


def initDatabase(theDeleteExisting=False):
    """
    Create or upgrade the database tables and indexes.

    Existing jobs are preserved unless theDeleteExisting is True.

    Args:
        theDeleteExisting: Delete all existing jobs when True.
    """

    with getDatabaseConnection() as myConnection:

        migrateSchema(
            myConnection
        )

        myConnection.execute(CREATE_JOBS_TABLE)
        myConnection.execute(CREATE_LOCATIONS_TABLE)
        myConnection.execute(CREATE_BOARD_CACHE_TABLE)

        for myStatement in CREATE_JOBS_INDEXES:

            myConnection.execute(
                myStatement
            )

        if theDeleteExisting:

            myConnection.execute("DELETE FROM jobs")
            myConnection.execute("DELETE FROM locations")
            myConnection.execute("DELETE FROM board_cache")

        else:

            # An existing database should not trigger a complete re-scrape
            # the first time the board cache is introduced.
            myConnection.execute(
                INITIALIZE_BOARD_CACHE,
                (
                    time.time(),
                ),
            )


# --------------------------------------------------------------------------- #
# Board cache
# --------------------------------------------------------------------------- #

def getStaleBoards(
        theBoards,
        theMaxAge=BOARD_MAX_AGE,
):
    """
    Return configured boards that are due for a refresh.

    A board is stale when it has never been scraped or its timestamp has
    expired. Boards that have failed repeatedly are parked until
    DEAD_BOARD_MAX_AGE has elapsed, which removes thousands of guaranteed
    404s from every refresh.

    Args:
        theBoards: Dictionary of platform name to company slugs.
        theMaxAge: Maximum acceptable cache age in seconds.

    Returns:
        Dictionary containing only the boards worth requesting.
    """

    myNow = time.time()
    myCutoff = myNow - theMaxAge
    myDeadCutoff = myNow - DEAD_BOARD_MAX_AGE

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            """
            SELECT platform, company, lastScraped, lastFailed, failureCount
            FROM board_cache
            """
        ).fetchall()

    myCachedBoards = {
        (
            myRow["platform"],
            myRow["company"],
        ): myRow
        for myRow in myRows
    }

    myStaleBoards = {}

    for (
            myPlatform,
            myCompanies,
    ) in theBoards.items():

        myStaleCompanies = []

        for myCompany in myCompanies:

            myRow = myCachedBoards.get(
                (
                    myPlatform,
                    myCompany,
                )
            )

            if myRow is None:

                myStaleCompanies.append(
                    myCompany
                )

                continue

            myIsDead = (
                    myRow["failureCount"] >= DEAD_BOARD_FAILURES
                    and myRow["lastFailed"] > myDeadCutoff
            )

            if myIsDead:
                continue

            if myRow["lastScraped"] < myCutoff:

                myStaleCompanies.append(
                    myCompany
                )

        if myStaleCompanies:

            myStaleBoards[myPlatform] = myStaleCompanies

    return myStaleBoards


def markBoardScraped(
        thePlatform,
        theCompany,
        theJobCount=0,
):
    """
    Mark one board as successfully scraped.

    Args:
        thePlatform: Job board platform.
        theCompany: Company slug.
        theJobCount: Number of postings the board returned.
    """

    markBoardsScraped(
        [
            (
                thePlatform,
                theCompany,
                theJobCount,
            )
        ]
    )


def markBoardsScraped(theBoards):
    """
    Mark multiple boards as successfully scraped in one transaction.

    Args:
        theBoards: Iterable of (platform, company) or
            (platform, company, jobCount) tuples.
    """

    if not theBoards:
        return

    myTimestamp = time.time()

    myParameters = []

    for myBoard in theBoards:

        myPlatform, myCompany = myBoard[0], myBoard[1]

        myJobCount = (
            myBoard[2]
            if len(myBoard) > 2
            else 0
        )

        myParameters.append(
            (
                myPlatform,
                myCompany,
                myTimestamp,
                int(myJobCount),
            )
        )

    with getDatabaseConnection() as myConnection:

        myConnection.executemany(
            MARK_BOARD_SCRAPED,
            myParameters,
        )


def markBoardsFailed(theBoards):
    """
    Record a failed board request.

    Args:
        theBoards: Iterable of (platform, company) tuples.
    """

    if not theBoards:
        return

    myTimestamp = time.time()

    myParameters = [
        (
            myPlatform,
            myCompany,
            myTimestamp,
        )
        for (
            myPlatform,
            myCompany,
        ) in theBoards
    ]

    with getDatabaseConnection() as myConnection:

        myConnection.executemany(
            MARK_BOARD_FAILED,
            myParameters,
        )


def getBoardCacheCount():
    """
    Return the number of boards currently tracked by the cache.

    Returns:
        Number of cached boards.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            "SELECT COUNT(*) FROM board_cache"
        ).fetchone()[0]


def getDeadBoardCount():
    """
    Return the number of boards currently parked as dead.

    Returns:
        Number of parked boards.
    """

    myDeadCutoff = (
            time.time()
            - DEAD_BOARD_MAX_AGE
    )

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            """
            SELECT COUNT(*)
            FROM board_cache
            WHERE failureCount >= ?
              AND lastFailed > ?
            """,
            (
                DEAD_BOARD_FAILURES,
                myDeadCutoff,
            ),
        ).fetchone()[0]


def clearBoardCache():
    """
    Clear all board refresh timestamps and failure counters.

    The next scraper run will therefore refresh every configured board.
    """

    with getDatabaseConnection() as myConnection:

        myConnection.execute(
            "DELETE FROM board_cache"
        )


# --------------------------------------------------------------------------- #
# Query building
# --------------------------------------------------------------------------- #

def asList(theValue):
    """
    Accept None, a string, or an iterable of strings and return a list.

    Args:
        theValue: Value to convert.

    Returns:
        List of non-empty strings.
    """

    if theValue is None:
        return []

    if isinstance(theValue, str):

        myValue = theValue.strip()

        return (
            [myValue]
            if myValue
            else []
        )

    return [
        str(myItem).strip()
        for myItem in theValue
        if str(myItem).strip()
    ]


def addLikeClause(
        theQuery,
        theParameters,
        theColumn,
        theValues,
):
    """
    Append an AND clause containing OR'd LIKE comparisons.

    Args:
        theQuery: Existing SQL query.
        theParameters: Existing SQL parameters.
        theColumn: Database column to search.
        theValues: Values to search for.

    Returns:
        Updated SQL query.
    """

    myValues = asList(
        theValues
    )

    if not myValues:
        return theQuery

    myConditions = " OR ".join(
        [f"{theColumn} LIKE ?"] * len(myValues)
    )

    theParameters.extend(
        f"%{myValue}%"
        for myValue in myValues
    )

    return (
        f"{theQuery} "
        f"AND ({myConditions})"
    )


def addSearchClause(
        theQuery,
        theParameters,
        theSearchText,
):
    """
    Append free-text search across title, company, and location.

    Args:
        theQuery: Existing SQL query.
        theParameters: Existing SQL parameters.
        theSearchText: Text to search for.

    Returns:
        Updated SQL query.
    """

    if not theSearchText:
        return theQuery

    mySearch = f"%{str(theSearchText).strip()}%"

    theParameters.extend(
        [
            mySearch,
            mySearch,
            mySearch,
        ]
    )

    return (
        f"{theQuery} "
        "AND (title LIKE ? OR company LIKE ? OR location LIKE ?)"
    )


def buildJobQuery(
        theColumns="*",
        theKeywords=None,
        theLocations=None,
        theCompanies=None,
        thePlatforms=None,
        theCityKey=None,
        theCompanyExact=None,
        theMinScore=None,
        theIncludeSeen=True,
        theSearchText=None,
):
    """
    Build the common jobs WHERE clause and parameters.

    Args:
        theColumns: Columns to select.
        theKeywords: Job title filters.
        theLocations: Location filters.
        theCompanies: Company filters.
        thePlatforms: Platform filters.
        theCityKey: Exact city key match.
        theCompanyExact: Exact, case-insensitive company match.
        theMinScore: Minimum job score.
        theIncludeSeen: Whether seen jobs should be included.
        theSearchText: Free-text search.

    Returns:
        Tuple containing SQL query and parameters.
    """

    myQuery = (
        f"SELECT {theColumns} FROM jobs "
        "WHERE 1 = 1"
    )

    myParameters = []

    myQuery = addSearchClause(
        myQuery,
        myParameters,
        theSearchText,
    )

    myQuery = addLikeClause(
        myQuery,
        myParameters,
        "title",
        theKeywords,
    )

    myQuery = addLikeClause(
        myQuery,
        myParameters,
        "location",
        theLocations,
    )

    myQuery = addLikeClause(
        myQuery,
        myParameters,
        "company",
        theCompanies,
    )

    myQuery = addLikeClause(
        myQuery,
        myParameters,
        "platform",
        thePlatforms,
    )

    if theCityKey:

        myQuery += " AND cityKey = ?"

        myParameters.append(
            cityKey(theCityKey)
        )

    if theCompanyExact:

        myQuery += " AND LOWER(company) = ?"

        myParameters.append(
            str(theCompanyExact).strip().lower()
        )

    if theMinScore is not None:

        myQuery += " AND score >= ?"

        myParameters.append(
            float(theMinScore)
        )

    if not theIncludeSeen:

        myQuery += " AND seen = 0"

    return (
        myQuery,
        myParameters,
    )


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #

def saveJob(theJob):
    """
    Insert or refresh a single job posting.

    Args:
        theJob: JobData instance or job dictionary.

    Returns:
        Tuple containing rows written and rows that were new.
    """

    return saveJobs(
        [theJob]
    )


def saveJobs(theJobs):
    """
    Batch insert or refresh job postings.

    Args:
        theJobs: Iterable of JobData objects or dictionaries.

    Returns:
        Tuple containing the number of rows written and how many of those
        postings had never been seen before.
    """

    myParameters = []

    for myJob in theJobs:

        if isinstance(myJob, JobData):

            myParameters.append(
                myJob.toParameters()
            )

        elif isinstance(myJob, dict):

            # Already-normalised parameter dictionaries pass straight
            # through; anything else is treated as JobData keyword arguments.
            if "id" in myJob and "title" in myJob:

                myParameters.append(
                    JobData.fromRow(myJob).toParameters()
                )

            else:

                myParameters.append(
                    JobData(**myJob).toParameters()
                )

        else:

            continue

    if not myParameters:
        return 0, 0

    myIdentifiers = [
        myParameter["id"]
        for myParameter in myParameters
    ]

    with getDatabaseConnection() as myConnection:

        myPlaceholders = ",".join(
            ["?"] * len(myIdentifiers)
        )

        myExisting = {
            myRow[0]
            for myRow in myConnection.execute(
                f"SELECT id FROM jobs WHERE id IN ({myPlaceholders})",
                myIdentifiers,
            )
        }

        myConnection.executemany(
            UPSERT_JOB,
            myParameters,
        )

    myNew = len(myIdentifiers) - len(myExisting)

    return len(myParameters), myNew


def queryJobs(
        theKeywords=None,
        theLocations=None,
        theCompanies=None,
        thePlatforms=None,
        theCityKey=None,
        theCompanyExact=None,
        theMinScore=None,
        theIncludeSeen=True,
        theLimit=None,
        theOffset=0,
        theSearchText=None,
        theColumns="*",
):
    """
    Return jobs matching the supplied filters.

    Filtering and pagination are performed by SQLite so the UI does not need
    to load the complete job database into memory.

    Args:
        theKeywords: Job title filters.
        theLocations: Location filters.
        theCompanies: Company filters.
        thePlatforms: Platform filters.
        theCityKey: Exact city key match.
        theCompanyExact: Exact company match.
        theMinScore: Minimum score.
        theIncludeSeen: Whether seen jobs are included.
        theLimit: Maximum number of returned jobs.
        theOffset: Number of jobs to skip.
        theSearchText: Free-text search.
        theColumns: Columns to select.

    Returns:
        SQLite rows containing matching jobs.
    """

    (
        myQuery,
        myParameters,
    ) = buildJobQuery(
        theColumns=theColumns,
        theKeywords=theKeywords,
        theLocations=theLocations,
        theCompanies=theCompanies,
        thePlatforms=thePlatforms,
        theCityKey=theCityKey,
        theCompanyExact=theCompanyExact,
        theMinScore=theMinScore,
        theIncludeSeen=theIncludeSeen,
        theSearchText=theSearchText,
    )

    myQuery += """
        ORDER BY
            score DESC,
            "rank" DESC,
            company ASC,
            title ASC
    """

    if theLimit is not None:

        myQuery += " LIMIT ? OFFSET ?"

        myParameters.extend(
            [
                max(0, int(theLimit)),
                max(0, int(theOffset)),
            ]
        )

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            myQuery,
            myParameters,
        ).fetchall()


def queryJobsForList(**theFilters):
    """
    Return jobs as lightweight dictionaries for the list views.

    Only the columns the table renders are selected, so a page of results no
    longer drags stored HTML descriptions into the UI thread.

    Args:
        theFilters: Any filter accepted by queryJobs().

    Returns:
        List of job dictionaries.
    """

    theFilters.setdefault(
        "theColumns",
        ", ".join(JOB_LIST_COLUMNS),
    )

    return [
        dict(myRow)
        for myRow in queryJobs(**theFilters)
    ]


def countJobs(
        theKeywords=None,
        theLocations=None,
        theCompanies=None,
        thePlatforms=None,
        theCityKey=None,
        theCompanyExact=None,
        theMinScore=None,
        theIncludeSeen=True,
        theSearchText=None,
):
    """
    Return the number of jobs matching the supplied filters.

    Returns:
        Number of matching jobs.
    """

    (
        myQuery,
        myParameters,
    ) = buildJobQuery(
        theColumns="COUNT(*)",
        theKeywords=theKeywords,
        theLocations=theLocations,
        theCompanies=theCompanies,
        thePlatforms=thePlatforms,
        theCityKey=theCityKey,
        theCompanyExact=theCompanyExact,
        theMinScore=theMinScore,
        theIncludeSeen=theIncludeSeen,
        theSearchText=theSearchText,
    )

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            myQuery,
            myParameters,
        ).fetchone()[0]


def getJob(theJobID):
    """
    Return a single complete job by ID.

    Args:
        theJobID: Job identifier.

    Returns:
        Matching SQLite row or None.
    """

    if not theJobID:
        return None

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            "SELECT * FROM jobs WHERE id = ?",
            (
                str(theJobID),
            ),
        ).fetchone()


def getCompanies():
    """
    Return distinct companies that currently have postings.

    Returns:
        List of (company, count) tuples.
    """

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            """
            SELECT company, COUNT(*) AS total
            FROM jobs
            GROUP BY company
            ORDER BY company ASC
            """
        ).fetchall()

    return [
        (
            myRow["company"],
            myRow["total"],
        )
        for myRow in myRows
    ]


def getTotalJobCount():
    """
    Return the total number of stored jobs.

    Returns:
        Total job count.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            "SELECT COUNT(*) FROM jobs"
        ).fetchone()[0]


def setJobScore(
        theJobID,
        theScore,
        theRank=None,
):
    """
    Set a job's score and optionally its rank.

    Args:
        theJobID: Job identifier.
        theScore: New job score.
        theRank: Optional new job rank.
    """

    with getDatabaseConnection() as myConnection:

        if theRank is None:

            myConnection.execute(
                "UPDATE jobs SET score = ? WHERE id = ?",
                (
                    float(theScore),
                    str(theJobID),
                ),
            )

        else:

            myConnection.execute(
                'UPDATE jobs SET score = ?, "rank" = ? WHERE id = ?',
                (
                    float(theScore),
                    int(theRank),
                    str(theJobID),
                ),
            )


def markSeen(
        theJobID,
        theSeen=True,
):
    """
    Mark a job as seen or unseen.

    Args:
        theJobID: Job identifier.
        theSeen: Whether the job should be marked seen.
    """

    if not theJobID:
        return

    with getDatabaseConnection() as myConnection:

        myConnection.execute(
            "UPDATE jobs SET seen = ? WHERE id = ?",
            (
                1 if theSeen else 0,
                str(theJobID),
            ),
        )


def deleteAllJobs():
    """
    Delete all stored jobs.
    """

    with getDatabaseConnection() as myConnection:

        myConnection.execute(
            "DELETE FROM jobs"
        )


def compactDatabase():
    """
    Reclaim space after large deletions.
    """

    myConnection = getThreadConnection()

    myConnection.commit()
    myConnection.execute("VACUUM")


# --------------------------------------------------------------------------- #
# Locations
# --------------------------------------------------------------------------- #

def locationKey(theLocation):
    """
    Return the normalised full location.

    Retained for code that needs a whole-location key. Geocoded storage uses
    cityKey() instead.

    Args:
        theLocation: Raw job location.

    Returns:
        Lowercase, whitespace-normalised location.
    """

    return " ".join(
        str(theLocation or "").strip().lower().split()
    )


def validateLocation(theLocation):
    """
    Return whether a city's coordinates have already been processed.

    Args:
        theLocation: Raw job location.

    Returns:
        True when the city exists in the location cache.
    """

    myCityKey = cityKey(
        theLocation
    )

    if not myCityKey:
        return False

    with getDatabaseConnection() as myConnection:

        myRow = myConnection.execute(
            "SELECT 1 FROM locations WHERE cityKey = ?",
            (
                myCityKey,
            ),
        ).fetchone()

    return myRow is not None


def getCachedLocationKeys(theIncludeFailures=True):
    """
    Return city keys already stored in the location cache.

    Args:
        theIncludeFailures: When False, cached failures older than
            GEOCODER_FAILURE_MAX_AGE are excluded so they can be retried.

    Returns:
        Set containing cached city keys.
    """

    myQuery = "SELECT cityKey, latitude, lastChecked FROM locations"

    myCutoff = (
            time.time()
            - GEOCODER_FAILURE_MAX_AGE
    )

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            myQuery
        ).fetchall()

    myKeys = set()

    for myRow in myRows:

        myIsStaleFailure = (
                myRow["latitude"] is None
                and myRow["lastChecked"] < myCutoff
        )

        if (
                not theIncludeFailures
                and myIsStaleFailure
        ):
            continue

        myKeys.add(
            myRow["cityKey"]
        )

    return myKeys


def getUniqueJobLocations():
    """
    Return distinct job locations ordered by frequency.

    Returns:
        List of (location, count) tuples.
    """

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            """
            SELECT location, COUNT(*) AS total
            FROM jobs
            WHERE TRIM(location) <> ''
            GROUP BY location
            ORDER BY total DESC
            """
        ).fetchall()

    return [
        (
            myRow["location"],
            myRow["total"],
        )
        for myRow in myRows
    ]


def getUniqueCityCount():
    """
    Return the number of distinct cities that have postings.

    Returns:
        Number of distinct city keys.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            """
            SELECT COUNT(DISTINCT cityKey)
            FROM jobs
            WHERE TRIM(cityKey) <> ''
            """
        ).fetchone()[0]


def getGeocoderLocations():
    """
    Return unique city keys and a representative job location for each.

    Jobs sharing a city are reduced to one entry. The busiest cities come
    first so the most useful pins appear on the map soonest.

    Returns:
        List of (cityKey, location) tuples.
    """

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            """
            SELECT cityKey, location, COUNT(*) AS total
            FROM jobs
            WHERE TRIM(cityKey) <> ''
            GROUP BY cityKey
            ORDER BY total DESC
            """
        ).fetchall()

    return [
        (
            myRow["cityKey"],
            myRow["location"],
        )
        for myRow in myRows
    ]


def cacheLocation(
        theCityKey,
        theLatitude,
        theLongitude,
        theLocation="",
):
    """
    Store geocoded coordinates using a city key.

    Args:
        theCityKey: City key identifying the location.
        theLatitude: Latitude, or None when the lookup failed.
        theLongitude: Longitude, or None when the lookup failed.
        theLocation: Representative display location.
    """

    cacheLocations(
        [
            (
                theCityKey,
                theLatitude,
                theLongitude,
                theLocation,
            )
        ]
    )


def cacheLocations(theLocations):
    """
    Store multiple geocoded locations in one database transaction.

    Args:
        theLocations: Iterable of (cityKey, latitude, longitude) or
            (cityKey, latitude, longitude, location) tuples.
    """

    myTimestamp = time.time()

    myParameters = []

    for myEntry in theLocations:

        myCityKey = cityKey(
            myEntry[0]
        )

        if not myCityKey:
            continue

        myLocation = (
            myEntry[3]
            if len(myEntry) > 3
            else ""
        )

        myParameters.append(
            (
                myCityKey,
                str(myLocation or ""),
                myEntry[1],
                myEntry[2],
                myTimestamp,
            )
        )

    if not myParameters:
        return

    with getDatabaseConnection() as myConnection:

        myConnection.executemany(
            UPSERT_LOCATION,
            myParameters,
        )


def queryLocations(theLocation=None):
    """
    Return cached locations.

    Args:
        theLocation: Optional city filter.

    Returns:
        Matching location rows.
    """

    myQuery = "SELECT * FROM locations WHERE 1 = 1"

    myParameters = []

    if theLocation:

        myQuery += " AND cityKey LIKE ?"

        myParameters.append(
            f"%{cityKey(theLocation)}%"
        )

    myQuery += " ORDER BY cityKey ASC"

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            myQuery,
            myParameters,
        ).fetchall()


def getMapMarkers():
    """
    Return one map marker per geocoded city, with its posting count.

    The count is aggregated by SQLite rather than by loading every job row.

    Returns:
        List of marker dictionaries.
    """

    with getDatabaseConnection() as myConnection:

        myRows = myConnection.execute(
            SELECT_MAP_MARKERS
        ).fetchall()

    return [
        {
            "cityKey": myRow["cityKey"],
            "location": (
                    myRow["location"]
                    or myRow["cityKey"].title()
            ),
            "latitude": myRow["latitude"],
            "longitude": myRow["longitude"],
            "count": myRow["total"],
        }
        for myRow in myRows
    ]