"""
Reusable job search form.

Used twice: embedded inside the jobs page as its database filter, and as a
standalone search page reached from the home screen. The standalone use
needs a way back, which is why backRequested exists - previously the search
page was a dead end with no way to leave it.
"""

from PySide6 import QtCore, QtGui, QtWidgets

from model.Constants import SEARCH_DEBOUNCE_MS


class JobSearchWidget(QtWidgets.QWidget):

    pushJobSearch = QtCore.Signal(dict)
    searchCleared = QtCore.Signal()
    backRequested = QtCore.Signal()

    def __init__(self, theShowBackButton=False):
        """
        Initialize the search form.

        Args:
            theShowBackButton: Show a back button for standalone use.
        """

        super().__init__()

        self.myShowBackButton = theShowBackButton
        self.myLastSearch = None

        self.mySearchTimer = QtCore.QTimer(self)
        self.mySearchTimer.setSingleShot(True)
        self.mySearchTimer.setInterval(
            max(SEARCH_DEBOUNCE_MS, 300)
        )
        self.mySearchTimer.timeout.connect(self.executeSearch)

        self.setupUI()

    def setupUI(self):
        """
        Build the search form.
        """

        myLayout = QtWidgets.QVBoxLayout(self)
        myLayout.setContentsMargins(0, 6, 0, 6)
        myLayout.setSpacing(6)

        if self.myShowBackButton:

            myBackButton = QtWidgets.QPushButton("  Back")
            myBackButton.setFixedSize(120, 28)
            myBackButton.clicked.connect(self.backRequested.emit)

            myHeader = QtWidgets.QLabel("Search Jobs")
            myHeader.setStyleSheet(
                "QLabel { font-size: 20px; font-weight: bold; }"
            )

            myLayout.addWidget(myBackButton)
            myLayout.addWidget(myHeader)

        self.myKeywordInput = QtWidgets.QLineEdit()
        self.myLocationInput = QtWidgets.QLineEdit()
        self.myCompanyInput = QtWidgets.QLineEdit()

        self.myKeywordInput.setPlaceholderText(
            "Keywords (ex: Python, Java, Software Engineer)"
        )
        self.myLocationInput.setPlaceholderText("Location (ex: Seattle, WA)")
        self.myCompanyInput.setPlaceholderText("Company (ex: SpaceX, Carvana)")

        for myInput in self.inputs():

            myInput.setClearButtonEnabled(True)
            myInput.textChanged.connect(self.mySearchTimer.start)
            myInput.returnPressed.connect(self.executeSearch)

            myLayout.addWidget(myInput)

        myButtonRow = QtWidgets.QHBoxLayout()
        myButtonRow.addStretch()

        self.myClearButton = QtWidgets.QPushButton("Clear")
        self.mySearchButton = QtWidgets.QPushButton("Search")
        self.mySearchButton.setDefault(True)

        myButtonRow.addWidget(self.myClearButton)
        myButtonRow.addWidget(self.mySearchButton)

        myLayout.addLayout(myButtonRow)

        if self.myShowBackButton:
            myLayout.addStretch()

        self.mySearchButton.clicked.connect(self.executeSearch)
        self.myClearButton.clicked.connect(self.clearSearch)

        QtGui.QShortcut(
            QtGui.QKeySequence(QtCore.Qt.Key_Escape),
            self,
            activated=self.handleEscape,
        )

    def inputs(self):
        """
        Return the three text inputs.

        Returns:
            Tuple of QLineEdit widgets.
        """

        return (
            self.myKeywordInput,
            self.myLocationInput,
            self.myCompanyInput,
        )

    def focusFirstInput(self):
        """
        Move keyboard focus into the keyword field.
        """

        self.myKeywordInput.setFocus()

    def currentSearch(self):
        """
        Return the current search criteria.

        Returns:
            Dictionary of search criteria.
        """

        return {
            "keywords": self.myKeywordInput.text().strip(),
            "location": self.myLocationInput.text().strip(),
            "company": self.myCompanyInput.text().strip(),
        }

    def executeSearch(self):
        """
        Emit the current search criteria.

        An identical search is not re-emitted, which keeps the debounce timer
        from re-querying the database when nothing actually changed.
        """

        self.mySearchTimer.stop()

        mySearch = self.currentSearch()

        if mySearch == self.myLastSearch:
            return

        self.myLastSearch = mySearch

        if not any(mySearch.values()):

            self.searchCleared.emit()

            return

        self.pushJobSearch.emit(mySearch)

    def clearSearch(self):
        """
        Clear every field and report that the search was cleared.
        """

        self.mySearchTimer.stop()

        for myInput in self.inputs():

            myInput.blockSignals(True)
            myInput.clear()
            myInput.blockSignals(False)

        self.myLastSearch = self.currentSearch()

        self.searchCleared.emit()

    def handleEscape(self):
        """
        Clear the form, or leave the page when it is already empty.
        """

        if any(self.currentSearch().values()):

            self.clearSearch()

            return

        self.backRequested.emit()