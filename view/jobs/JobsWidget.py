"""
Job listings widget.

Displays stored job listings and allows the user to search, filter, refresh,
and view individual jobs, companies, and job locations.

The widget remains usable while the background scraper is running. Existing
database results are displayed immediately and newly discovered jobs are
added to the table as scraper batches arrive.
"""

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

import controller.Database.Database as myDatabase

from model.Constants import MAX_TABLE_ROWS, SEARCH_DEBOUNCE_MS
from view.jobs.JobSearchWidget import JobSearchWidget
from view.jobs.JobTableModel import JobFilterProxyModel, JobTableModel

COLUMN_TITLE = 0
COLUMN_COMPANY = 1
COLUMN_LOCATION = 2


class JobsWidget(QtWidgets.QWidget):
    """
    Displays and filters stored job listings.

    Jobs are loaded from SQLite and can be updated incrementally while the
    background scraper is running.
    """

    reloadRequested = QtCore.Signal()
    backRequested = QtCore.Signal()
    jobSelected = QtCore.Signal(dict)
    companySelected = QtCore.Signal(str)
    mapRequested = QtCore.Signal()

    def __init__(self):
        """
        Initialize the jobs widget.
        """

        super().__init__()

        self.myFilters = {}
        self.myLastProgress = None
        self.myStatusMessage = ""
        self.myTruncated = False

        self.mySearchTimer = QtCore.QTimer(self)
        self.mySearchTimer.setSingleShot(True)
        self.mySearchTimer.setInterval(SEARCH_DEBOUNCE_MS)
        self.mySearchTimer.timeout.connect(self.applyLocalSearch)

        self.setupUI()

        self.loadJobs()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def setupUI(self):
        """
        Construct the jobs page interface.
        """

        myMainLayout = QtWidgets.QVBoxLayout(self)
        myMainLayout.setContentsMargins(10, 10, 10, 10)
        myMainLayout.setSpacing(6)

        # ---------------------------------------------------------- #
        # Top bar
        # ---------------------------------------------------------- #

        myTopBar = QtWidgets.QHBoxLayout()

        self.myReloadButton = self.createToolButton(
            "reload.png",
            "Reload",
            "Refresh job listings (F5)",
        )

        self.mySearchBox = QtWidgets.QLineEdit()
        self.mySearchBox.setPlaceholderText(
            "Search loaded jobs..."
        )
        self.mySearchBox.setClearButtonEnabled(True)

        self.myFilterButton = self.createToolButton(
            "filter.png",
            "Filter",
            "Filter against the database",
        )
        self.myFilterButton.setCheckable(True)

        self.myMapButton = self.createToolButton(
            "map.png",
            "Map",
            "View job locations on a map",
        )

        self.myBackButton = self.createToolButton(
            "back.png",
            "Back",
            "Back to home",
        )

        myTopBar.addWidget(self.myReloadButton)
        myTopBar.addWidget(self.mySearchBox, 1)
        myTopBar.addWidget(self.myFilterButton)
        myTopBar.addWidget(self.myMapButton)
        myTopBar.addWidget(self.myBackButton)

        # ---------------------------------------------------------- #
        # Refresh indicator
        # ---------------------------------------------------------- #

        self.myRefreshBar = QtWidgets.QProgressBar()
        self.myRefreshBar.setFixedHeight(4)
        self.myRefreshBar.setTextVisible(False)
        self.myRefreshBar.setRange(0, 0)
        self.myRefreshBar.hide()

        # ---------------------------------------------------------- #
        # Database filter
        # ---------------------------------------------------------- #

        self.myFilterMenu = JobSearchWidget()
        self.myFilterMenu.hide()

        # ---------------------------------------------------------- #
        # Results table
        # ---------------------------------------------------------- #

        self.myModel = JobTableModel()

        self.myProxy = JobFilterProxyModel(self)
        self.myProxy.setSourceModel(self.myModel)

        self.myTable = QtWidgets.QTableView()
        self.myTable.setModel(self.myProxy)

        self.myTable.verticalHeader().setVisible(False)
        self.myTable.setShowGrid(False)
        self.myTable.setWordWrap(False)
        self.myTable.setAlternatingRowColors(True)
        self.myTable.setSortingEnabled(True)
        self.myTable.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows
        )
        self.myTable.setSelectionMode(
            QtWidgets.QAbstractItemView.SingleSelection
        )
        self.myTable.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers
        )
        self.myTable.setHorizontalScrollMode(
            QtWidgets.QAbstractItemView.ScrollPerPixel
        )
        self.myTable.setVerticalScrollMode(
            QtWidgets.QAbstractItemView.ScrollPerPixel
        )

        # Uniform row heights let the view skip measuring every row, which
        # matters once the table holds thousands of postings.
        self.myTable.verticalHeader().setDefaultSectionSize(24)
        self.myTable.verticalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.Fixed
        )

        self.myTable.setStyleSheet(
            """
            QTableView {
                outline: none;
                border: none;
            }
            QTableView::item:hover {
                background-color: rgba(0, 0, 0, 15);
            }
            """
        )

        myHeader = self.myTable.horizontalHeader()
        myHeader.setSectionResizeMode(
            COLUMN_TITLE,
            QtWidgets.QHeaderView.Stretch,
        )
        myHeader.setSectionResizeMode(
            COLUMN_COMPANY,
            QtWidgets.QHeaderView.Interactive,
        )
        myHeader.setSectionResizeMode(
            COLUMN_LOCATION,
            QtWidgets.QHeaderView.Interactive,
        )
        myHeader.setHighlightSections(False)

        self.myTable.setColumnWidth(COLUMN_COMPANY, 200)
        self.myTable.setColumnWidth(COLUMN_LOCATION, 200)

        # ---------------------------------------------------------- #
        # Empty state and status
        # ---------------------------------------------------------- #

        self.myEmptyLabel = QtWidgets.QLabel()
        self.myEmptyLabel.setAlignment(QtCore.Qt.AlignCenter)
        self.myEmptyLabel.setWordWrap(True)
        self.myEmptyLabel.setStyleSheet(
            "QLabel { color: #666666; font-size: 13px; }"
        )
        self.myEmptyLabel.hide()

        self.myStatusLabel = QtWidgets.QLabel()
        self.myStatusLabel.setStyleSheet(
            "QLabel { color: #666666; font-size: 12px; }"
        )

        myMainLayout.addLayout(myTopBar)
        myMainLayout.addWidget(self.myRefreshBar)
        myMainLayout.addWidget(self.myFilterMenu)
        myMainLayout.addWidget(self.myTable, 1)
        myMainLayout.addWidget(self.myEmptyLabel)
        myMainLayout.addWidget(self.myStatusLabel)

        # ---------------------------------------------------------- #
        # Connections and shortcuts
        # ---------------------------------------------------------- #

        self.myReloadButton.clicked.connect(self.reloadRequested.emit)
        self.myBackButton.clicked.connect(self.backRequested.emit)
        self.myFilterButton.toggled.connect(self.onFilterToggled)
        self.myMapButton.clicked.connect(self.mapRequested.emit)

        self.mySearchBox.textChanged.connect(self.mySearchTimer.start)
        self.mySearchBox.returnPressed.connect(self.applyLocalSearch)

        self.myTable.clicked.connect(self.handleCellClicked)
        self.myTable.activated.connect(self.handleCellClicked)

        self.myFilterMenu.pushJobSearch.connect(self.applyDatabaseFilter)
        self.myFilterMenu.searchCleared.connect(self.clearDatabaseFilter)

        QtGui.QShortcut(
            QtGui.QKeySequence("F5"),
            self,
            activated=self.reloadRequested.emit,
        )

        QtGui.QShortcut(
            QtGui.QKeySequence.Find,
            self,
            activated=self.mySearchBox.setFocus,
        )

    def createToolButton(
            self,
            theFileName,
            theFallbackText,
            theToolTip,
    ):
        """
        Create a small icon button.

        A fallback character is displayed when the icon file is missing.

        Args:
            theFileName: Icon filename.
            theFallbackText: Text used as a fallback.
            theToolTip: Button tooltip.

        Returns:
            Configured button.
        """

        myButton = QtWidgets.QPushButton()
        myButton.setFixedSize(28, 28)
        myButton.setToolTip(theToolTip)
        myButton.setCursor(QtCore.Qt.PointingHandCursor)

        myPath = (
                Path(__file__).resolve().parent
                / theFileName
        )

        if myPath.exists():

            myButton.setIcon(
                QtGui.QIcon(str(myPath))
            )

            myButton.setIconSize(
                QtCore.QSize(16, 16)
            )

        else:

            myButton.setText(
                theFallbackText[0]
            )

        return myButton

    # ------------------------------------------------------------------ #
    # Filtering
    # ------------------------------------------------------------------ #

    def onFilterToggled(self, theChecked):
        """
        Show or hide the database filter controls.

        Args:
            theChecked: Whether database filtering is enabled.
        """

        self.mySearchBox.setEnabled(not theChecked)
        self.myFilterMenu.setVisible(theChecked)

        if theChecked:

            self.myFilterMenu.focusFirstInput()

        else:

            self.clearDatabaseFilter()

    def applyDatabaseFilter(self, theSearchData):
        """
        Apply database-level job filters.

        Args:
            theSearchData: Dictionary containing search criteria.
        """

        self.myFilters = {
            "theKeywords": self.cleanFilterValue(
                theSearchData.get("keywords")
            ),
            "theLocations": self.cleanFilterValue(
                theSearchData.get("location")
            ),
            "theCompanies": self.cleanFilterValue(
                theSearchData.get("company")
            ),
        }

        self.loadJobs(**self.myFilters)

    def cleanFilterValue(self, theValue):
        """
        Normalize an optional filter value.

        Args:
            theValue: Filter value.

        Returns:
            Stripped value or None.
        """

        if theValue is None:
            return None

        myValue = str(theValue).strip()

        return myValue or None

    def clearDatabaseFilter(self):
        """
        Remove all database filters and reload the jobs.
        """

        if not self.myFilters:
            return

        self.myFilters = {}

        self.loadJobs()

    def applyLocalSearch(self):
        """
        Apply the debounced local search box to the loaded rows.
        """

        self.mySearchTimer.stop()

        self.myProxy.setSearchText(
            self.mySearchBox.text()
        )

        self.updateRefreshStatusLabel()

    def filterJobs(self, theText=None):
        """
        Filter currently loaded table rows using local text matching.

        Retained for callers that set the search text directly.

        Args:
            theText: Optional text to place in the search box.
        """

        if theText is not None:

            self.mySearchBox.setText(str(theText))

        self.applyLocalSearch()

    # ------------------------------------------------------------------ #
    # Database loading
    # ------------------------------------------------------------------ #

    def loadJobs(
            self,
            theKeywords=None,
            theLocations=None,
            theCompanies=None,
    ):
        """
        Reload jobs from the database.

        Only the columns the table renders are selected, and the number of
        rows is capped so a very large database cannot lock up the UI.

        Args:
            theKeywords: Optional title filter.
            theLocations: Optional location filter.
            theCompanies: Optional company filter.
        """

        myJobs = myDatabase.queryJobsForList(
            theKeywords=theKeywords,
            theLocations=theLocations,
            theCompanies=theCompanies,
            theLimit=MAX_TABLE_ROWS,
        )

        self.myTruncated = len(myJobs) >= MAX_TABLE_ROWS

        self.myModel.setJobs(myJobs)

        self.applyLocalSearch()

        self.updateEmptyState()

    def appendJobs(self, theJobs):
        """
        Add newly discovered jobs to the table.

        Jobs are added as scraper batches arrive so progress is visible
        without waiting for the entire refresh to complete.

        Args:
            theJobs: Iterable of JobData objects or job dictionaries.
        """

        if self.myFilters or self.myTruncated:
            return

        myRows = []

        for myJob in theJobs:

            if hasattr(myJob, "toParameters"):

                myParameters = myJob.toParameters()

                myRows.append(
                    {
                        "id": myParameters["id"],
                        "title": myParameters["title"],
                        "company": myParameters["company"],
                        "location": myParameters["location"],
                        "cityKey": myParameters["cityKey"],
                        "platform": myParameters["platform"],
                        "pay": myParameters["pay"],
                        "url": myParameters["url"],
                        "score": myParameters["score"],
                        "seen": 0,
                    }
                )

            elif isinstance(myJob, dict):

                myRows.append(myJob)

        if not myRows:
            return

        self.myModel.upsertJobs(myRows)

        self.updateRefreshStatusLabel()
        self.updateEmptyState()

    # ------------------------------------------------------------------ #
    # Background refresh
    # ------------------------------------------------------------------ #

    def beginRefresh(self):
        """
        Prepare the widget for a background scraper refresh.
        """

        self.myLastProgress = None

        self.myRefreshBar.setRange(0, 0)
        self.myRefreshBar.show()

        self.myReloadButton.setEnabled(False)
        self.myReloadButton.setToolTip("Refreshing...")

        if self.myModel.rowCount() == 0:

            self.myStatusMessage = (
                "Checking job boards for the first time - this can take a "
                "few minutes. Jobs appear here as they are found."
            )

        self.updateRefreshStatusLabel()
        self.updateEmptyState()

    def setRefreshProgress(self, theDone, theTotal):
        """
        Update the scraper progress indicator.

        Args:
            theDone: Number of completed boards.
            theTotal: Total number of boards.
        """

        if theTotal <= 0:

            self.myRefreshBar.setRange(0, 0)

            return

        self.myRefreshBar.setRange(0, theTotal)
        self.myRefreshBar.setValue(theDone)

        self.myLastProgress = (theDone, theTotal)

        self.updateRefreshStatusLabel()

    def setRefreshStatus(self, theText):
        """
        Display a scraper status message.

        Args:
            theText: Current scraper status.
        """

        self.myStatusMessage = str(theText or "")

        self.myReloadButton.setToolTip(
            self.myStatusMessage or "Refresh job listings"
        )

        self.updateRefreshStatusLabel()

    def updateRefreshStatusLabel(self):
        """
        Update the visible job count and scraper progress.
        """

        myVisible = self.myProxy.rowCount()
        myLoaded = self.myModel.rowCount()

        if myVisible == myLoaded:

            myText = f"{myLoaded:,} job(s)"

        else:

            myText = f"{myVisible:,} of {myLoaded:,} job(s)"

        if self.myTruncated:

            myText += (
                f" - showing the first {MAX_TABLE_ROWS:,}; "
                f"use the filter to narrow the search"
            )

        if self.myLastProgress is not None:

            myDone, myTotal = self.myLastProgress

            myText += f" - checked {myDone:,} / {myTotal:,} boards"

        elif self.myStatusMessage:

            myText += f" - {self.myStatusMessage}"

        self.myStatusLabel.setText(myText)

    def updateEmptyState(self):
        """
        Show an explanation when the table has nothing to display.
        """

        myHasRows = self.myProxy.rowCount() > 0

        self.myTable.setVisible(myHasRows)
        self.myEmptyLabel.setVisible(not myHasRows)

        if myHasRows:
            return

        if self.myRefreshBar.isVisible():

            self.myEmptyLabel.setText(
                "Searching job boards...\n\n"
                "Listings appear here as they are found."
            )

        elif self.myFilters or self.mySearchBox.text().strip():

            self.myEmptyLabel.setText(
                "No jobs match the current search.\n\n"
                "Try removing a filter or searching for something broader."
            )

        else:

            self.myEmptyLabel.setText(
                "No jobs stored yet.\n\n"
                "Use the refresh button to check the job boards."
            )

    def endRefresh(self):
        """
        Finish the visual refresh state and reload final database results.
        """

        self.myLastProgress = None

        self.myRefreshBar.hide()

        self.myReloadButton.setEnabled(True)
        self.myReloadButton.setToolTip("Refresh job listings (F5)")

        self.loadJobs(**self.myFilters)

        self.updateRefreshStatusLabel()

    def refreshFailed(self, theMessage):
        """
        End the refresh state after a scraper failure.

        Args:
            theMessage: Error message from the scraper.
        """

        self.myLastProgress = None

        self.myRefreshBar.hide()

        self.myReloadButton.setEnabled(True)
        self.myReloadButton.setToolTip("Refresh job listings (F5)")

        self.setRefreshStatus(
            f"Refresh failed: {theMessage}"
        )

        self.updateEmptyState()

    # ------------------------------------------------------------------ #
    # Selection
    # ------------------------------------------------------------------ #

    def handleCellClicked(self, theIndex):
        """
        Handle selection of a job table cell.

        Clicking the company column opens the company page. Clicking another
        column opens the individual job page.

        Args:
            theIndex: Proxy model index that was clicked.
        """

        if not theIndex.isValid():
            return

        mySourceIndex = self.myProxy.mapToSource(theIndex)

        myJob = self.myModel.jobAt(
            mySourceIndex.row()
        )

        if not myJob:
            return

        if theIndex.column() == COLUMN_COMPANY:

            myCompany = str(myJob.get("company") or "")

            if myCompany:

                self.companySelected.emit(myCompany)

            return

        self.jobSelected.emit(dict(myJob))