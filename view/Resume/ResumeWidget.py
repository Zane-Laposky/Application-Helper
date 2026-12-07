"""
Resume upload, preview and analysis.

Changes worth knowing about:
  * A file that cannot be read now reports why instead of raising out of the
    click handler and taking the window with it.
  * The most recent resume is restored on startup, so the page is not empty
    every time the application opens.
  * PDF pages are rendered once and rescaled on a timer, so dragging the
    window edge no longer re-renders on every resize event.
  * The PyMuPDF document is closed rather than left open on the file.
"""

import os
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

import controller.Database.ResumeDatabase as ResumeDatabase

from model.Constants import RESUME_FILE_FILTER
from view.Resume.ResumeAnalyzer import ResumeAnalyzer
from view.Resume.ResumeParser import ResumeParseError, ResumeParser

RENDER_SCALE = 2.0
RESIZE_DEBOUNCE_MS = 120


class ResumeWidget(QtWidgets.QWidget):

    backRequested = QtCore.Signal()

    def __init__(self):
        super().__init__()

        self.currentResumeID = None
        self.currentAnalyzer = None
        self.pdfPixmaps = []
        self.myZoom = 1.0

        self.myResizeTimer = QtCore.QTimer(self)
        self.myResizeTimer.setSingleShot(True)
        self.myResizeTimer.setInterval(RESIZE_DEBOUNCE_MS)
        self.myResizeTimer.timeout.connect(self.updateResumeSize)

        self.setupUI()

        # Restoring happens after the first event loop turn so the window is
        # painted before any file work begins.
        QtCore.QTimer.singleShot(0, self.restoreLastResume)

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def setupUI(self):
        self.pages = QtWidgets.QStackedLayout(self)

        self.createUploadPage()
        self.createResumePage()

    def createUploadPage(self):
        myPage = QtWidgets.QWidget()

        myLayout = QtWidgets.QVBoxLayout(myPage)
        myLayout.setAlignment(QtCore.Qt.AlignCenter)
        myLayout.setSpacing(12)

        myTitle = QtWidgets.QLabel("Resume Manager")
        myTitle.setAlignment(QtCore.Qt.AlignCenter)
        myTitle.setStyleSheet(
            "QLabel { font-size: 24px; font-weight: bold; }"
        )

        myDescription = QtWidgets.QLabel(
            "Upload a resume to preview it and pull out your contact "
            "details, skills and work history.\n\n"
            "PDF, DOCX, ODT, RTF and plain text are supported."
        )
        myDescription.setAlignment(QtCore.Qt.AlignCenter)
        myDescription.setWordWrap(True)
        myDescription.setStyleSheet("QLabel { color: #666666; }")

        myUploadButton = QtWidgets.QPushButton("Upload Resume")
        myUploadButton.setFixedSize(200, 36)
        myUploadButton.setCursor(QtCore.Qt.PointingHandCursor)

        myBackButton = QtWidgets.QPushButton("Back")
        myBackButton.setFixedSize(200, 30)

        myLayout.addWidget(myTitle)
        myLayout.addWidget(myDescription)
        myLayout.addSpacing(10)
        myLayout.addWidget(myUploadButton, 0, QtCore.Qt.AlignCenter)
        myLayout.addWidget(myBackButton, 0, QtCore.Qt.AlignCenter)

        myUploadButton.clicked.connect(self.uploadResume)
        myBackButton.clicked.connect(self.backRequested.emit)

        self.pages.addWidget(myPage)

    def createResumePage(self):
        myPage = QtWidgets.QWidget()

        myLayout = QtWidgets.QVBoxLayout(myPage)
        myLayout.setContentsMargins(10, 10, 10, 10)
        myLayout.setSpacing(6)

        myTopBar = QtWidgets.QHBoxLayout()

        myBackButton = QtWidgets.QPushButton("  Back")
        myBackButton.setFixedSize(100, 28)

        myUploadButton = QtWidgets.QPushButton("Upload Different Resume")
        myUploadButton.setFixedHeight(28)

        self.myFileLabel = QtWidgets.QLabel()
        self.myFileLabel.setStyleSheet(
            "QLabel { color: #666666; font-size: 12px; }"
        )

        myZoomOutButton = QtWidgets.QPushButton("-")
        myZoomOutButton.setFixedSize(28, 28)
        myZoomOutButton.setToolTip("Zoom out")

        myZoomInButton = QtWidgets.QPushButton("+")
        myZoomInButton.setFixedSize(28, 28)
        myZoomInButton.setToolTip("Zoom in")

        myTopBar.addWidget(myBackButton)
        myTopBar.addWidget(myUploadButton)
        myTopBar.addWidget(self.myFileLabel, 1)
        myTopBar.addWidget(myZoomOutButton)
        myTopBar.addWidget(myZoomInButton)

        self.resumeScroll = QtWidgets.QScrollArea()
        self.resumeScroll.setWidgetResizable(True)

        self.resumeContainer = QtWidgets.QWidget()

        self.resumeLayout = QtWidgets.QHBoxLayout(self.resumeContainer)
        self.resumeLayout.setAlignment(QtCore.Qt.AlignLeft)

        self.resumeScroll.setWidget(self.resumeContainer)

        myAnalysisTitle = QtWidgets.QLabel("Resume Analysis")
        myAnalysisTitle.setStyleSheet(
            "font-size: 16px; font-weight: bold;"
        )

        self.analysisBox = QtWidgets.QTextEdit()
        self.analysisBox.setReadOnly(True)
        self.analysisBox.setLineWrapMode(QtWidgets.QTextEdit.WidgetWidth)
        self.analysisBox.setText("Analysis will appear here.")

        mySplitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        mySplitter.addWidget(self.resumeScroll)

        myAnalysisPane = QtWidgets.QWidget()
        myAnalysisLayout = QtWidgets.QVBoxLayout(myAnalysisPane)
        myAnalysisLayout.setContentsMargins(0, 0, 0, 0)
        myAnalysisLayout.addWidget(myAnalysisTitle)
        myAnalysisLayout.addWidget(self.analysisBox)

        mySplitter.addWidget(myAnalysisPane)
        mySplitter.setStretchFactor(0, 3)
        mySplitter.setStretchFactor(1, 1)

        myLayout.addLayout(myTopBar)
        myLayout.addWidget(mySplitter, 1)

        myUploadButton.clicked.connect(self.uploadResume)
        myBackButton.clicked.connect(self.backRequested.emit)
        myZoomInButton.clicked.connect(lambda: self.adjustZoom(1.25))
        myZoomOutButton.clicked.connect(lambda: self.adjustZoom(0.8))

        self.resumePage = myPage

        self.pages.addWidget(myPage)

    # ------------------------------------------------------------------ #
    # Loading
    # ------------------------------------------------------------------ #

    def restoreLastResume(self):
        """
        Re-open the most recently uploaded resume, if it is still on disk.
        """

        try:
            myResume = ResumeDatabase.getLatestResume()

        except Exception:
            return

        if myResume is None:
            return

        myPath = Path(myResume["filepath"])

        self.currentResumeID = myResume["id"]

        myAnalysis = ResumeDatabase.getResumeAnalysis(
            myResume["id"]
        )

        myText = (
            myAnalysis["summary"]
            if myAnalysis is not None
            else ""
        )

        if not myText:

            myText = ResumeAnalyzer(
                myResume["extracted_text"] or ""
            ).getAnalysisText()

        self.analysisBox.setText(myText)

        self.myFileLabel.setText(myResume["filename"])

        if (
                myPath.exists()
                and myPath.suffix.lower() == ".pdf"
        ):

            self.displayPDF(myPath)

        else:

            self.clearPreview()

            if not myPath.exists():

                self.myFileLabel.setText(
                    f"{myResume['filename']} (file has moved; "
                    f"preview unavailable)"
                )

        self.pages.setCurrentWidget(self.resumePage)

    def uploadResume(self):
        """
        Pick, parse, analyse and store a resume.
        """

        myFilePath, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select Resume",
            "",
            RESUME_FILE_FILTER,
        )

        if not myFilePath:
            return

        QtWidgets.QApplication.setOverrideCursor(
            QtCore.Qt.WaitCursor
        )

        try:

            myParser = ResumeParser(myFilePath)

            myResumeText = myParser.getResume()

            myAnalyzer = ResumeAnalyzer(myResumeText)

            self.currentAnalyzer = myAnalyzer

            self.currentResumeID = ResumeDatabase.saveResume(
                os.path.basename(myFilePath),
                myFilePath,
                myResumeText,
            )

            ResumeDatabase.saveAnalysis(
                self.currentResumeID,
                myAnalyzer.getAnalysisText(),
                ", ".join(myAnalyzer.getSkills()),
                "",
                0,
            )

            if myFilePath.lower().endswith(".pdf"):

                self.displayPDF(myFilePath)

            else:

                self.clearPreview()

                self.showTextPreview(myResumeText)

            self.myFileLabel.setText(
                os.path.basename(myFilePath)
            )

            self.analysisBox.setText(
                myAnalyzer.getAnalysisText()
            )

            self.pages.setCurrentWidget(self.resumePage)

        except ResumeParseError as myError:

            QtWidgets.QMessageBox.warning(
                self,
                "Could not read that resume",
                str(myError),
            )

        except Exception as myError:

            QtWidgets.QMessageBox.critical(
                self,
                "Could not read that resume",
                f"Something went wrong while reading that file:\n\n"
                f"{myError}",
            )

        finally:

            QtWidgets.QApplication.restoreOverrideCursor()

    # ------------------------------------------------------------------ #
    # Preview
    # ------------------------------------------------------------------ #

    def clearPreview(self):
        """Remove every page currently shown in the preview."""

        self.pdfPixmaps.clear()

        while self.resumeLayout.count():

            myItem = self.resumeLayout.takeAt(0)

            myWidget = myItem.widget()

            if myWidget:
                myWidget.deleteLater()

    def showTextPreview(self, theText):
        """
        Show plain text for formats that cannot be rendered as pages.

        Args:
            theText: Extracted resume text.
        """

        myPreview = QtWidgets.QTextEdit()
        myPreview.setReadOnly(True)
        myPreview.setPlainText(theText)
        myPreview.setMinimumWidth(500)

        self.resumeLayout.addWidget(myPreview)

    def displayPDF(self, theFilePath):
        """
        Render every page of a PDF into memory.

        Args:
            theFilePath: Path to the PDF.
        """

        try:
            import fitz

        except ImportError:

            self.clearPreview()

            self.showTextPreview(
                "Install PyMuPDF to preview PDF pages:\n\n"
                "    pip install PyMuPDF"
            )

            return

        self.clearPreview()

        try:

            # The context manager guarantees the file handle is released,
            # which matters on Windows where an open PDF cannot be replaced.
            with fitz.open(str(theFilePath)) as myDocument:

                myMatrix = fitz.Matrix(RENDER_SCALE, RENDER_SCALE)

                for myPageNumber in range(len(myDocument)):

                    myPage = myDocument.load_page(myPageNumber)

                    myPixel = myPage.get_pixmap(
                        matrix=myMatrix,
                        alpha=False,
                    )

                    myImage = QtGui.QImage(
                        myPixel.samples,
                        myPixel.width,
                        myPixel.height,
                        myPixel.stride,
                        QtGui.QImage.Format_RGB888,
                    ).copy()

                    self.pdfPixmaps.append(
                        QtGui.QPixmap.fromImage(myImage)
                    )

        except Exception as myError:

            self.showTextPreview(
                f"That PDF could not be rendered:\n\n{myError}"
            )

            return

        self.updateResumeSize()

    def adjustZoom(self, theFactor):
        """
        Scale the preview.

        Args:
            theFactor: Multiplier applied to the current zoom.
        """

        self.myZoom = min(
            3.0,
            max(0.4, self.myZoom * theFactor),
        )

        self.updateResumeSize()

    def updateResumeSize(self):
        """
        Rescale the rendered pages to the current viewport and zoom.
        """

        if not self.pdfPixmaps:
            return

        while self.resumeLayout.count():

            myItem = self.resumeLayout.takeAt(0)

            myWidget = myItem.widget()

            if myWidget:
                myWidget.deleteLater()

        myHeight = int(
            max(200, self.resumeScroll.height() - 20) * self.myZoom
        )

        myWidth = int(
            max(200, self.resumeScroll.width()) * self.myZoom
        )

        for myPixmap in self.pdfPixmaps:

            myScaled = myPixmap.scaled(
                QtCore.QSize(myWidth, myHeight),
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation,
            )

            myLabel = QtWidgets.QLabel()
            myLabel.setPixmap(myScaled)
            myLabel.setAlignment(QtCore.Qt.AlignCenter)

            self.resumeLayout.addWidget(myLabel)

        self.resumeLayout.addStretch()

    def resizeEvent(self, theEvent):
        """
        Rescale after the resize settles rather than on every event.
        """

        self.myResizeTimer.start()

        super().resizeEvent(theEvent)