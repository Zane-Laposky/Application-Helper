"""Jobs in one city -- reached by clicking a pin's popup on the map.

Mirrors SingleCompanyWidget, filtered by city key instead of company. The
key is matched exactly in SQL: the previous version ran a LIKE query on the
pin's display string, so a pin built from "New York, NY" would miss every
posting stored as plain "New York".
"""

from PySide6 import QtCore, QtWidgets

import controller.Database.Database as myDatabase

from view.jobs.JobTableModel import JobTableModel


class SingleLocationWidget(QtWidgets.QWidget):

    backRequested = QtCore.Signal()
    jobSelected = QtCore.Signal(dict)

    def __init__(self):
        super().__init__()

        self.myCityKey = None

        self.setupUI()

    def setupUI(self):
        myLayout = QtWidgets.QVBoxLayout(self)
        myLayout.setContentsMargins(15, 15, 15, 15)

        self.myBackButton = QtWidgets.QPushButton("  Back to Map")
        self.myBackButton.setFixedSize(120, 28)

        self.myLocationTitle = QtWidgets.QLabel()
        self.myLocationTitle.setWordWrap(True)
        self.myLocationTitle.setStyleSheet(
            "QLabel { font-size: 24px; font-weight: bold; }"
        )

        self.myJobCountLabel = QtWidgets.QLabel()
        self.myJobCountLabel.setStyleSheet(
            "QLabel { font-size: 14px; color: #666666; margin-bottom: 10px; }"
        )

        self.myModel = JobTableModel(
            theColumns=("title", "company", "platform"),
            theHeaders=("Title", "Company", "Source"),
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
        myLayout.addWidget(self.myLocationTitle)
        myLayout.addWidget(self.myJobCountLabel)
        myLayout.addWidget(self.myJobsTable, 1)

        self.myBackButton.clicked.connect(self.backRequested.emit)
        self.myJobsTable.clicked.connect(self.openJob)
        self.myJobsTable.activated.connect(self.openJob)

    def setLocation(self, theCityKey, theDisplayName=""):
        """
        Show every posting in one city.

        Args:
            theCityKey: City key, or any location string.
            theDisplayName: Optional heading text.
        """

        self.myCityKey = myDatabase.cityKey(
            theCityKey or theDisplayName
        )

        self.myLocationTitle.setText(
            theDisplayName
            or (self.myCityKey or "Unknown Location").title()
        )

        myJobs = myDatabase.queryJobsForList(
            theCityKey=self.myCityKey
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