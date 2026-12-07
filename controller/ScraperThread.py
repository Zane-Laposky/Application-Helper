"""
Runs the job board scraper on a worker thread.

The scraper performs network and database work outside the Qt UI thread.
Progress, status messages and newly discovered jobs are sent to the UI as the
refresh progresses so large refreshes do not make the application
unresponsive.

The thread cooperates with QThread.requestInterruption(), so closing the
window while a refresh is running shuts down cleanly instead of destroying a
running thread.
"""

import asyncio
import time

from PySide6 import QtCore

import controller.Database.Database as myDatabase

from model.JobSources import createSession, refreshJobs

# Progress is emitted at most this often; emitting per board floods the event
# loop with thousands of queued signals.
PROGRESS_INTERVAL_SECONDS = 0.25


class ScraperThread(QtCore.QThread):
    """
    Worker thread responsible for refreshing job listings.

    The worker owns the asynchronous scraper execution and communicates with
    the UI exclusively through Qt signals.
    """

    jobsBatchReady = QtCore.Signal(list)
    progressChanged = QtCore.Signal(int, int)
    statusChanged = QtCore.Signal(str)
    scrapeFinished = QtCore.Signal(int, int)
    scrapeFailed = QtCore.Signal(str)

    def __init__(self, theParent=None):
        """
        Initialize the scraper thread.

        Args:
            theParent: Optional Qt parent.
        """

        super().__init__(theParent)

        self.myForce = False
        self.myLastProgress = 0.0

    # ------------------------------------------------------------------ #
    # Control
    # ------------------------------------------------------------------ #

    def start(self, theForce=False, *theArguments, **theKeywordArguments):
        """
        Start a refresh.

        Args:
            theForce: Ignore the board cache and refresh everything.
        """

        self.myForce = bool(theForce)
        self.myLastProgress = 0.0

        super().start(*theArguments, **theKeywordArguments)

    def stop(self):
        """
        Ask the scraper to finish early.
        """

        self.requestInterruption()

    def shouldStop(self):
        """
        Return whether cancellation has been requested.

        Returns:
            True when the thread should stop.
        """

        return self.isInterruptionRequested()

    # ------------------------------------------------------------------ #
    # Execution
    # ------------------------------------------------------------------ #

    def run(self):
        """
        Run the asynchronous scraper on the worker thread.
        """

        try:

            asyncio.run(
                self.runScraper()
            )

        except Exception as myError:

            print(f"Scraper failed: {myError}")

            self.scrapeFailed.emit(
                str(myError)
            )

        finally:

            # This thread's SQLite handle is not useful to anyone else.
            myDatabase.closeThreadConnection()

    async def runScraper(self):
        """
        Create the HTTP session and run the job scraper.
        """

        self.statusChanged.emit(
            "Checking job boards..."
        )

        async with createSession() as mySession:

            mySummary = await refreshJobs(
                mySession,
                theProgress=self.handleProgress,
                theOnBatch=self.handleBatch,
                theForce=self.myForce,
                theShouldStop=self.shouldStop,
            )

        if mySummary["total"]:

            self.progressChanged.emit(
                mySummary["checked"],
                mySummary["total"],
            )

        if mySummary["cancelled"]:

            self.statusChanged.emit(
                "Refresh cancelled"
            )

        else:

            self.statusChanged.emit(
                f"Refresh complete: "
                f"{mySummary['new']:,} new, "
                f"{mySummary['found']:,} checked"
            )

        self.scrapeFinished.emit(
            int(mySummary["new"]),
            int(mySummary["found"]),
        )

    # ------------------------------------------------------------------ #
    # Callbacks
    # ------------------------------------------------------------------ #

    def handleProgress(self, theDone, theTotal):
        """
        Report scraper progress at controlled intervals.

        Args:
            theDone: Number of boards processed.
            theTotal: Total number of boards.
        """

        if theTotal <= 0:
            return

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

    def handleStatus(self, theStatus):
        """
        Forward a scraper status message to the UI.

        Args:
            theStatus: Current scraper status.
        """

        self.statusChanged.emit(
            str(theStatus)
        )

    def handleBatch(self, theJobs):
        """
        Send a newly discovered batch of jobs to the UI.

        Args:
            theJobs: Jobs discovered by the scraper.
        """

        if not theJobs:
            return

        self.jobsBatchReady.emit(
            list(theJobs)
        )