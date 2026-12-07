"""
One-time Mapbox location bootstrap.

Populates the locations table from the cities already present in the jobs
table. Locations already cached are skipped.

Mapbox is used instead of Nominatim so locations can be geocoded
concurrently during the initial bootstrap, which turns an hour of
one-per-second lookups into a couple of minutes.

The access token is read from the MAPBOX_ACCESS_TOKEN environment variable.
The previous version of this file had a live token committed into the source,
which is worth rotating if that file was ever pushed anywhere.

    export MAPBOX_ACCESS_TOKEN="pk...."
    python -m controller.bootstrap_geocoder
"""

import asyncio
import os
import time

import aiohttp

import controller.Database.Database as myDatabase

from model.JobData import cityKey

MAPBOX_URL = "https://api.mapbox.com/search/geocode/v6/forward"

MAX_CONCURRENT_REQUESTS = 20
REQUEST_TIMEOUT = 10
BATCH_SIZE = 20


async def geocodeLocation(
        theSession,
        theSemaphore,
        theCityKey,
        theLocation,
        theAccessToken,
):
    """
    Geocode one location using Mapbox.

    Args:
        theSession: Active aiohttp session.
        theSemaphore: Semaphore limiting concurrent requests.
        theCityKey: City key being resolved.
        theLocation: Representative location text sent to Mapbox.
        theAccessToken: Mapbox access token.

    Returns:
        Tuple of (cityKey, location, coordinates or None).
    """

    myParameters = {
        "q": theLocation,
        "access_token": theAccessToken,
        "limit": 1,
    }

    async with theSemaphore:

        try:

            async with theSession.get(
                    MAPBOX_URL,
                    params=myParameters,
                    timeout=aiohttp.ClientTimeout(
                        total=REQUEST_TIMEOUT
                    ),
            ) as myResponse:

                if myResponse.status != 200:

                    myText = await myResponse.text()

                    print(
                        f"Mapbox error for '{theLocation}': "
                        f"{myResponse.status} - {myText[:200]}"
                    )

                    return theCityKey, theLocation, None

                myData = await myResponse.json()

                myFeatures = myData.get("features", [])

                if not myFeatures:
                    return theCityKey, theLocation, None

                myCenter = (
                    myFeatures[0]
                    .get("geometry", {})
                    .get("coordinates")
                )

                if not myCenter or len(myCenter) < 2:
                    return theCityKey, theLocation, None

                return (
                    theCityKey,
                    theLocation,
                    (
                        float(myCenter[1]),
                        float(myCenter[0]),
                    ),
                )

        except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                ValueError,
                KeyError,
                TypeError,
        ) as myError:

            print(
                f"Failed to geocode '{theLocation}': {myError}"
            )

            return theCityKey, theLocation, None


async def bootstrap():
    """
    Populate the locations table using Mapbox.
    """

    myAccessToken = os.getenv("MAPBOX_ACCESS_TOKEN")

    if not None:

        raise RuntimeError(
            "MAPBOX_ACCESS_TOKEN environment variable is not set."
        )

    myDatabase.initDatabase()

    myLocations = myDatabase.getGeocoderLocations()

    # Compared against the same cityKey the cache is keyed on. The previous
    # version compared a differently-normalised string, so nothing was ever
    # treated as already cached.
    myCachedKeys = myDatabase.getCachedLocationKeys()

    myMissing = [
        (
            myCityKey,
            myLocation,
        )
        for myCityKey, myLocation in myLocations
        if myCityKey and myCityKey not in myCachedKeys
    ]

    myTotal = len(myMissing)

    print(f"Cities with postings: {len(myLocations)}")
    print(f"Already cached:       {len(myLocations) - myTotal}")
    print(f"Cities to geocode:    {myTotal}")

    if not myMissing:
        print("All locations are already cached.")
        return

    myStartTime = time.time()
    myCompleted = 0
    myFound = 0

    mySemaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async with aiohttp.ClientSession() as mySession:

        for myStart in range(0, myTotal, BATCH_SIZE):

            myBatch = myMissing[myStart:myStart + BATCH_SIZE]

            myResults = await asyncio.gather(
                *[
                    geocodeLocation(
                        mySession,
                        mySemaphore,
                        myCityKey,
                        myLocation,
                        myAccessToken,
                    )
                    for myCityKey, myLocation in myBatch
                ]
            )

            myCacheBatch = []

            for myCityKey, myLocation, myCoordinates in myResults:

                myCompleted += 1

                if myCoordinates:
                    myFound += 1

                # Failures are cached as well so they are not retried.
                myCacheBatch.append(
                    (
                        myCityKey,
                        myCoordinates[0] if myCoordinates else None,
                        myCoordinates[1] if myCoordinates else None,
                        myLocation,
                    )
                )

            if myCacheBatch:

                myDatabase.cacheLocations(myCacheBatch)

            myElapsed = time.time() - myStartTime

            myEta = (
                (myElapsed / myCompleted) * (myTotal - myCompleted)
                if myCompleted
                else 0
            )

            print(
                f"[{myCompleted}/{myTotal}] "
                f"Found: {myFound} | "
                f"ETA: {myEta:.1f}s"
            )

    myElapsed = time.time() - myStartTime

    print()
    print("Mapbox bootstrap complete.")
    print(f"Locations processed: {myCompleted}")
    print(f"Coordinates found:   {myFound}")
    print(f"Coordinates missing: {myCompleted - myFound}")
    print(f"Time elapsed:        {myElapsed:.1f}s")


def normalizeLocation(theLocation):
    """
    Retained for compatibility; delegates to the shared city key helper.

    Args:
        theLocation: Location string.

    Returns:
        Normalised city key.
    """

    return cityKey(theLocation)


if __name__ == "__main__":
    asyncio.run(bootstrap())