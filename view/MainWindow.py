"""
Main application window.

The window remains responsive while background scraping and geocoding are
performed on worker threads. Jobs remain visible during scraper refreshes,
allowing newly discovered listings to appear without blocking the UI.

Navigation keeps a history stack so every "back" button returns to wherever
the person actually came from, and closing the window stops the workers
instead of letting Qt destroy a running thread.
"""

from PySide6 import QtCore, QtGui, QtWidgets

from model.Constants import APPLICATION_NAME

from view.HomeWidget import HomeWidget
from view.Resume.ResumeWidget import ResumeWidget
from view.jobs.JobSearchWidget import JobSearchWidget
from view.jobs.JobsWidget import JobsWidget
from view.jobs.MapWidget import MapWidget
from view.jobs.SingleCompanyWidget import SingleCompanyWidget
from view.jobs.SingleJobWidget import SingleJobWidget
from view.jobs.SingleLocationWidget import SingleLocationWidget

THREAD_SHUTDOWN_MS = 5000


class MainWindow(QtWidgets.QMainWindow):
    """
    Main application window.

    Provides navigation between the application's pages and coordinates
    background scraper and geocoder threads with the user interface.

    The Jobs page remains accessible while scraping is running. This prevents
    large refreshes from making the application appear frozen and allows jobs
    to be displayed as they are discovered.
    """

    def __init__(self):
        """
        Initialize the main application window.
        """

        super().__init__()

        self.setWindowTitle(APPLICATION_NAME)
        self.resize(1000, 700)

        self.myScraperThread = None
        self.myGeocoderThread = None
        self.myHistory = []
        self.myClosing = False

        self.myPages = QtWidgets.QStackedWidget()

        self.setCentralWidget(self.myPages)

        self.myHome = HomeWidget()
        self.myJobs = JobsWidget()
        self.myResume = ResumeWidget()
        self.myJobSearch = JobSearchWidget(theShowBackButton=True)
        self.mySingleJobWidget = SingleJobWidget()
        self.mySingleCompanyWidget = SingleCompanyWidget()
        self.myMap = MapWidget()
        self.mySingleLocationWidget = SingleLocationWidget()

        for myPage in (
                self.myHome,
                self.myJobs,
                self.myResume,
                self.myJobSearch,
                self.mySingleJobWidget,
                self.mySingleCompanyWidget,
                self.myMap,
                self.mySingleLocationWidget,
        ):
            self.myPages.addWidget(myPage)

        self.myStatusBar = self.statusBar()

        self.connectEvents()

        self.showHome()

    # ------------------------------------------------------------------ #
    # Wiring
    # ------------------------------------------------------------------ #

    def connectEvents(self):
        """
        Connect signals from application widgets to their handlers.
        """

        self.myHome.resumeRequested.connect(self.showResume)
        self.myHome.searchRequested.connect(self.showJobSearch)
        self.myHome.jobsRequested.connect(self.showJobs)

        self.myJobs.jobSelected.connect(self.showJob)
        self.myJobs.companySelected.connect(self.showCompany)
        self.myJobs.backRequested.connect(self.navigateBack)
        self.myJobs.reloadRequested.connect(self.startScraper)
        self.myJobs.mapRequested.connect(self.showMap)

        self.mySingleJobWidget.backRequested.connect(self.navigateBack)
        self.mySingleJobWidget.mapRequested.connect(self.showMapAt)

        self.mySingleCompanyWidget.backRequested.connect(self.navigateBack)
        self.mySingleCompanyWidget.jobSelected.connect(self.showJob)

        self.myJobSearch.pushJobSearch.connect(self.handleSearch)
        self.myJobSearch.backRequested.connect(self.navigateBack)

        self.myResume.backRequested.connect(self.navigateBack)

        self.myMap.backRequested.connect(self.navigateBack)
        self.myMap.locationSelected.connect(self.showLocation)
        self.myMap.geocodeRequested.connect(self.startGeocoding)

        self.mySingleLocationWidget.backRequested.connect(self.navigateBack)
        self.mySingleLocationWidget.jobSelected.connect(self.showJob)

        QtGui.QShortcut(
            QtGui.QKeySequence.Back,
            self,
            activated=self.navigateBack,
        )

    def setScraperThread(self, theThread):
        """
        Configure the background scraper thread.

        Args:
            theThread: ScraperThread used to refresh job listings.
        """

        self.myScraperThread = theThread

        self.myScraperThread.progressChanged.connect(
            self.myJobs.setRefreshProgress
        )

        self.myScraperThread.jobsBatchReady.connect(
            self.myJobs.appendJobs
        )

        self.myScraperThread.statusChanged.connect(
            self.myJobs.setRefreshStatus
        )

        self.myScraperThread.statusChanged.connect(
            self.myStatusBar.showMessage
        )

        self.myScraperThread.scrapeFinished.connect(
            self.scraperFinished
        )

        self.myScraperThread.scrapeFailed.connect(
            self.scraperFailed
        )

    def setGeocoderThread(self, theThread):
        """
        Configure the background geocoder thread.

        Args:
            theThread: GeocoderThread used to geocode missing locations.
        """

        self.myGeocoderThread = theThread

        self.myGeocoderThread.progressChanged.connect(
            self.myMap.setGeocodingProgress
        )

        self.myGeocoderThread.geocodeFinished.connect(
            self.geocodingFinished
        )

        self.myGeocoderThread.geocodeFailed.connect(
            self.geocodingFailed
        )

    # ------------------------------------------------------------------ #
    # Scraper
    # ------------------------------------------------------------------ #

    def startScraper(self):
        """
        Start a background job refresh.

        The Jobs page remains visible while the scraper runs so existing jobs
        remain accessible and newly discovered jobs can be displayed live.
        """

        if self.myScraperThread is None:

            QtWidgets.QMessageBox.warning(
                self,
                APPLICATION_NAME,
                "No scraper thread has been configured.",
            )

            return

        if self.myScraperThread.isRunning():
            return

        self.showPage(self.myJobs)

        self.myJobs.beginRefresh()

        self.myScraperThread.start()

    def scraperFinished(self, theNewCount, theFoundCount):
        """
        Handle successful completion of the scraper.

        Args:
            theNewCount: Number of postings never seen before.
            theFoundCount: Number of postings returned by the boards.
        """

        # endRefresh() reloads the table itself, honouring any active filter.
        self.myJobs.endRefresh()

        self.myJobs.setRefreshStatus(
            f"Refresh complete: {theNewCount:,} new, "
            f"{theFoundCount:,} checked"
        )

        self.myStatusBar.showMessage(
            f"Refresh complete: {theNewCount:,} new postings",
            8000,
        )

        if not self.myClosing:

            self.startGeocoding()

    def scraperFailed(self, theMessage):
        """
        Handle a scraper failure.

        Args:
            theMessage: Error message produced by the scraper.
        """

        self.myJobs.refreshFailed(theMessage)

        if self.myClosing:
            return

        QtWidgets.QMessageBox.critical(
            self,
            APPLICATION_NAME,
            f"The scraper failed:\n\n{theMessage}",
        )

    # ------------------------------------------------------------------ #
    # Geocoder
    # ------------------------------------------------------------------ #

    def startGeocoding(self):
        """
        Start background geocoding for missing job locations.
        """

        if self.myGeocoderThread is None:

            QtWidgets.QMessageBox.warning(
                self,
                APPLICATION_NAME,
                "No geocoder thread has been configured.",
            )

            return

        if self.myGeocoderThread.isRunning():
            return

        self.myMap.beginGeocoding()

        self.myGeocoderThread.start()

    def geocodingFinished(self, theCount):
        """
        Handle successful completion of location geocoding.

        Args:
            theCount: Number of locations successfully geocoded.
        """

        # endGeocoding() reloads the markers, so this is not done twice.
        self.myMap.endGeocoding()

        if theCount:

            self.myStatusBar.showMessage(
                f"Pinned {theCount:,} new location(s)",
                8000,
            )

    def geocodingFailed(self, theMessage):
        """
        Handle a geocoding failure.

        Args:
            theMessage: Error message produced by the geocoder.
        """

        self.myMap.endGeocoding()

        if self.myClosing:
            return

        QtWidgets.QMessageBox.warning(
            self,
            APPLICATION_NAME,
            f"Geocoding failed:\n\n{theMessage}",
        )

    # ------------------------------------------------------------------ #
    # Navigation
    # ------------------------------------------------------------------ #

    def showPage(self, thePage, theRemember=True):
        """
        Display a page, recording where the person came from.

        Args:
            thePage: Page widget to display.
            theRemember: Push the current page onto the history stack.
        """

        myCurrent = self.myPages.currentWidget()

        if (
                theRemember
                and myCurrent is not None
                and myCurrent is not thePage
        ):

            self.myHistory.append(myCurrent)

            # A person cannot use more history than this, and an unbounded
            # list would keep every page they ever visited alive.
            del self.myHistory[:-50]

        self.myPages.setCurrentWidget(thePage)

    def navigateBack(self):
        """
        Return to the previous page, or home when there is none.
        """

        while self.myHistory:

            myPage = self.myHistory.pop()

            if myPage is not self.myPages.currentWidget():

                self.myPages.setCurrentWidget(myPage)

                return

        self.myPages.setCurrentWidget(self.myHome)

    def showHome(self):
        """
        Display the home page and reset navigation history.
        """

        self.myHistory.clear()

        self.myPages.setCurrentWidget(self.myHome)

    def showJobs(self):
        """
        Display the jobs page.
        """

        # Reloading here would discard an active filter and interrupt a
        # running refresh, so the page keeps whatever it is already showing.
        self.showPage(self.myJobs)

    def showJob(self, theJob):
        """
        Display a single job.

        Args:
            theJob: Job data to display.
        """

        self.mySingleJobWidget.setJob(theJob)

        self.showPage(self.mySingleJobWidget)

    def navigateBackFromJob(self):
        """
        Return to the page displayed before the job was opened.

        Retained for compatibility; navigateBack() handles every page.
        """

        self.navigateBack()

    def showCompany(self, theCompanyName):
        """
        Display the jobs associated with a company.

        Args:
            theCompanyName: Company name to display.
        """

        self.mySingleCompanyWidget.setCompany(theCompanyName)

        self.showPage(self.mySingleCompanyWidget)

    def showResume(self):
        """
        Display the resume manager.
        """

        self.showPage(self.myResume)

    def showJobSearch(self):
        """
        Display the job search page.
        """

        self.showPage(self.myJobSearch)

        self.myJobSearch.focusFirstInput()

    def handleSearch(self, theSearchData):
        """
        Apply job search filters and display the results.

        Args:
            theSearchData: Dictionary containing the requested search
                keywords, location and company.
        """

        self.myJobs.applyDatabaseFilter(theSearchData)

        self.myJobs.myFilterButton.setChecked(True)

        self.showPage(self.myJobs)

    def showMap(self):
        """
        Display the job map and refresh its markers.
        """

        self.myMap.reloadMarkers()

        self.showPage(self.myMap)

    def showMapAt(self, theCityKey):
        """
        Display the map centred on a specific city.

        Args:
            theCityKey: City key to focus on.
        """

        self.showMap()

        self.myMap.focusOnLocation(theCityKey)

    def showLocation(self, theCityKey, theLocation=""):
        """
        Display jobs associated with a selected map location.

        Args:
            theCityKey: City key to display.
            theLocation: Display name for the heading.
        """

        self.mySingleLocationWidget.setLocation(
            theCityKey,
            theLocation,
        )

        self.showPage(self.mySingleLocationWidget)

    # ------------------------------------------------------------------ #
    # Shutdown
    # ------------------------------------------------------------------ #

    def stopWorkers(self):
        """
        Ask both workers to stop and wait briefly for them to finish.
        """

        self.myClosing = True

        for myThread in (
                self.myScraperThread,
                self.myGeocoderThread,
        ):

            if myThread is None or not myThread.isRunning():
                continue

            myThread.stop()

            if not myThread.wait(THREAD_SHUTDOWN_MS):

                # Better a terminated worker than a hung application; the
                # database writes are already committed in batches.
                myThread.terminate()
                myThread.wait(1000)

    def closeEvent(self, theEvent):
        """
        Stop background work before the window closes.

        Without this the application exited while its worker threads were
        still running, which Qt reports as "QThread: Destroyed while thread
        is still running" and frequently crashes.
        """

        self.stopWorkers()

        super().closeEvent(theEvent)