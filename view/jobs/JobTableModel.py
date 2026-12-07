"""
Table model shared by every list of jobs.

The previous implementation built three QTableWidgetItem objects per row and
stored a complete copy of the job dictionary on each of them, then re-scanned
every visible cell on every keystroke. With tens of thousands of postings
that is slow to populate, slow to filter and holds three copies of every
stored description in memory.

A model/view pair fixes all three problems: rows are plain dictionaries, the
view only asks for the cells it paints, and filtering runs against one
pre-lowercased string per row.
"""

from PySide6 import QtCore, QtGui


class JobTableModel(QtCore.QAbstractTableModel):
    """
    Read-only table of job dictionaries.
    """

    def __init__(
            self,
            theColumns=None,
            theHeaders=None,
            theParent=None,
    ):
        """
        Initialize the model.

        Args:
            theColumns: Job dictionary keys, one per column.
            theHeaders: Column titles.
            theParent: Optional Qt parent.
        """

        super().__init__(theParent)

        self.myColumns = tuple(
            theColumns
            or ("title", "company", "location")
        )

        self.myHeaders = tuple(
            theHeaders
            or ("Title", "Company", "Location")
        )

        self.myJobs = []
        self.myHaystacks = []
        self.myRowsByID = {}

    # ------------------------------------------------------------------ #
    # Qt model interface
    # ------------------------------------------------------------------ #

    def rowCount(self, theParent=QtCore.QModelIndex()):
        """Return the number of jobs."""

        if theParent.isValid():
            return 0

        return len(self.myJobs)

    def columnCount(self, theParent=QtCore.QModelIndex()):
        """Return the number of columns."""

        if theParent.isValid():
            return 0

        return len(self.myColumns)

    def data(self, theIndex, theRole=QtCore.Qt.DisplayRole):
        """
        Return the value for a cell.

        Args:
            theIndex: Model index.
            theRole: Requested Qt role.

        Returns:
            Cell value for the role, or None.
        """

        if not theIndex.isValid():
            return None

        myJob = self.myJobs[theIndex.row()]

        if theRole in (QtCore.Qt.DisplayRole, QtCore.Qt.ToolTipRole):

            myColumn = self.myColumns[theIndex.column()]

            myValue = myJob.get(myColumn)

            if myValue in (None, ""):
                return ""

            return str(myValue)

        if theRole == QtCore.Qt.UserRole:
            return myJob

        if theRole == QtCore.Qt.FontRole and myJob.get("seen"):

            # Postings already opened are de-emphasised rather than hidden.
            myFont = QtGui.QFont()
            myFont.setItalic(True)

            return myFont

        return None

    def headerData(
            self,
            theSection,
            theOrientation,
            theRole=QtCore.Qt.DisplayRole,
    ):
        """Return the header label for a column."""

        if (
                theRole != QtCore.Qt.DisplayRole
                or theOrientation != QtCore.Qt.Horizontal
        ):
            return None

        if 0 <= theSection < len(self.myHeaders):
            return self.myHeaders[theSection]

        return None

    # ------------------------------------------------------------------ #
    # Content
    # ------------------------------------------------------------------ #

    def buildHaystack(self, theJob):
        """
        Build the lowercase string used for local filtering.

        Args:
            theJob: Job dictionary.

        Returns:
            Searchable string.
        """

        return " | ".join(
            str(theJob.get(myColumn) or "")
            for myColumn in self.myColumns
        ).lower()

    def setJobs(self, theJobs):
        """
        Replace the model's contents.

        Args:
            theJobs: Iterable of job dictionaries.
        """

        self.beginResetModel()

        self.myJobs = list(theJobs)

        self.myHaystacks = [
            self.buildHaystack(myJob)
            for myJob in self.myJobs
        ]

        self.myRowsByID = {
            myJob.get("id"): myRow
            for myRow, myJob in enumerate(self.myJobs)
            if myJob.get("id") is not None
        }

        self.endResetModel()

    def upsertJobs(self, theJobs):
        """
        Add new jobs and refresh existing ones.

        Args:
            theJobs: Iterable of job dictionaries.

        Returns:
            Number of rows appended.
        """

        myAdded = []

        for myJob in theJobs:

            myJobID = myJob.get("id")

            myRow = (
                self.myRowsByID.get(myJobID)
                if myJobID is not None
                else None
            )

            if myRow is None:

                myAdded.append(myJob)

                continue

            self.myJobs[myRow] = myJob
            self.myHaystacks[myRow] = self.buildHaystack(myJob)

            self.dataChanged.emit(
                self.index(myRow, 0),
                self.index(myRow, self.columnCount() - 1),
            )

        if not myAdded:
            return 0

        myFirst = len(self.myJobs)
        myLast = myFirst + len(myAdded) - 1

        self.beginInsertRows(
            QtCore.QModelIndex(),
            myFirst,
            myLast,
        )

        for myJob in myAdded:

            myJobID = myJob.get("id")

            if myJobID is not None:

                self.myRowsByID[myJobID] = len(self.myJobs)

            self.myJobs.append(myJob)

            self.myHaystacks.append(
                self.buildHaystack(myJob)
            )

        self.endInsertRows()

        return len(myAdded)

    def clear(self):
        """Remove every row."""

        self.setJobs([])

    def jobAt(self, theRow):
        """
        Return the job dictionary for a row.

        Args:
            theRow: Source row index.

        Returns:
            Job dictionary, or None.
        """

        if 0 <= theRow < len(self.myJobs):
            return self.myJobs[theRow]

        return None

    def haystackAt(self, theRow):
        """
        Return the pre-lowercased search string for a row.

        Args:
            theRow: Source row index.

        Returns:
            Searchable string.
        """

        if 0 <= theRow < len(self.myHaystacks):
            return self.myHaystacks[theRow]

        return ""


class JobFilterProxyModel(QtCore.QSortFilterProxyModel):
    """
    Filters loaded rows with an all-terms-must-match search.
    """

    def __init__(self, theParent=None):
        """
        Initialize the proxy.

        Args:
            theParent: Optional Qt parent.
        """

        super().__init__(theParent)

        self.myTerms = ()

        self.setDynamicSortFilter(True)

    def setSearchText(self, theText):
        """
        Set the local search terms.

        Args:
            theText: Raw search text.
        """

        myTerms = tuple(
            str(theText or "").lower().split()
        )

        if myTerms == self.myTerms:
            return

        self.myTerms = myTerms

        self.invalidateFilter()

    def filterAcceptsRow(self, theRow, theParent):
        """
        Return whether a source row passes the current search.

        Args:
            theRow: Source row index.
            theParent: Source parent index.

        Returns:
            True when every search term appears in the row.
        """

        if not self.myTerms:
            return True

        myHaystack = self.sourceModel().haystackAt(theRow)

        return all(
            myTerm in myHaystack
            for myTerm in self.myTerms
        )