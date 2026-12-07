"""
Application entry point.

Initializes persistent storage, creates the main application window and
background worker threads, then starts the Qt event loop.

The main window is displayed before scraper work begins so that network and
database operations performed by the workers never prevent the application
from appearing.
"""

import sys
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

import controller.Database.Database as myDatabase
import controller.Database.ResumeDatabase as myResumeDatabase

from controller.GeocoderThread import GeocoderThread
from controller.ScraperThread import ScraperThread
from model.Constants import APPLICATION_NAME
from view.MainWindow import MainWindow


class Application:
    """
    Main application controller.

    Responsible for creating the Qt application, initializing persistent
    storage, constructing the main window and configuring background workers.
    """

    def __init__(self):
        """
        Initialize the Application Helper application.
        """

        self.configureQt()

        self.myApplication = QtWidgets.QApplication(sys.argv)

        self.myApplication.setApplicationName(APPLICATION_NAME)
        self.myApplication.setOrganizationName(APPLICATION_NAME)

        # Qt swallows unhandled exceptions raised inside slots, which turns a
        # simple bug into a silent no-op. Reporting them makes the
        # application debuggable.
        sys.excepthook = self.handleException

        # ------------------------------------------------------------- #
        # Database initialization
        # ------------------------------------------------------------- #

        myDatabase.initDatabase()
        myResumeDatabase.initResumeDatabase()

        # ------------------------------------------------------------- #
        # Main window
        # ------------------------------------------------------------- #

        self.myWindow = MainWindow()

        # ------------------------------------------------------------- #
        # Background workers
        # ------------------------------------------------------------- #

        self.myScraperThread = ScraperThread()
        self.myWindow.setScraperThread(self.myScraperThread)

        self.myGeocoderThread = GeocoderThread()
        self.myWindow.setGeocoderThread(self.myGeocoderThread)

        self.myApplication.aboutToQuit.connect(self.shutdown)

    @staticmethod
    def configureQt():
        """
        Apply attributes that must be set before the QApplication exists.

        High-DPI pixmaps are always enabled in Qt 6, so only the scale-factor
        rounding policy is worth setting: it keeps the UI crisp on the 125%
        and 150% display scales Windows uses by default.
        """

        QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    def handleException(
            self,
            theType,
            theValue,
            theTraceback,
    ):
        """
        Report an unhandled exception instead of failing silently.

        Args:
            theType: Exception type.
            theValue: Exception instance.
            theTraceback: Traceback object.
        """

        myText = "".join(
            traceback.format_exception(
                theType,
                theValue,
                theTraceback,
            )
        )

        print(myText, file=sys.stderr)

        if QtWidgets.QApplication.instance() is None:
            return

        QtWidgets.QMessageBox.critical(
            None,
            APPLICATION_NAME,
            "Something went wrong:\n\n"
            f"{theValue}\n\n"
            "The application will keep running, but this is worth "
            "reporting.",
        )

    def startBackgroundTasks(self):
        """
        Start the initial background job refresh.

        The geocoder is intentionally not started here. Geocoding must occur
        after the scraper has finished so newly discovered job locations are
        available. MainWindow starts the geocoder from scraperFinished().
        """

        self.myWindow.startScraper()

    def shutdown(self):
        """
        Stop the workers and release this thread's database connection.
        """

        self.myWindow.stopWorkers()

        myDatabase.closeThreadConnection()

    def run(self):
        """
        Display the application and start the Qt event loop.

        Returns:
            Qt application exit code.
        """

        self.myWindow.show()

        # Allow Qt to display and initialize the window before starting the
        # potentially long-running scraper.
        QtCore.QTimer.singleShot(
            0,
            self.startBackgroundTasks,
        )

        return self.myApplication.exec()


if __name__ == "__main__":
    sys.exit(
        Application().run()
    )