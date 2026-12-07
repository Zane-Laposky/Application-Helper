"""
Text extraction for the resume formats the application accepts.

Every reader raises ResumeParseError with a message worth showing to a
person, instead of letting a library exception escape into the UI.
"""

from pathlib import Path

MAX_FILE_BYTES = 25 * 1024 * 1024


class ResumeParseError(Exception):
    """Raised when a resume cannot be read."""


class ResumeParser:

    def __init__(self, theFilePath):
        """
        Read a resume from disk.

        Args:
            theFilePath: Path to the resume.

        Raises:
            ResumeParseError: When the file cannot be read.
        """

        self.myFilePath = Path(theFilePath)

        if not self.myFilePath.exists():

            raise ResumeParseError(
                f"That file no longer exists:\n{self.myFilePath}"
            )

        if self.myFilePath.stat().st_size > MAX_FILE_BYTES:

            raise ResumeParseError(
                "That file is unusually large for a resume "
                f"({self.myFilePath.stat().st_size / 1_000_000:.1f} MB)."
            )

        myExtension = self.myFilePath.suffix.lower()

        myReaders = {
            ".pdf": self.readPdf,
            ".docx": self.readDocx,
            ".odt": self.readOdt,
            ".rtf": self.readRtf,
            ".txt": self.readText,
            ".md": self.readText,
            "": self.readText,
        }

        myReader = myReaders.get(myExtension)

        if myReader is None:

            raise ResumeParseError(
                f"Unsupported file type: {myExtension}\n\n"
                "Supported formats are PDF, DOCX, ODT, RTF and plain text. "
                "Older .doc files need to be saved as .docx first."
            )

        self.myResume = myReader(self.myFilePath)

        if not self.myResume.strip():

            raise ResumeParseError(
                "No text could be read from that file.\n\n"
                "If it is a scanned document, the pages are images rather "
                "than text and would need to be run through OCR first."
            )

    def getResume(self):
        """Return the extracted resume text."""

        return self.myResume

    # ------------------------------------------------------------------ #
    # Readers
    # ------------------------------------------------------------------ #

    @staticmethod
    def readText(theFilePath):
        """
        Read a plain text resume, falling back when it is not UTF-8.

        Args:
            theFilePath: Path to the file.

        Returns:
            File contents.
        """

        myData = theFilePath.read_bytes()

        for myEncoding in ("utf-8", "utf-16", "cp1252", "latin-1"):

            try:

                return myData.decode(myEncoding)

            except UnicodeDecodeError:
                continue

        return myData.decode("utf-8", errors="ignore")

    @staticmethod
    def readRtf(theFilePath):
        """
        Read an RTF resume.

        Args:
            theFilePath: Path to the file.

        Returns:
            Extracted text.
        """

        try:
            from striprtf.striprtf import rtf_to_text

        except ImportError as myError:

            raise ResumeParseError(
                "Reading RTF files needs the striprtf package:\n\n"
                "    pip install striprtf"
            ) from myError

        return rtf_to_text(
            ResumeParser.readText(theFilePath)
        )

    @staticmethod
    def readDocx(theFilePath):
        """
        Read a Word resume, including any text inside tables.

        Many resume templates lay the whole document out in a table, which
        the previous paragraph-only reader skipped entirely.

        Args:
            theFilePath: Path to the file.

        Returns:
            Extracted text.
        """

        try:
            from docx import Document

        except ImportError as myError:

            raise ResumeParseError(
                "Reading Word files needs the python-docx package:\n\n"
                "    pip install python-docx"
            ) from myError

        try:
            myDocument = Document(str(theFilePath))

        except Exception as myError:

            raise ResumeParseError(
                f"That Word file could not be opened:\n{myError}"
            ) from myError

        myLines = [
            myParagraph.text
            for myParagraph in myDocument.paragraphs
        ]

        for myTable in myDocument.tables:

            for myRow in myTable.rows:

                myCells = [
                    myCell.text.strip()
                    for myCell in myRow.cells
                ]

                # Merged cells repeat their text across the row.
                myUnique = []

                for myCell in myCells:

                    if myCell and myCell not in myUnique:

                        myUnique.append(myCell)

                if myUnique:

                    myLines.append(" ".join(myUnique))

        return "\n".join(myLines)

    @staticmethod
    def readPdf(theFilePath):
        """
        Read a PDF resume.

        Args:
            theFilePath: Path to the file.

        Returns:
            Extracted text.
        """

        try:
            import fitz

        except ImportError as myError:

            raise ResumeParseError(
                "Reading PDF files needs the PyMuPDF package:\n\n"
                "    pip install PyMuPDF"
            ) from myError

        try:

            with fitz.open(str(theFilePath)) as myDocument:

                if myDocument.needs_pass:

                    raise ResumeParseError(
                        "That PDF is password protected."
                    )

                return "\n".join(
                    myPage.get_text()
                    for myPage in myDocument
                )

        except ResumeParseError:
            raise

        except Exception as myError:

            raise ResumeParseError(
                f"That PDF could not be read:\n{myError}"
            ) from myError

    @staticmethod
    def readOdt(theFilePath):
        """
        Read an OpenDocument resume.

        Walks the text nodes rather than reading only each paragraph's first
        child, so formatting runs (bold words, links, styled spans) are no
        longer dropped mid-sentence.

        Args:
            theFilePath: Path to the file.

        Returns:
            Extracted text.
        """

        try:
            from odf import teletype, text
            from odf.opendocument import load

        except ImportError as myError:

            raise ResumeParseError(
                "Reading ODT files needs the odfpy package:\n\n"
                "    pip install odfpy"
            ) from myError

        try:
            myDocument = load(str(theFilePath))

        except Exception as myError:

            raise ResumeParseError(
                f"That ODT file could not be opened:\n{myError}"
            ) from myError

        myLines = []

        myParagraphTags = {
            text.P().qname,
            text.H().qname,
        }

        def walk(theNode):
            """Emit one line per paragraph or heading, in document order."""

            for myChild in getattr(theNode, "childNodes", []):

                if getattr(myChild, "qname", None) in myParagraphTags:

                    myLines.append(
                        teletype.extractText(myChild)
                    )

                else:

                    walk(myChild)

        walk(myDocument.text)

        return "\n".join(myLines)