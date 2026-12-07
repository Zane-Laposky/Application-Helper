"""
Unified job board scraper.

Every supported board (Greenhouse, Lever, Ashby) is fetched, parsed and
normalised into JobData objects. Nothing in here touches the PySide6 UI; the
batch callback streams new jobs back to the caller as boards complete.

Reliability notes:
  * Requests retry with backoff on rate limiting and transient 5xx errors.
  * A slug that 404s is recorded so it can be parked instead of retried on
    every refresh. Most of the configured slugs no longer exist.
  * Database writes are buffered rather than performed once per board.
  * Every long loop checks a cancellation callback so the application can
    shut down promptly.
"""

import asyncio
import html
import re
import time
from datetime import datetime, timezone

import aiohttp

import controller.Database.Database as myDatabase

from model.Constants import (
    ASHBY_API_BASE,
    BOARDS,
    CONNECT_TIMEOUT,
    DEFAULT_HEADERS,
    GREENHOUSE_API_BASE,
    GREENHOUSE_INCLUDE_CONTENT,
    HTTP_NOT_FOUND,
    HTTP_OK,
    KEYWORDS,
    LEVER_API_BASE,
    MAX_CONNECTIONS,
    MAX_RETRIES,
    PLATFORM_ASHBY,
    PLATFORM_GREENHOUSE,
    PLATFORM_LEVER,
    REQUEST_TIMEOUT,
    RETRY_BACKOFF,
    RETRY_STATUS,
    SCRAPER_DATABASE_BATCH_SIZE,
)
from model.JobData import JobData
from model.Ranker import scoreJobs

# BeautifulSoup produces the tidiest plain text but is far too slow to run
# over tens of thousands of postings, and is an optional dependency here.
try:
    from bs4 import BeautifulSoup

    SOUP_AVAILABLE = True

except ImportError:
    SOUP_AVAILABLE = False


# Precomputed once instead of being rebuilt for every job title.
ACTIVE_KEYWORDS = tuple(
    myKeyword.strip().lower()
    for myKeyword in KEYWORDS
    if myKeyword and myKeyword.strip()
)

TAG_PATTERN = re.compile(r"<[^>]+>")
BLOCK_PATTERN = re.compile(
    r"</?(?:p|div|br|li|h[1-6]|tr)[^>]*>",
    re.IGNORECASE,
)
SPACE_PATTERN = re.compile(r"[ \t]+")
BLANK_LINE_PATTERN = re.compile(r"\n\s*\n+")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def matchesKeywords(theTitle):
    """
    Check whether a job title matches a configured keyword.

    Args:
        theTitle: Job title.

    Returns:
        True when the title matches a keyword, or no keywords are configured.
    """

    if not ACTIVE_KEYWORDS:
        return True

    myTitle = str(theTitle or "").lower()

    return any(
        myKeyword in myTitle
        for myKeyword in ACTIVE_KEYWORDS
    )


def stripMarkup(theHTML):
    """
    Convert HTML into plain text using regular expressions.

    Roughly two orders of magnitude faster than a full HTML parse, which
    matters when a refresh touches tens of thousands of postings.

    Args:
        theHTML: HTML description.

    Returns:
        Cleaned description.
    """

    myText = BLOCK_PATTERN.sub(
        "\n",
        str(theHTML),
    )

    myText = TAG_PATTERN.sub(
        " ",
        myText,
    )

    myText = html.unescape(
        myText
    ).replace("\u00a0", " ")

    myText = SPACE_PATTERN.sub(" ", myText)
    myText = BLANK_LINE_PATTERN.sub("\n\n", myText)

    return myText.strip()


def cleanDescription(
        theHTML,
        theUseParser=False,
):
    """
    Convert HTML into cleaned plain text while preserving paragraph breaks.

    Args:
        theHTML: HTML description.
        theUseParser: Use BeautifulSoup when it is installed. Slower, but
            tidier; used for single postings rather than bulk scraping.

    Returns:
        Cleaned description.
    """

    if not theHTML:
        return ""

    if not (theUseParser and SOUP_AVAILABLE):

        return stripMarkup(
            theHTML
        )

    mySoup = BeautifulSoup(
        html.unescape(str(theHTML)),
        "html.parser",
    )

    for myTag in mySoup.find_all(
            [
                "script",
                "style",
                "noscript",
                "header",
                "footer",
                "nav",
            ]
    ):

        myTag.decompose()

    myText = mySoup.get_text(
        separator="\n",
        strip=True,
    )

    myText = SPACE_PATTERN.sub(" ", myText)
    myText = BLANK_LINE_PATTERN.sub("\n\n", myText)

    return myText.strip()


def prettifyCompany(theSlug):
    """
    Convert a company slug into a display name.

    Args:
        theSlug: Company slug.

    Returns:
        Display company name.
    """

    myName = (
        str(theSlug or "")
        .replace("-", " ")
        .replace("_", " ")
        .strip()
    )

    return (
        myName.title()
        if myName.islower()
        else myName
    )


def makeIdentifier(
        thePlatform,
        theCompany,
        theRawID,
):
    """
    Create a unique job identifier.

    Args:
        thePlatform: Job platform.
        theCompany: Company slug.
        theRawID: Board-provided job identifier.

    Returns:
        Namespaced identifier.
    """

    return (
        f"{thePlatform.lower()}:"
        f"{theCompany}:"
        f"{theRawID}"
    )


def toISO(theValue):
    """
    Convert a board timestamp into ISO format.

    Args:
        theValue: Timestamp or existing date string.

    Returns:
        ISO-formatted date string.
    """

    if theValue in (None, ""):
        return ""

    if isinstance(theValue, (int, float)):

        mySeconds = (
            theValue / 1000.0
            if theValue > 10_000_000_000
            else float(theValue)
        )

        try:

            return datetime.fromtimestamp(
                mySeconds,
                tz=timezone.utc,
            ).isoformat()

        except (OverflowError, OSError, ValueError):

            return ""

    return str(theValue)


def deduplicate(theJobs):
    """
    Remove repeated postings, keeping the first occurrence of each ID.

    Boards occasionally list the same posting more than once, and a company
    can appear under more than one slug.

    Args:
        theJobs: Iterable of JobData objects.

    Returns:
        List of unique JobData objects.
    """

    mySeen = set()
    myUnique = []

    for myJob in theJobs:

        myKey = (
                myJob.myID
                or (
                    myJob.myURL,
                    myJob.myJobTitle,
                )
        )

        if myKey in mySeen:
            continue

        mySeen.add(myKey)

        myUnique.append(myJob)

    return myUnique


async def fetchJSON(
        theSession,
        theURL,
        theSemaphore,
):
    """
    Fetch JSON from a board endpoint, retrying transient failures.

    Args:
        theSession: Active aiohttp session.
        theURL: Request URL.
        theSemaphore: Concurrency semaphore.

    Returns:
        Tuple of (HTTP status, decoded JSON or None). A status of 0 means the
        request never completed.
    """

    myStatus = 0

    for myAttempt in range(MAX_RETRIES):

        myShouldRetry = False

        try:

            # The backoff sleep deliberately happens outside the semaphore so
            # a throttled board does not hold a connection slot hostage.
            async with theSemaphore:

                async with theSession.get(theURL) as myResponse:

                    myStatus = myResponse.status

                    if myStatus == HTTP_OK:

                        return myStatus, await myResponse.json(
                            content_type=None
                        )

                    if myStatus in RETRY_STATUS:
                        myShouldRetry = True

                    else:
                        return myStatus, None

        except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
        ):

            myShouldRetry = True

        except ValueError:

            # Valid response, unusable body.
            return myStatus, None

        if not myShouldRetry:
            break

        if myAttempt < MAX_RETRIES - 1:

            await asyncio.sleep(
                RETRY_BACKOFF * (2 ** myAttempt)
            )

    return myStatus, None


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #

def greenhouseURL(theCompany):
    """
    Build a Greenhouse API URL.

    Args:
        theCompany: Greenhouse company slug.

    Returns:
        Greenhouse API URL.
    """

    myQuery = (
        "?content=true"
        if GREENHOUSE_INCLUDE_CONTENT
        else ""
    )

    return (
        f"{GREENHOUSE_API_BASE}/"
        f"{theCompany}/jobs{myQuery}"
    )


def greenhousePay(theEntry):
    """
    Extract Greenhouse salary metadata.

    Args:
        theEntry: Greenhouse job dictionary.

    Returns:
        Salary text.
    """

    for myItem in (theEntry.get("metadata") or []):

        if not isinstance(myItem, dict):
            continue

        myName = str(
            myItem.get("name", "")
        ).lower()

        if (
                "salary" not in myName
                and "pay" not in myName
                and "compensation" not in myName
        ):
            continue

        myValue = myItem.get("value")

        if isinstance(myValue, list):

            myValue = " - ".join(
                str(myValueItem)
                for myValueItem in myValue
                if myValueItem
            )

        if myValue:
            return str(myValue)

    return ""


def parseGreenhouse(
        theCompany,
        thePayload,
):
    """
    Convert Greenhouse jobs into JobData objects.

    Args:
        theCompany: Company slug.
        thePayload: API response.

    Returns:
        List of JobData objects.
    """

    myJobs = []

    for myEntry in (thePayload or {}).get("jobs", []) or []:

        if not isinstance(myEntry, dict):
            continue

        myTitle = (myEntry.get("title") or "").strip()

        if not matchesKeywords(myTitle):
            continue

        myLocation = myEntry.get("location")

        if isinstance(myLocation, dict):

            myLocation = myLocation.get("name", "")

        # Greenhouse returns the description HTML-escaped inside "content".
        myRaw = html.unescape(
            myEntry.get("content") or ""
        )

        myJobs.append(
            JobData(
                myID=makeIdentifier(
                    PLATFORM_GREENHOUSE,
                    theCompany,
                    myEntry.get("id", ""),
                ),
                myJobTitle=myTitle,
                myCompany=(
                        myEntry.get("company_name")
                        or prettifyCompany(theCompany)
                ),
                myLocation=str(myLocation or ""),
                myURL=(myEntry.get("absolute_url") or ""),
                myPlatform=PLATFORM_GREENHOUSE,
                myFirstPublished=toISO(
                    myEntry.get("first_published")
                ),
                myLastUpdated=toISO(
                    myEntry.get("updated_at")
                ),
                myPay=greenhousePay(myEntry),
                myRawDescription=myRaw,
            )
        )

    return myJobs


# --------------------------------------------------------------------------- #
# Lever
# --------------------------------------------------------------------------- #

def leverURL(theCompany):
    """
    Build a Lever API URL.

    Args:
        theCompany: Lever company slug.

    Returns:
        Lever API URL.
    """

    return (
        f"{LEVER_API_BASE}/"
        f"{theCompany}"
        f"?mode=json"
    )


def leverPay(theEntry):
    """
    Extract Lever salary information.

    Args:
        theEntry: Lever job dictionary.

    Returns:
        Salary information.
    """

    myRange = theEntry.get("salaryRange") or {}

    myMinimum = myRange.get("min")
    myMaximum = myRange.get("max")
    myCurrency = myRange.get("currency", "")

    try:

        if myMinimum and myMaximum:

            return (
                f"{myCurrency} "
                f"{myMinimum:,} - {myMaximum:,}"
            ).strip()

        if myMinimum:

            return (
                f"{myCurrency} {myMinimum:,}"
            ).strip()

    except (TypeError, ValueError):

        return ""

    return ""


def parseLever(
        theCompany,
        thePayload,
):
    """
    Convert Lever jobs into JobData objects.

    Args:
        theCompany: Company slug.
        thePayload: API response.

    Returns:
        List of JobData objects.
    """

    myJobs = []

    for myEntry in (thePayload or []):

        if not isinstance(myEntry, dict):
            continue

        myTitle = (myEntry.get("text") or "").strip()

        if not matchesKeywords(myTitle):
            continue

        myCategories = myEntry.get("categories") or {}

        myParts = [
            myEntry.get("description") or ""
        ]

        for myBlock in (myEntry.get("lists") or []):

            myParts.append(
                f"<h3>{myBlock.get('text', '')}</h3>"
                f"{myBlock.get('content', '')}"
            )

        myParts.append(
            myEntry.get("additional") or ""
        )

        myRaw = "".join(myParts)

        if not myRaw.strip():

            myRaw = myEntry.get("descriptionPlain") or ""

        myJobs.append(
            JobData(
                myID=makeIdentifier(
                    PLATFORM_LEVER,
                    theCompany,
                    myEntry.get("id", ""),
                ),
                myJobTitle=myTitle,
                myCompany=prettifyCompany(theCompany),
                myLocation=str(
                    myCategories.get("location") or ""
                ),
                myURL=(
                        myEntry.get("hostedUrl")
                        or myEntry.get("applyUrl")
                        or ""
                ),
                myPlatform=PLATFORM_LEVER,
                myFirstPublished=toISO(
                    myEntry.get("createdAt")
                ),
                myLastUpdated=toISO(
                    myEntry.get("updatedAt")
                ),
                myPay=leverPay(myEntry),
                myRawDescription=myRaw,
            )
        )

    return myJobs


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #

def ashbyURL(theCompany):
    """
    Build an Ashby API URL.

    Args:
        theCompany: Ashby company slug.

    Returns:
        Ashby API URL.
    """

    return (
        f"{ASHBY_API_BASE}/"
        f"{theCompany}"
        f"?includeCompensation=true"
    )


def ashbyPay(theEntry):
    """
    Extract Ashby compensation information.

    Args:
        theEntry: Ashby job dictionary.

    Returns:
        Compensation information.
    """

    myCompensation = theEntry.get("compensation") or {}

    mySummary = myCompensation.get("compensationTierSummary")

    if mySummary:
        return str(mySummary)

    for myTier in (myCompensation.get("compensationTiers") or []):

        if myTier.get("tierSummary"):

            return str(myTier["tierSummary"])

    return ""


def parseAshby(
        theCompany,
        thePayload,
):
    """
    Convert Ashby jobs into JobData objects.

    Args:
        theCompany: Company slug.
        thePayload: API response.

    Returns:
        List of JobData objects.
    """

    myJobs = []

    myBoardName = (thePayload or {}).get("name")

    for myEntry in (thePayload or {}).get("jobs", []) or []:

        if not isinstance(myEntry, dict):
            continue

        myTitle = (myEntry.get("title") or "").strip()

        if not matchesKeywords(myTitle):
            continue

        myRaw = (
                myEntry.get("descriptionHtml")
                or myEntry.get("descriptionPlain")
                or ""
        )

        myJobs.append(
            JobData(
                myID=makeIdentifier(
                    PLATFORM_ASHBY,
                    theCompany,
                    myEntry.get("id", ""),
                ),
                myJobTitle=myTitle,
                myCompany=(
                        myBoardName
                        or prettifyCompany(theCompany)
                ),
                myLocation=str(
                    myEntry.get("location") or ""
                ),
                myURL=(
                        myEntry.get("jobUrl")
                        or myEntry.get("applyUrl")
                        or ""
                ),
                myPlatform=PLATFORM_ASHBY,
                myFirstPublished=toISO(
                    myEntry.get("publishedAt")
                ),
                myLastUpdated=toISO(
                    myEntry.get("updatedAt")
                ),
                myPay=ashbyPay(myEntry),
                myRawDescription=myRaw,
            )
        )

    return myJobs


# --------------------------------------------------------------------------- #
# Handlers
# --------------------------------------------------------------------------- #

HANDLERS = {
    PLATFORM_GREENHOUSE: (greenhouseURL, parseGreenhouse),
    PLATFORM_LEVER: (leverURL, parseLever),
    PLATFORM_ASHBY: (ashbyURL, parseAshby),
}

RESULT_OK = "ok"
RESULT_MISSING = "missing"
RESULT_ERROR = "error"


# --------------------------------------------------------------------------- #
# Board fetching
# --------------------------------------------------------------------------- #

async def fetchBoard(
        theSession,
        thePlatform,
        theCompany,
        theSemaphore,
):
    """
    Fetch and parse one company board.

    Args:
        theSession: Active aiohttp session.
        thePlatform: Board platform.
        theCompany: Company slug.
        theSemaphore: HTTP concurrency limiter.

    Returns:
        Tuple containing platform, company, jobs and a result state.
    """

    myHandler = HANDLERS.get(thePlatform)

    if myHandler is None:

        return thePlatform, theCompany, [], RESULT_ERROR

    myBuildURL, myParse = myHandler

    myStatus, myPayload = await fetchJSON(
        theSession,
        myBuildURL(theCompany),
        theSemaphore,
    )

    if myPayload is None:

        # A 404 means the slug is gone; anything else may be temporary.
        myResult = (
            RESULT_MISSING
            if myStatus == HTTP_NOT_FOUND
            else RESULT_ERROR
        )

        return thePlatform, theCompany, [], myResult

    try:

        myJobs = [
            myJob
            for myJob in myParse(theCompany, myPayload)
            if myJob.isValid()
        ]

        return thePlatform, theCompany, myJobs, RESULT_OK

    except Exception as myError:

        print(
            f"Failed to parse {thePlatform}/{theCompany}: {myError}"
        )

        return thePlatform, theCompany, [], RESULT_ERROR


def createSession():
    """
    Create an aiohttp session configured for board scraping.

    Returns:
        Configured aiohttp.ClientSession.
    """

    myConnector = aiohttp.TCPConnector(
        limit=MAX_CONNECTIONS,
        limit_per_host=max(8, MAX_CONNECTIONS // 3),
        ttl_dns_cache=600,
        enable_cleanup_closed=True,
    )

    myTimeout = aiohttp.ClientTimeout(
        total=REQUEST_TIMEOUT,
        connect=CONNECT_TIMEOUT,
    )

    return aiohttp.ClientSession(
        connector=myConnector,
        headers=DEFAULT_HEADERS,
        timeout=myTimeout,
    )


# --------------------------------------------------------------------------- #
# Refresh
# --------------------------------------------------------------------------- #

async def runBoards(
        theSession,
        theBoards,
        theProgress=None,
        theOnBatch=None,
        theShouldStop=None,
):
    """
    Fetch a set of boards, streaming results to the caller.

    Jobs are buffered and written to SQLite in batches so the scraper is not
    opening a transaction for every company.

    Args:
        theSession: Active aiohttp session.
        theBoards: Platform-to-company mapping.
        theProgress: Optional callback receiving done and total.
        theOnBatch: Optional callback receiving newly completed jobs.
        theShouldStop: Optional callable returning True to abort.

    Returns:
        Dictionary summarising the run.
    """

    mySemaphore = asyncio.Semaphore(MAX_CONNECTIONS)

    myTasks = [
        fetchBoard(
            theSession,
            myPlatform,
            myCompany,
            mySemaphore,
        )
        for (
            myPlatform,
            myCompanies,
        ) in theBoards.items()
        for myCompany in myCompanies
    ]

    myTotal = len(myTasks)

    mySummary = {
        "total": myTotal,
        "checked": 0,
        "found": 0,
        "new": 0,
        "missing": 0,
        "errors": 0,
        "cancelled": False,
    }

    if myTotal == 0:

        if theProgress:
            theProgress(0, 0)

        return mySummary

    myPending = []
    myScraped = []
    myFailed = []

    def flush(theForce=False):
        """Write buffered jobs and board states to the database."""

        if (
                not theForce
                and len(myPending) < SCRAPER_DATABASE_BATCH_SIZE
        ):
            return

        if myPending:

            _, myNew = myDatabase.saveJobs(myPending)

            mySummary["new"] += myNew

            myPending.clear()

        if myScraped:

            myDatabase.markBoardsScraped(myScraped)

            myScraped.clear()

        if myFailed:

            myDatabase.markBoardsFailed(myFailed)

            myFailed.clear()

    myDone = 0

    for myTask in asyncio.as_completed(myTasks):

        (
            myPlatform,
            myCompany,
            myJobs,
            myResult,
        ) = await myTask

        myDone += 1

        if myResult == RESULT_OK:

            myScraped.append(
                (
                    myPlatform,
                    myCompany,
                    len(myJobs),
                )
            )

            if myJobs:

                scoreJobs(myJobs)

                myPending.extend(myJobs)

                mySummary["found"] += len(myJobs)

                if theOnBatch:

                    theOnBatch(myJobs)

        elif myResult == RESULT_MISSING:

            mySummary["missing"] += 1

            myFailed.append(
                (
                    myPlatform,
                    myCompany,
                )
            )

        else:

            mySummary["errors"] += 1

        flush()

        if theProgress:

            theProgress(myDone, myTotal)

        if theShouldStop and theShouldStop():

            mySummary["cancelled"] = True

            break

    flush(theForce=True)

    mySummary["checked"] = myDone

    return mySummary


async def refreshJobs(
        theSession,
        theBoards=None,
        theProgress=None,
        theOnBatch=None,
        theForce=False,
        theMaxAge=86400,
        theShouldStop=None,
):
    """
    Refresh stale job boards.

    Existing jobs remain available in the database while only stale boards
    are requested.

    Args:
        theSession: Active aiohttp session.
        theBoards: Optional platform-to-company mapping.
        theProgress: Optional callback receiving done and total.
        theOnBatch: Optional callback receiving newly completed jobs.
        theForce: Refresh every configured board.
        theMaxAge: Maximum board cache age in seconds.
        theShouldStop: Optional callable returning True to abort.

    Returns:
        Dictionary summarising the refresh.
    """

    myBoards = (
        theBoards
        if theBoards is not None
        else BOARDS
    )

    myRefreshBoards = (
        myBoards
        if theForce
        else myDatabase.getStaleBoards(myBoards, theMaxAge)
    )

    return await runBoards(
        theSession,
        myRefreshBoards,
        theProgress=theProgress,
        theOnBatch=theOnBatch,
        theShouldStop=theShouldStop,
    )


async def fetchAllJobs(
        theSession,
        testing=False,
        theBoards=None,
        theProgress=None,
        theOnBatch=None,
        theShouldStop=None,
):
    """
    Fetch every configured board, ignoring the board cache.

    Intended for initial database population or testing. Normal application
    startup uses refreshJobs() instead.

    Args:
        theSession: Active aiohttp session.
        testing: Print test information when True.
        theBoards: Optional board configuration.
        theProgress: Optional progress callback.
        theOnBatch: Optional batch callback.
        theShouldStop: Optional cancellation callback.

    Returns:
        Dictionary summarising the run.
    """

    myBoards = (
        theBoards
        if theBoards is not None
        else BOARDS
    )

    if testing:

        myCount = sum(
            len(myCompanies)
            for myCompanies in myBoards.values()
        )

        print(f"Testing scraper with {myCount} boards...")

    return await runBoards(
        theSession,
        myBoards,
        theProgress=theProgress,
        theOnBatch=theOnBatch,
        theShouldStop=theShouldStop,
    )


# --------------------------------------------------------------------------- #
# Description backfill
# --------------------------------------------------------------------------- #

async def fetchDescription(
        theSession,
        theJob,
        theSemaphore,
):
    """
    Fetch a job page when the API did not provide a description.

    Args:
        theSession: Active aiohttp session.
        theJob: JobData object.
        theSemaphore: HTTP concurrency semaphore.

    Returns:
        Updated JobData object.
    """

    if not str(theJob.myURL or "").startswith("http"):

        return theJob

    try:

        async with theSemaphore:

            async with theSession.get(theJob.myURL) as myResponse:

                if myResponse.status != HTTP_OK:
                    return theJob

                myMarkup = await myResponse.text()

        theJob.myRawDescription = myMarkup

    except (aiohttp.ClientError, asyncio.TimeoutError, UnicodeDecodeError):
        pass

    return theJob


async def hydrateDescriptions(
        theSession,
        theJobs,
        theLimit=250,
):
    """
    Fetch descriptions for jobs that do not currently have one.

    Args:
        theSession: Active aiohttp session.
        theJobs: Jobs to hydrate.
        theLimit: Maximum number of description requests.

    Returns:
        Updated jobs.
    """

    myMissing = [
        myJob
        for myJob in theJobs
        if not myJob.myRawDescription
    ][:theLimit]

    if not myMissing:
        return theJobs

    mySemaphore = asyncio.Semaphore(
        min(MAX_CONNECTIONS, 25)
    )

    await asyncio.gather(
        *[
            fetchDescription(
                theSession,
                myJob,
                mySemaphore,
            )
            for myJob in myMissing
        ]
    )

    return theJobs


# --------------------------------------------------------------------------- #
# Test
# --------------------------------------------------------------------------- #

async def testScraper():
    """
    Run the full board scraper and report what it found.
    """

    myStartTime = time.time()
    myLastUpdate = myStartTime

    def updateProgress(theDone, theTotal):

        nonlocal myLastUpdate

        myNow = time.time()

        if (
                myNow - myLastUpdate < 1
                and theDone != theTotal
        ):
            return

        myLastUpdate = myNow

        myPercent = (
            (theDone / theTotal) * 100
            if theTotal
            else 100
        )

        print(
            f"[PROGRESS] {theDone}/{theTotal} boards "
            f"({myPercent:.1f}%) | "
            f"Elapsed: {myNow - myStartTime:.1f}s"
        )

    myDatabase.initDatabase()

    async with createSession() as mySession:

        print("=" * 80)
        print("STARTING JOB SCRAPER")
        print("=" * 80)

        mySummary = await fetchAllJobs(
            mySession,
            testing=True,
            theProgress=updateProgress,
        )

    myElapsed = time.time() - myStartTime

    print()
    print("=" * 80)
    print("SCRAPER COMPLETE")
    print("=" * 80)
    print(f"Boards checked:  {mySummary['checked']:,}")
    print(f"Boards missing:  {mySummary['missing']:,}")
    print(f"Boards failed:   {mySummary['errors']:,}")
    print(f"Jobs found:      {mySummary['found']:,}")
    print(f"Jobs new:        {mySummary['new']:,}")
    print(f"Time elapsed:    {myElapsed:.2f} seconds")

    if myElapsed > 0:

        print(
            f"Jobs per second: "
            f"{mySummary['found'] / myElapsed:.2f}"
        )

    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(testScraper())