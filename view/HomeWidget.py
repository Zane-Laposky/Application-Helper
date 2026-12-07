"""
Landing page.

Previously three stretched buttons filled the entire window, which gave no
sense of what the application does or what state it is in. This version
centres a small card, shows how much data is stored, and wires up keyboard
shortcuts.
"""

from PySide6 import QtCore, QtGui, QtWidgets

import controller.Database.Database as myDatabase

from model.Constants import APPLICATION_NAME


class HomeWidget(QtWidgets.QWidget):

    resumeRequested = QtCore.Signal()
    searchRequested = QtCore.Signal()
    jobsRequested = QtCore.Signal()

    def __init__(self):
        super().__init__()

        self.setupUI()

    def setupUI(self):
        """
        Build the landing page.
        """

        myOuterLayout = QtWidgets.QVBoxLayout(self)
        myOuterLayout.setAlignment(QtCore.Qt.AlignCenter)

        myCard = QtWidgets.QWidget()
        myCard.setMaximumWidth(420)

        myLayout = QtWidgets.QVBoxLayout(myCard)
        myLayout.setSpacing(10)

        myTitle = QtWidgets.QLabel(APPLICATION_NAME)
        myTitle.setAlignment(QtCore.Qt.AlignCenter)
        myTitle.setStyleSheet(
            "QLabel { font-size: 28px; font-weight: bold; }"
        )

        mySubtitle = QtWidgets.QLabel(
            "Search job boards, map the results and keep your resume handy."
        )
        mySubtitle.setAlignment(QtCore.Qt.AlignCenter)
        mySubtitle.setWordWrap(True)
        mySubtitle.setStyleSheet("QLabel { color: #666666; }")

        myLayout.addWidget(myTitle)
        myLayout.addWidget(mySubtitle)
        myLayout.addSpacing(16)

        myJobsButton = self.createButton(
            "View Jobs",
            "Browse everything already stored  (Ctrl+J)",
        )

        mySearchButton = self.createButton(
            "New Job Search",
            "Search stored postings by keyword, location or company  (Ctrl+F)",
        )

        myResumeButton = self.createButton(
            "Resume Manager",
            "Upload a resume and pull out your skills  (Ctrl+R)",
        )

        for myButton in (
                myJobsButton,
                mySearchButton,
                myResumeButton,
        ):
            myLayout.addWidget(myButton)

        self.myStatusLabel = QtWidgets.QLabel()
        self.myStatusLabel.setAlignment(QtCore.Qt.AlignCenter)
        self.myStatusLabel.setStyleSheet(
            "QLabel { color: #888888; font-size: 12px; }"
        )

        myLayout.addSpacing(10)
        myLayout.addWidget(self.myStatusLabel)

        myOuterLayout.addWidget(myCard)

        myJobsButton.clicked.connect(self.jobsRequested.emit)
        mySearchButton.clicked.connect(self.searchRequested.emit)
        myResumeButton.clicked.connect(self.resumeRequested.emit)

        for myKeys, mySignal in (
                ("Ctrl+J", self.jobsRequested),
                ("Ctrl+F", self.searchRequested),
                ("Ctrl+R", self.resumeRequested),
        ):
            QtGui.QShortcut(
                QtGui.QKeySequence(myKeys),
                self,
                activated=mySignal.emit,
            )

    def createButton(self, theText, theToolTip):
        """
        Create one of the navigation buttons.

        Args:
            theText: Button label.
            theToolTip: Explanatory tooltip.

        Returns:
            Configured button.
        """

        myButton = QtWidgets.QPushButton(theText)
        myButton.setMinimumHeight(40)
        myButton.setToolTip(theToolTip)
        myButton.setCursor(QtCore.Qt.PointingHandCursor)

        return myButton

    def refreshCounts(self):
        """
        Show how much data is currently stored.
        """

        try:

            myJobs = myDatabase.getTotalJobCount()
            myCities = myDatabase.getUniqueCityCount()

        except Exception:

            self.myStatusLabel.setText("")

            return

        if myJobs == 0:

            self.myStatusLabel.setText(
                "No postings stored yet - open View Jobs to start a refresh."
            )

            return

        self.myStatusLabel.setText(
            f"{myJobs:,} postings stored across {myCities:,} cities"
        )

    def showEvent(self, theEvent):
        """
        Refresh the counts whenever the page becomes visible.
        """

        self.refreshCounts()

        super().showEvent(theEvent)