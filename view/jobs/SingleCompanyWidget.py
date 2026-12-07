"""Every posting from one company, reached by clicking the company column."""

from PySide6 import QtCore, QtWidgets

import controller.Database.Database as myDatabase

from view.jobs.JobTableModel import JobTableModel


class SingleCompanyWidget(QtWidgets.QWidget):

    backRequested = QtCore.Signal()
    jobSelected = QtCore.Signal(dict)

    def __init__(self):
        super().__init__()

        self.myCompany = None

        self.setupUI()

    def setupUI(self):
        myLayout = QtWidgets.QVBoxLayout(self)
        myLayout.setContentsMargins(15, 15, 15, 15)

        self.myBackButton = QtWidgets.QPushButton("  Back to Jobs")
        self.myBackButton.setFixedSize(120, 28)

        self.myCompanyTitle = QtWidgets.QLabel()
        self.myCompanyTitle.setWordWrap(True)
        self.myCompanyTitle.setStyleSheet(
            "QLabel { font-size: 24px; font-weight: bold; }"
        )

        self.myJobCountLabel = QtWidgets.QLabel()
        self.myJobCountLabel.setStyleSheet(
            "QLabel { font-size: 14px; color: #666666; margin-bottom: 10px; }"
        )

        self.myModel = JobTableModel(
            theColumns=("title", "location", "platform"),
            theHeaders=("Title", "Location", "Source"),
        )

        self.myJobsTable = QtWidgets.QTableView()
        self.myJobsTable.setModel(self.myModel)
        self.myJobsTable.verticalHeader().setVisible(False)
        self.myJobsTable.setShowGrid(False)
        self.myJobsTable.setAlternatingRowColors(True)
        self.myJobsTable.setSortingEnabled(True)
        self.myJobsTable.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows
        )
        self.myJobsTable.setSelectionMode(
            QtWidgets.QAbstractItemView.SingleSelection
        )
        self.myJobsTable.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers
        )
        self.myJobsTable.verticalHeader().setDefaultSectionSize(24)

        self.myJobsTable.setStyleSheet(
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

        myHeader = self.myJobsTable.horizontalHeader()
        myHeader.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        myHeader.setSectionResizeMode(1, QtWidgets.QHeaderView.Interactive)
        myHeader.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
        myHeader.setHighlightSections(False)

        self.myJobsTable.setColumnWidth(1, 220)
        self.myJobsTable.setColumnWidth(2, 120)

        myLayout.addWidget(self.myBackButton)
        myLayout.addWidget(self.myCompanyTitle)
        myLayout.addWidget(self.myJobCountLabel)
        myLayout.addWidget(self.myJobsTable, 1)

        self.myBackButton.clicked.connect(self.backRequested.emit)
        self.myJobsTable.clicked.connect(self.openJob)
        self.myJobsTable.activated.connect(self.openJob)

    def setCompany(self, theCompanyName):
        """
        Show every posting from one company.

        The exact match happens in SQL now; the previous version pulled every
        loosely-matching LIKE row back and discarded most of them in Python.

        Args:
            theCompanyName: Company to display.
        """

        self.myCompany = theCompanyName

        self.myCompanyTitle.setText(theCompanyName or "Unknown Company")

        myJobs = myDatabase.queryJobsForList(
            theCompanyExact=theCompanyName
        )

        self.myJobCountLabel.setText(
            f"Open Positions: {len(myJobs):,}"
        )

        self.myModel.setJobs(myJobs)

    def openJob(self, theIndex):
        """
        Open the selected posting.

        Args:
            theIndex: Clicked model index.
        """

        if not theIndex.isValid():
            return

        myJob = self.myModel.jobAt(theIndex.row())

        if myJob:

            self.jobSelected.emit(dict(myJob))