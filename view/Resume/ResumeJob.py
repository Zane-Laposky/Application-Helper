"""One position parsed out of a resume."""

from dataclasses import dataclass, field


@dataclass
class ResumeJob:
    """
    A single role from the experience section.

    The original getters are kept so existing callers keep working, but the
    dataclass gives equality, a readable repr and keyword construction for
    free -- the analyzer used to hand back bare dictionaries instead.
    """

    myCompany: str = ""
    myTitle: str = ""
    myStartDate: str = ""
    myEndDate: str = ""
    myDescription: list = field(default_factory=list)

    def __init__(
            self,
            company="",
            title="",
            startDate="",
            endDate="",
            description=None,
    ):
        """
        Initialize a parsed position.

        Args:
            company: Employer name.
            title: Role title.
            startDate: Start date text.
            endDate: End date text.
            description: Bullet points for the role.
        """

        self.myCompany = company
        self.myTitle = title
        self.myStartDate = startDate
        self.myEndDate = endDate
        self.myDescription = list(description or [])

    def getCompany(self):
        """Return the employer name."""

        return self.myCompany

    def getTitle(self):
        """Return the role title."""

        return self.myTitle

    def getDates(self):
        """Return the start and end dates as a tuple."""

        return (
            self.myStartDate,
            self.myEndDate,
        )

    def getDateRange(self):
        """Return the dates as displayable text."""

        if not (self.myStartDate or self.myEndDate):
            return ""

        return " - ".join(
            myPart
            for myPart in (self.myStartDate, self.myEndDate)
            if myPart
        )

    def getDescription(self):
        """Return the role's bullet points."""

        return self.myDescription

    def toDictionary(self):
        """
        Return the role as a dictionary.

        Returns:
            Dictionary using the keys the previous parser produced.
        """

        return {
            "company": self.myCompany,
            "title": self.myTitle,
            "start": self.myStartDate,
            "end": self.myEndDate,
            "description": list(self.myDescription),
        }