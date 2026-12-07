"""
Keyword scoring for job postings.

Weights are normalised to sum to 1.0, so callers can pass raw importance
numbers (e.g. [3, 1, 1]) instead of hand-computing fractions.

When no weights are configured every keyword counts equally, which means
scoring works as soon as KEYWORDS is populated rather than silently doing
nothing until setValues() is called.
"""

from model.Constants import KEYWORDS
from model.JobData import JobData

KEYWORD_VALUES = None


def getWeights():
    """
    Return the active weights, defaulting to equal importance.

    Returns:
        List of weights, or None when there are no keywords to score.
    """

    myKeywords = [
        myKeyword
        for myKeyword in KEYWORDS
        if myKeyword and myKeyword.strip()
    ]

    if not myKeywords:
        return None

    if (
            KEYWORD_VALUES
            and len(KEYWORD_VALUES) == len(KEYWORDS)
    ):
        return KEYWORD_VALUES

    myWeight = 1.0 / len(KEYWORDS)

    return [myWeight] * len(KEYWORDS)


def setValues(theValues):
    """
    Set the per-keyword weights. Returns True when accepted.

    The list must be the same length as KEYWORDS and must not sum to zero.

    Args:
        theValues: Raw importance values.

    Returns:
        True when the weights were accepted.
    """

    global KEYWORD_VALUES

    if not theValues:
        print("Ranker: no weights supplied.")
        return False

    if len(theValues) != len(KEYWORDS):

        print(
            f"Ranker: expected {len(KEYWORDS)} weights, "
            f"got {len(theValues)}."
        )

        return False

    myTotal = float(sum(theValues))

    if myTotal <= 0:
        print("Ranker: weights must sum to a positive number.")
        return False

    KEYWORD_VALUES = [
        float(myValue) / myTotal
        for myValue in theValues
    ]

    return True


def clearValues():
    """Reset to equal weighting."""

    global KEYWORD_VALUES

    KEYWORD_VALUES = None


def returnRank(theJob):
    """
    Score a posting from 0.0 to 1.0 based on keyword hits in its title.

    Args:
        theJob: JobData object or job dictionary.

    Returns:
        Score, or -1.0 when there is nothing to score against.
    """

    myWeights = getWeights()

    if not myWeights:
        return -1.0

    myTitle = (
        theJob.myJobTitle
        if isinstance(theJob, JobData)
        else theJob.get("title", "")
    )

    myTitle = str(myTitle or "").lower()

    if not myTitle:
        return 0.0

    myScore = 0.0

    for myKeyword, myWeight in zip(KEYWORDS, myWeights):

        if myKeyword and myKeyword.lower() in myTitle:

            myScore += myWeight

    return round(myScore, 4)


def scoreJobs(theJobs):
    """
    Apply returnRank to a list of JobData in place and return it.

    Args:
        theJobs: Jobs to score.

    Returns:
        The same list, scored.
    """

    if getWeights() is None:
        return theJobs

    for myJob in theJobs:

        myScore = returnRank(myJob)

        if myScore >= 0:

            myJob.myScore = myScore

    return theJobs


def rankJobs(theJobs):
    """
    Sort jobs by score and assign a 1-based rank.

    Args:
        theJobs: Jobs to rank.

    Returns:
        Jobs sorted best-first.
    """

    myJobs = sorted(
        theJobs,
        key=lambda myJob: myJob.myScore,
        reverse=True,
    )

    for myIndex, myJob in enumerate(myJobs, start=1):

        myJob.myRank = myIndex

    return myJobs