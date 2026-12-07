"""
Runs the free Nominatim geocoder on a worker thread, using the same pattern
as controller/ScraperThread.py.

Geocoding is deliberately slow (one request per second), so cancellation
matters here more than anywhere else in the application: without it, closing
the window would block until every remaining city had been looked up.
"""

import asyncio
import time

from PySide6 import QtCore

import controller.Database.Database as myDatabase
import controller.Geocoder as myGeocoder

PROGRESS_INTERVAL_SECONDS = 0.25


class GeocoderThread(QtCore.QThread):
    """
    Worker thread responsible for resolving job locations to coordinates.
    """

    progressChanged = QtCore.Signal(int, int)
    geocodeFinished = QtCore.Signal(int)
    geocodeFailed = QtCore.Signal(str)

    def __init__(self, theParent=None):
        """
        Initialize the geocoder thread.

        Args:
            theParent: Optional Qt parent.
        """

        super().__init__(theParent)

        self.myLastProgress = 0.0

    def stop(self):
        """
        Ask the geocoder to finish early.
        """

        self.requestInterruption()

    def shouldStop(self):
        """
        Return whether cancellation has been requested.

        Returns:
            True when the thread should stop.
        """

        return self.isInterruptionRequested()

    def run(self):
        """
        Run the asynchronous geocoder on the worker thread.
        """

        self.myLastProgress = 0.0

        try:

            myCount = asyncio.run(
                myGeocoder.geocodeMissingLocations(
                    theProgress=self.reportProgress,
                    theShouldStop=self.shouldStop,
                )
            )

            self.geocodeFinished.emit(
                int(myCount)
            )

        except Exception as myError:

            print(f"Geocoding failed: {myError}")

            self.geocodeFailed.emit(
                str(myError)
            )

        finally:

            myDatabase.closeThreadConnection()

    def reportProgress(self, theDone, theTotal):
        """
        Report geocoding progress at controlled intervals.

        Args:
            theDone: Locations processed.
            theTotal: Total locations.
        """

        myNow = time.monotonic()

        if (
                theDone != theTotal
                and myNow - self.myLastProgress < PROGRESS_INTERVAL_SECONDS
        ):
            return

        self.myLastProgress = myNow

        self.progressChanged.emit(
            theDone,
            theTotal,
        )