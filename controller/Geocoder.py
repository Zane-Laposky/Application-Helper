"""
Free geocoding for job locations using OpenStreetMap's Nominatim service.

Locations are reduced to city keys before being geocoded so that multiple
jobs in the same city require only one request.

Successful and failed lookups are both cached in SQLite. Failures expire
after GEOCODER_FAILURE_MAX_AGE so a temporary outage does not blacklist a
city permanently.

Nominatim's public service is limited to roughly one request per second, so
requests are intentionally performed sequentially. Because that makes a full
run slow, locations that can never resolve to a pin ("Remote", "Multiple
Locations") are filtered out first, and the busiest cities are geocoded
first so the map becomes useful immediately.
"""

import asyncio

import aiohttp

import controller.Database.Database as myDatabase

from model.Constants import (
    GEOCODER_DATABASE_BATCH_SIZE,
    GEOCODER_REQUEST_DELAY,
    GEOCODER_REQUEST_TIMEOUT,
    HTTP_OK,
    NON_GEOCODABLE_LOCATIONS,
)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

GEOCODER_HEADERS = {
    "User-Agent": (
        "ApplicationHelper/1.0 "
        "(personal job search tool)"
    ),
    "Accept": "application/json",
}


def isGeocodable(theCityKey):
    """
    Return whether a city key is worth sending to the geocoder.

    Args:
        theCityKey: Normalised city key.

    Returns:
        True when the key looks like a real place.
    """

    myKey = str(theCityKey or "").strip().lower()

    if not myKey or len(myKey) < 2:
        return False

    if myKey in NON_GEOCODABLE_LOCATIONS:
        return False

    # "Remote - US", "Remote (EMEA)" and similar.
    if myKey.startswith("remote"):
        return False

    return any(
        myCharacter.isalpha()
        for myCharacter in myKey
    )


async def geocodeOne(theSession, theLocation):
    """
    Look up a single location using Nominatim.

    Args:
        theSession: Active aiohttp session.
        theLocation: Location to search.

    Returns:
        Tuple containing latitude and longitude, or None.
    """

    myParameters = {
        "q": theLocation,
        "format": "json",
        "limit": 1,
    }

    try:

        async with theSession.get(
                NOMINATIM_URL,
                params=myParameters,
                timeout=aiohttp.ClientTimeout(
                    total=GEOCODER_REQUEST_TIMEOUT
                ),
        ) as myResponse:

            if myResponse.status != HTTP_OK:
                return None

            myResults = await myResponse.json(
                content_type=None
            )

            if not myResults:
                return None

            return (
                float(myResults[0]["lat"]),
                float(myResults[0]["lon"]),
            )

    except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
    ):

        return None


async def geocodeMissingLocations(
        theProgress=None,
        theShouldStop=None,
):
    """
    Geocode locations that have not previously been processed.

    Args:
        theProgress: Optional callback receiving done and total.
        theShouldStop: Optional callable returning True to abort.

    Returns:
        Number of locations successfully geocoded.
    """

    myLocations = myDatabase.getGeocoderLocations()

    myCachedKeys = myDatabase.getCachedLocationKeys(
        theIncludeFailures=False
    )

    myMissing = [
        (
            myCityKey,
            myLocation,
        )
        for myCityKey, myLocation in myLocations
        if myCityKey not in myCachedKeys
           and isGeocodable(myCityKey)
    ]

    myTotal = len(myMissing)

    if myTotal == 0:

        if theProgress:
            theProgress(0, 0)

        return 0

    myDone = 0
    myFound = 0
    myPending = []

    async with aiohttp.ClientSession(
            headers=GEOCODER_HEADERS
    ) as mySession:

        for myCityKey, myLocation in myMissing:

            if theShouldStop and theShouldStop():
                break

            myCoordinates = await geocodeOne(
                mySession,
                myLocation,
            )

            if myCoordinates:

                myPending.append(
                    (
                        myCityKey,
                        myCoordinates[0],
                        myCoordinates[1],
                        myLocation,
                    )
                )

                myFound += 1

            else:

                # Failures are cached too, so the same dead location is not
                # requested again on every startup.
                myPending.append(
                    (
                        myCityKey,
                        None,
                        None,
                        myLocation,
                    )
                )

            myDone += 1

            if len(myPending) >= GEOCODER_DATABASE_BATCH_SIZE:

                myDatabase.cacheLocations(myPending)

                myPending.clear()

            if theProgress:

                theProgress(myDone, myTotal)

            if theShouldStop and theShouldStop():
                break

            await asyncio.sleep(
                GEOCODER_REQUEST_DELAY
            )

    if myPending:

        myDatabase.cacheLocations(myPending)

    return myFound