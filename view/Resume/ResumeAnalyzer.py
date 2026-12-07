"""
Pulls contact details, sections, skills and work history out of resume text.

Everything is derived from one pass over the cleaned lines, and the compiled
regular expressions are module-level so repeated analysis does not recompile
them.
"""

import re

from model.Constants import (
    DATE_PATTERN,
    EMAIL_PATTERN,
    JOB_TITLE_HINTS,
    PHONE_PATTERN,
    SECTION_NAMES,
    SKILL_SPLIT_PATTERN,
)
from view.Resume.ResumeJob import ResumeJob

EMAIL_REGEX = re.compile(EMAIL_PATTERN)
PHONE_REGEX = re.compile(PHONE_PATTERN, re.VERBOSE)
DATE_REGEX = re.compile(DATE_PATTERN, re.VERBOSE | re.IGNORECASE)
SKILL_SPLIT_REGEX = re.compile(SKILL_SPLIT_PATTERN)
HEADING_CLEAN_REGEX = re.compile(r"[^a-z0-9 ]")
BULLET_REGEX = re.compile(r"^[\s\-\u2022\u00b7\u25cf\u25aa*]+")
# Detecting a bullet needs a real marker; BULLET_REGEX also matches plain
# indentation, which would misread an indented header as a bullet.
BULLET_LINE_REGEX = re.compile(r"^\s*[\-\u2022\u00b7\u25cf\u25aa*]\s")
WORD_REGEX = re.compile(r"[A-Za-z]+")
URL_REGEX = re.compile(
    r"(?:https?://|www\.)[^\s,;]+"
    r"|(?:linkedin\.com|github\.com)/[^\s,;]+",
    re.IGNORECASE,
)


class ResumeAnalyzer:

    def __init__(self, theResume):
        """
        Analyze resume text.

        Args:
            theResume: Raw text extracted from a resume file.
        """

        self.myResume = theResume or ""
        self.myName = ""
        self.myEmail = ""
        self.myPhone = ""
        self.myLinks = []
        self.mySkills = []
        self.mySections = {}
        self.myHeadingLookup = {}
        self.myExperience = []

        self.createHeadingLookup()
        self.analyze()

    # ------------------------------------------------------------------ #
    # Pipeline
    # ------------------------------------------------------------------ #

    def analyze(self):
        """Run every extraction step in order."""

        self.cleanResume()
        self.extractContactInfo()
        self.splitIntoSections()

        self.myExperience = self.parseExperience(
            self.getSection("experience")
            or self.getSection("projects")
        )

        self.mySkills = self.parseSkills(
            self.getSection("skills")
        )

        self.extractName()

    def createHeadingLookup(self):
        """Build the normalised heading to section-name lookup."""

        for mySection, myHeadings in SECTION_NAMES.items():

            for myHeading in myHeadings:

                self.myHeadingLookup[
                    self.normalizeHeading(myHeading)
                ] = mySection

    def cleanResume(self):
        """Normalise the characters resume exports tend to produce."""

        myReplacements = {
            "\r\n": "\n",
            "\r": "\n",
            "\t": " ",
            "&nbsp;": " ",
            "\u00a0": " ",
            "\ufb01": "fi",
            "\ufb02": "fl",
        }

        for myOld, myNew in myReplacements.items():

            self.myResume = self.myResume.replace(myOld, myNew)

    # ------------------------------------------------------------------ #
    # Contact details
    # ------------------------------------------------------------------ #

    def extractContactInfo(self):
        """Find the email address, phone number and profile links."""

        myEmail = EMAIL_REGEX.search(self.myResume)

        if myEmail:

            self.myEmail = myEmail.group().strip(".,;")

        myPhone = PHONE_REGEX.search(self.myResume)

        if myPhone:

            self.myPhone = " ".join(myPhone.group().split())

        mySeen = set()

        for myMatch in URL_REGEX.finditer(self.myResume):

            myLink = myMatch.group().rstrip(".,;)")

            if myLink.lower() in mySeen:
                continue

            mySeen.add(myLink.lower())

            self.myLinks.append(myLink)

    def extractName(self):
        """
        Guess the candidate's name from the top of the document.

        The first non-empty line of a resume is the name in nearly every
        template, as long as it is not a contact line.
        """

        for myLine in self.getSection("header")[:3]:

            if (
                    EMAIL_REGEX.search(myLine)
                    or PHONE_REGEX.search(myLine)
                    or URL_REGEX.search(myLine)
            ):
                continue

            myWords = myLine.split()

            if 1 < len(myWords) <= 5 and not DATE_REGEX.search(myLine):

                self.myName = myLine

                return

    # ------------------------------------------------------------------ #
    # Sections
    # ------------------------------------------------------------------ #

    def splitIntoSections(self):
        """Group the lines under the headings that precede them."""

        myLines = [
            myLine.strip()
            for myLine in self.myResume.split("\n")
            if myLine.strip()
        ]

        myCurrentSection = "header"

        self.mySections = {
            myCurrentSection: []
        }

        for myLine in myLines:

            mySection = self.matchHeading(myLine)

            if mySection is not None:

                myCurrentSection = mySection

                self.mySections.setdefault(
                    myCurrentSection,
                    [],
                )

                continue

            self.mySections.setdefault(
                myCurrentSection,
                [],
            ).append(myLine)

    def matchHeading(self, theLine):
        """
        Return the section a line introduces, if any.

        Handles decorated headings such as "EXPERIENCE" followed by a rule of
        dashes, and "Skills:" with a trailing colon.

        Args:
            theLine: Raw line.

        Returns:
            Section name, or None.
        """

        myNormalized = self.normalizeHeading(theLine)

        if not myNormalized:
            return None

        # A heading is short; a sentence that happens to start with
        # "Experience" is not one.
        if len(myNormalized.split()) > 4:
            return None

        return self.myHeadingLookup.get(myNormalized)

    def normalizeHeading(self, theLine):
        """
        Reduce a line to a comparable heading key.

        Args:
            theLine: Raw line.

        Returns:
            Lowercase alphanumeric heading.
        """

        myLine = HEADING_CLEAN_REGEX.sub(
            " ",
            theLine.lower(),
        )

        return " ".join(myLine.split())

    def getSection(self, theSection):
        """
        Return the lines belonging to a section.

        Args:
            theSection: Section name.

        Returns:
            List of lines.
        """

        return self.mySections.get(theSection, [])

    def getSections(self):
        """Return every parsed section."""

        return self.mySections

    # ------------------------------------------------------------------ #
    # Experience
    # ------------------------------------------------------------------ #

    def findDate(self, theLine):
        """
        Return the date range match in a line, if present.

        Args:
            theLine: Line to inspect.

        Returns:
            Match object, or None.
        """

        return DATE_REGEX.search(theLine)

    def isDateOnlyLine(self, theLine):
        """
        Return whether a line carries the dates of the position above it.

        A line qualifies when the date range is all it holds, apart from a
        trailing location. "Engineer, Acme  Jun 2015 - Dec 2017" is a header
        and "Grew revenue 2019 - 2020 by 40%" is prose, so neither qualifies.

        Args:
            theLine: Line to inspect.

        Returns:
            True when the line is only a date range.
        """

        myLine = (theLine or "").strip()

        if not myLine or BULLET_LINE_REGEX.match(theLine or ""):
            return False

        myDate = self.findDate(myLine)

        if myDate is None:
            return False

        if myLine[:myDate.start()].strip(" ,|-\u2013"):
            return False

        return self.looksLikePlace(myLine[myDate.end():])

    def splitDateRange(self, theLine):
        """
        Split a line into its start and end dates.

        Args:
            theLine: Line containing a date range.

        Returns:
            Tuple of start and end date text.
        """

        myMatch = self.findDate(theLine)

        if myMatch:

            return (
                myMatch.group("start").strip(),
                myMatch.group("end").strip(),
            )

        myParts = re.split(
            r"\s*[-\u2013]\s*",
            theLine.strip(),
            maxsplit=1,
        )

        if len(myParts) == 2:

            return myParts[0].strip(), myParts[1].strip()

        return theLine.strip(), ""

    def splitTitle(self, theLine):
        """
        Split a job header into company and title.

        Args:
            theLine: Header line.

        Returns:
            Tuple of company and title.
        """

        myLine = theLine.strip()

        for mySeparator in (",", "|", " - ", "\u2013", " at "):

            if mySeparator not in myLine:
                continue

            myParts = myLine.split(mySeparator, 1)

            myFirst = myParts[0].strip()
            mySecond = myParts[1].strip()

            if not myFirst or not mySecond:
                continue

            # Resumes write both "Acme Corp | Engineer" and
            # "Engineer | Acme Corp", so the side that reads like a role
            # decides the order rather than the separator itself.
            myFirstIsTitle = self.looksLikeTitle(myFirst)
            mySecondIsTitle = self.looksLikeTitle(mySecond)

            if myFirstIsTitle and not mySecondIsTitle:

                return mySecond, myFirst

            if mySecondIsTitle and not myFirstIsTitle:

                return myFirst, mySecond

            # " at " is unambiguous even when neither half is recognised.
            if mySeparator == " at ":

                return mySecond, myFirst

            return myFirst, mySecond

        return "", myLine

    @staticmethod
    def looksLikeTitle(theText):
        """
        Return whether a header fragment reads like a job title.

        Args:
            theText: One half of a split header line.

        Returns:
            True when the fragment contains a recognised role word.
        """

        return any(
            myWord.lower() in JOB_TITLE_HINTS
            for myWord in WORD_REGEX.findall(theText or "")
        )

    @staticmethod
    def looksLikePlace(theText):
        """
        Return whether trailing header text is a location rather than prose.

        Header lines often end with "Jun 2019 - Aug 2021, Seattle, WA", so a
        short capitalised tail is allowed after the dates while a sentence
        fragment such as "by 40%" is not.

        Args:
            theText: Text following the date range.

        Returns:
            True when the text can be ignored as a location.
        """

        myText = (theText or "").strip(" .,;:|/()-\u2013\u2014")

        if not myText:
            return True

        if any(myCharacter.isdigit() for myCharacter in myText):
            return False

        myWords = myText.replace(",", " ").split()

        if not myWords or len(myWords) > 4:
            return False

        return all(
            myWord[0].isupper()
            for myWord in myWords
        )

    def isJobHeader(self, theLines, theIndex):
        """
        Return whether a line introduces a new position.

        Args:
            theLines: Every line in the experience section.
            theIndex: Index of the line being tested.

        Returns:
            True when the line looks like a job header.
        """

        myLine = theLines[theIndex].strip()

        if not myLine or BULLET_LINE_REGEX.match(theLines[theIndex]):
            return False

        if self.findDate(myLine):
            return False

        # A header is usually followed by a line holding only its dates. The
        # next line carrying a date somewhere in it is not enough: it may be
        # the next position's own header.
        if (
                theIndex + 1 < len(theLines)
                and self.isDateOnlyLine(theLines[theIndex + 1])
        ):
            return True

        myWords = myLine.split()

        if not myWords or len(myWords) > 8:
            return False

        if myLine.endswith((".", ";")):
            return False

        myCapitalWords = sum(
            1
            for myWord in myWords
            if myWord and myWord[0].isupper()
        )

        return myCapitalWords >= len(myWords) * 0.5

    def parseExperience(self, theExperience):
        """
        Parse the experience section into positions.

        Args:
            theExperience: Lines from the experience section.

        Returns:
            List of ResumeJob objects.
        """

        myJobs = []
        myCurrentJob = None

        for myIndex, myRawLine in enumerate(theExperience):

            myLine = myRawLine.strip()

            if not myLine:
                continue

            myDate = self.findDate(myLine)

            # A header and its dates often share one line. The dates have to
            # close that line, otherwise a bullet like "Grew revenue 2019 -
            # 2020 by 40%" would start a new position.
            if (
                    myDate
                    and myDate.start() > 0
                    and not BULLET_LINE_REGEX.match(myRawLine)
                    and self.looksLikePlace(myLine[myDate.end():])
            ):

                myRemainder = myLine[:myDate.start()].strip(" ,|-\u2013")

                if myRemainder and self.isJobHeader([myRemainder], 0):

                    if myCurrentJob:
                        myJobs.append(myCurrentJob)

                    myCompany, myTitle = self.splitTitle(myRemainder)

                    myCurrentJob = ResumeJob(
                        company=myCompany,
                        title=myTitle,
                        startDate=myDate.group("start").strip(),
                        endDate=myDate.group("end").strip(),
                    )

                    continue

            # A line holding nothing but the date range belongs to the job
            # above it. Anything else keeps its text and stays in the
            # description.
            if myDate and self.isDateOnlyLine(myRawLine):

                if myCurrentJob:

                    myCurrentJob.myStartDate = myDate.group("start").strip()
                    myCurrentJob.myEndDate = myDate.group("end").strip()

                continue

            if self.isJobHeader(theExperience, myIndex):

                if myCurrentJob:
                    myJobs.append(myCurrentJob)

                myCompany, myTitle = self.splitTitle(myLine)

                myCurrentJob = ResumeJob(
                    company=myCompany,
                    title=myTitle,
                )

            elif myCurrentJob:

                myCurrentJob.myDescription.append(
                    BULLET_REGEX.sub("", myLine).strip()
                )

        if myCurrentJob:
            myJobs.append(myCurrentJob)

        return myJobs

    # ------------------------------------------------------------------ #
    # Skills
    # ------------------------------------------------------------------ #

    def parseSkills(self, theSkills):
        """
        Split the skills section into individual skills.

        Args:
            theSkills: Lines from the skills section.

        Returns:
            Ordered list of unique skills.
        """

        mySeen = set()
        myUnique = []

        for myLine in theSkills:

            myLine = BULLET_REGEX.sub("", myLine)

            # "Languages: Python, Java" -- the label is not a skill.
            if ":" in myLine:

                myLabel, myRest = myLine.split(":", 1)

                if len(myLabel.split()) <= 4 and myRest.strip():

                    myLine = myRest

            for myPiece in SKILL_SPLIT_REGEX.split(myLine):

                mySkill = myPiece.strip(" .\u2022-")

                if not mySkill or len(mySkill) > 60:
                    continue

                myKey = mySkill.lower()

                if myKey in mySeen:
                    continue

                mySeen.add(myKey)

                myUnique.append(mySkill)

        return myUnique

    # ------------------------------------------------------------------ #
    # Accessors
    # ------------------------------------------------------------------ #

    def getName(self):
        """Return the candidate's name, if one was found."""

        return self.myName

    def getEmail(self):
        """Return the email address."""

        return self.myEmail

    def getPhone(self):
        """Return the phone number."""

        return self.myPhone

    def getLinks(self):
        """Return any profile links."""

        return self.myLinks

    def getSkills(self):
        """Return the parsed skills."""

        return self.mySkills

    def getExperience(self):
        """Return the parsed positions as ResumeJob objects."""

        return self.myExperience

    def getExperienceDictionaries(self):
        """Return the parsed positions as dictionaries."""

        return [
            myJob.toDictionary()
            for myJob in self.myExperience
        ]

    def getKeywords(self):
        """
        Return lowercase terms describing the candidate.

        Suitable for matching a resume against a job description.

        Returns:
            Set of keywords.
        """

        myKeywords = {
            mySkill.lower()
            for mySkill in self.mySkills
        }

        for myJob in self.myExperience:

            if myJob.getTitle():

                myKeywords.add(
                    myJob.getTitle().lower()
                )

        return myKeywords

    def getAnalysisText(self):
        """
        Render the analysis as displayable text.

        Returns:
            Multi-line analysis summary.
        """

        myLines = []

        if self.myName:
            myLines.append(f"Name: {self.myName}")

        myLines.extend(
            [
                f"Email: {self.myEmail or 'N/A'}",
                f"Phone: {self.myPhone or 'N/A'}",
            ]
        )

        if self.myLinks:

            myLines.append(
                f"Links: {', '.join(self.myLinks[:4])}"
            )

        myLines.extend(["", "Skills:"])

        if self.mySkills:

            myLines.extend(
                f"- {mySkill}"
                for mySkill in self.mySkills
            )

        else:

            myLines.append(
                "- None found (no recognised skills heading)"
            )

        myLines.extend(["", "Experience:"])

        if self.myExperience:

            for myJob in self.myExperience:

                myHeader = " | ".join(
                    myPart
                    for myPart in (
                        myJob.getCompany(),
                        myJob.getTitle(),
                        myJob.getDateRange(),
                    )
                    if myPart
                )

                myLines.append(f"- {myHeader}")

                myLines.extend(
                    f"  \u2022 {myDescription}"
                    for myDescription in myJob.getDescription()
                )

                myLines.append("")

        else:

            myLines.append(
                "- None found (no recognised experience heading)"
            )

        return "\n".join(myLines).rstrip()


if __name__ == "__main__":

    temp = """Ivy Haddington
Tampa, FL | 813-555-0129 | ihaddington@email.com

Summary

Flexible, active Parking Attendant with 3+ years of experience parking cars in designated areas, helping to unload items, and returning cars to customers.

Education

Coral Springs University
Hospitality/Customer Service Management

Experience

Cloud Clearwater, Parking Attendant
Jul '19 - Current
Completed general valet and attendant duties such as greeting guests and opening doors
Retrieved parking tickets from guests before parking and retrieving their vehicles
Retained an accurate, logistical image of the parking area to effectively fit and park vehicles
Processed payments from guests who intended to use the garage service

River Tech, Valet
Aug '15 - Jul '19
Corresponded with a local tow service to appropriately handle illegal parking
Issued permits and tags for customers to display in their windshields to signify permitted parking
Regularly checked parked and incoming vehicles for any damage

Certifications

ServSafe

Skills

Sales
Cashier
"""

    analyzer = ResumeAnalyzer(temp)

    print(analyzer.getAnalysisText())