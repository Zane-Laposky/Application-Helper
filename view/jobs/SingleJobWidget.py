"""
A single job posting.

The list views only carry the handful of columns they render, so this page
loads the complete record from the database when it opens. That keeps stored
descriptions out of the jobs table entirely.
"""

from html import escape

from PySide6 import QtCore, QtGui, QtWidgets

import controller.Database.Database as myDatabase


class SingleJobWidget(QtWidgets.QWidget):

    backRequested = QtCore.Signal()
    mapRequested = QtCore.Signal(str)  # the job's city key

    def __init__(self):
        super().__init__()

        self.myJob = {}

        self.setupUI()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def setupUI(self):
        myLayout = QtWidgets.QVBoxLayout(self)
        myLayout.setContentsMargins(15, 15, 15, 15)
        myLayout.setSpacing(6)

        self.myBackButton = QtWidgets.QPushButton("  Back to Jobs")
        self.myBackButton.setFixedSize(120, 28)

        self.myTitle = QtWidgets.QLabel()
        self.myTitle.setWordWrap(True)
        self.myTitle.setTextInteractionFlags(
            QtCore.Qt.TextSelectableByMouse
        )
        self.myTitle.setStyleSheet(
            "QLabel { font-size: 24px; font-weight: bold; }"
        )

        self.myCompany = QtWidgets.QLabel()
        self.myCompany.setStyleSheet(
            "QLabel { font-size: 16px; font-weight: bold; }"
        )

        self.myLocation = QtWidgets.QLabel()
        self.myLocation.setStyleSheet("QLabel { font-size: 14px; }")

        self.myMeta = QtWidgets.QLabel()
        self.myMeta.setWordWrap(True)
        self.myMeta.setStyleSheet(
            "QLabel { font-size: 12px; color: #666666; }"
        )

        self.myApplyButton = QtWidgets.QPushButton("Open Application")
        self.myApplyButton.setFixedHeight(32)
        self.myApplyButton.setCursor(QtCore.Qt.PointingHandCursor)

        self.myCopyButton = QtWidgets.QPushButton("Copy Link")
        self.myCopyButton.setFixedHeight(28)

        self.myMapButton = QtWidgets.QPushButton("View on Map")
        self.myMapButton.setFixedHeight(28)

        myButtonRow = QtWidgets.QHBoxLayout()
        myButtonRow.addWidget(self.myApplyButton, 1)
        myButtonRow.addWidget(self.myCopyButton)
        myButtonRow.addWidget(self.myMapButton)

        self.myDescription = QtWidgets.QTextBrowser()
        self.myDescription.setOpenExternalLinks(True)
        self.myDescription.setReadOnly(True)
        self.myDescription.setStyleSheet(
            "QTextBrowser { font-size: 14px; padding: 15px; border: none; }"
        )

        for myWidget in (
                self.myBackButton,
                self.myTitle,
                self.myCompany,
                self.myLocation,
                self.myMeta,
        ):
            myLayout.addWidget(myWidget)

        myLayout.addLayout(myButtonRow)
        myLayout.addWidget(self.myDescription, 1)

        self.myBackButton.clicked.connect(self.backRequested.emit)
        self.myApplyButton.clicked.connect(self.openApplication)
        self.myCopyButton.clicked.connect(self.copyLink)
        self.myMapButton.clicked.connect(self.viewOnMap)

        QtGui.QShortcut(
            QtGui.QKeySequence(QtCore.Qt.Key_Escape),
            self,
            activated=self.backRequested.emit,
        )

    # ------------------------------------------------------------------ #
    # Data
    # ------------------------------------------------------------------ #

    def setJob(self, theJob):
        """
        Display a posting, loading its full record from the database.

        Args:
            theJob: Job dictionary, which may only contain list columns.
        """

        myJob = dict(theJob or {})

        myFullRow = myDatabase.getJob(
            myJob.get("id")
        )

        if myFullRow is not None:

            myJob = dict(myFullRow)

        self.myJob = myJob

        self.myTitle.setText(
            myJob.get("title") or "Unknown Position"
        )

        self.myCompany.setText(
            myJob.get("company") or "Unknown Company"
        )

        self.myLocation.setText(
            f"Location: {myJob.get('location') or 'Unknown'}"
        )

        myMetaParts = [
            f"Platform: {myJob.get('platform') or 'Unknown'}"
        ]

        if myJob.get("pay"):
            myMetaParts.append(f"Pay: {myJob['pay']}")

        if myJob.get("firstPublished"):
            myMetaParts.append(f"Posted: {myJob['firstPublished'][:10]}")

        if myJob.get("applicationDeadline"):
            myMetaParts.append(
                f"Closes: {myJob['applicationDeadline'][:10]}"
            )

        if myJob.get("seen"):
            myMetaParts.append("Previously viewed")

        self.myMeta.setText("   |   ".join(myMetaParts))

        myHasURL = bool(myJob.get("url"))

        self.myApplyButton.setEnabled(myHasURL)
        self.myCopyButton.setEnabled(myHasURL)
        self.myMapButton.setEnabled(
            bool(myJob.get("cityKey") or myJob.get("location"))
        )

        self.myDescription.setHtml(
            self.buildDescriptionHTML()
        )

        self.myDescription.verticalScrollBar().setValue(0)

        if myJob.get("id"):

            myDatabase.markSeen(myJob["id"])

    def buildDescriptionHTML(self):
        """
        Render the stored description.

        Plain-text descriptions are escaped and line-broken rather than
        discarded, which is what happened previously when a board supplied
        plain text and no HTML.

        Returns:
            HTML document for the description pane.
        """

        myBody = (
                self.myJob.get("rawDescription")
                or self.myJob.get("description")
                or ""
        )

        if "<" not in myBody:

            myBody = escape(myBody).replace("\n", "<br>")

        if not myBody.strip():

            myURL = self.myJob.get("url")

            myBody = (
                "<p><i>This board did not provide a description.</i></p>"
            )

            if myURL:

                myBody += (
                    f'<p><a href="{escape(myURL)}">'
                    "Read the full posting on the company site</a></p>"
                )

        myPalette = self.palette()

        myTextColour = myPalette.color(
            QtGui.QPalette.WindowText
        ).name()

        myLinkColour = myPalette.color(
            QtGui.QPalette.Link
        ).name()

        return f"""
        <html>
            <head>
                <style>
                    body {{
                        font-family: Arial, sans-serif;
                        font-size: 14px;
                        line-height: 1.5;
                        color: {myTextColour};
                    }}
                    h1 {{ font-size: 24px; margin-bottom: 15px; }}
                    h2 {{ font-size: 20px; margin-top: 25px; margin-bottom: 10px; }}
                    h3 {{ font-size: 17px; margin-top: 20px; margin-bottom: 8px; }}
                    p  {{ margin-bottom: 12px; }}
                    ul, ol {{ margin-top: 5px; margin-bottom: 15px; }}
                    li {{ margin-bottom: 6px; }}
                    a  {{ color: {myLinkColour}; text-decoration: underline; }}
                    img {{ max-width: 100%; }}
                </style>
            </head>
            <body>{myBody}</body>
        </html>
        """

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #

    def openApplication(self):
        """Open the posting in the system browser."""

        myURL = self.myJob.get("url")

        if myURL:

            QtGui.QDesktopServices.openUrl(
                QtCore.QUrl(myURL)
            )

    def copyLink(self):
        """Copy the posting URL to the clipboard."""

        myURL = self.myJob.get("url")

        if not myURL:
            return

        QtWidgets.QApplication.clipboard().setText(myURL)

        self.myCopyButton.setText("Copied")

        QtCore.QTimer.singleShot(
            1500,
            lambda: self.myCopyButton.setText("Copy Link"),
        )

    def viewOnMap(self):
        """Ask the main window to focus this job's city on the map."""

        myCityKey = (
                self.myJob.get("cityKey")
                or myDatabase.cityKey(self.myJob.get("location"))
        )

        if myCityKey:

            self.mapRequested.emit(myCityKey)