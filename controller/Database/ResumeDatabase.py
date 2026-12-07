"""Resume storage. Shares the single database file used by Database.py."""

from datetime import datetime

from controller.Database.Database import getDatabaseConnection
from model.Constants import (
    CREATE_RESUME_ANALYSIS_TABLE,
    CREATE_RESUME_INDEXES,
    CREATE_RESUMES_TABLE,
)


def initResumeDatabase():
    """
    Create the resume tables and indexes if they do not exist.
    """

    with getDatabaseConnection() as myConnection:

        myConnection.execute(CREATE_RESUMES_TABLE)
        myConnection.execute(CREATE_RESUME_ANALYSIS_TABLE)

        for myStatement in CREATE_RESUME_INDEXES:

            myConnection.execute(myStatement)


def saveResume(
        theFilename,
        theFilepath,
        theExtractedText,
):
    """
    Store a resume, replacing any previous upload of the same file.

    Re-uploading the same path used to insert a duplicate row on every
    upload, which made the resume list grow without bound.

    Args:
        theFilename: Display name.
        theFilepath: Absolute path on disk.
        theExtractedText: Text extracted from the file.

    Returns:
        Row identifier of the stored resume.
    """

    myPath = str(theFilepath)

    with getDatabaseConnection() as myConnection:

        myExisting = myConnection.execute(
            "SELECT id FROM resumes WHERE filepath = ?",
            (
                myPath,
            ),
        ).fetchone()

        if myExisting is not None:

            myConnection.execute(
                """
                UPDATE resumes
                SET filename = ?, extracted_text = ?, upload_date = ?
                WHERE id = ?
                """,
                (
                    theFilename,
                    theExtractedText,
                    datetime.now().isoformat(),
                    myExisting["id"],
                ),
            )

            return myExisting["id"]

        myCursor = myConnection.execute(
            """
            INSERT INTO resumes
                (filename, filepath, extracted_text, upload_date)
            VALUES (?, ?, ?, ?)
            """,
            (
                theFilename,
                myPath,
                theExtractedText,
                datetime.now().isoformat(),
            ),
        )

        return myCursor.lastrowid


def saveAnalysis(
        theResumeID,
        theSummary,
        theSkills,
        theMissingKeywords="",
        theScore=0,
):
    """
    Store the analysis for a resume, replacing any previous analysis.

    Args:
        theResumeID: Resume identifier.
        theSummary: Rendered analysis text.
        theSkills: Comma separated skills.
        theMissingKeywords: Comma separated missing keywords.
        theScore: Analysis score.
    """

    with getDatabaseConnection() as myConnection:

        myConnection.execute(
            "DELETE FROM resume_analysis WHERE resume_id = ?",
            (
                int(theResumeID),
            ),
        )

        myConnection.execute(
            """
            INSERT INTO resume_analysis
                (resume_id, summary, skills, missing_keywords, score)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                int(theResumeID),
                theSummary,
                theSkills,
                theMissingKeywords,
                theScore,
            ),
        )


def getLatestResume():
    """
    Return the most recently uploaded resume.

    Returns:
        Resume row, or None.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            "SELECT * FROM resumes ORDER BY upload_date DESC, id DESC LIMIT 1"
        ).fetchone()


def getResumes():
    """
    Return every stored resume, newest first.

    Returns:
        List of resume rows.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            "SELECT * FROM resumes ORDER BY upload_date DESC, id DESC"
        ).fetchall()


def getResumeAnalysis(theResumeID):
    """
    Return the stored analysis for a resume.

    Args:
        theResumeID: Resume identifier.

    Returns:
        Analysis row, or None.
    """

    with getDatabaseConnection() as myConnection:

        return myConnection.execute(
            """
            SELECT * FROM resume_analysis
            WHERE resume_id = ?
            ORDER BY id DESC
                LIMIT 1
            """,
            (
                int(theResumeID),
            ),
        ).fetchone()


def deleteResume(theResumeID):
    """
    Delete a resume and its analysis.

    Args:
        theResumeID: Resume identifier.
    """

    with getDatabaseConnection() as myConnection:

        myConnection.execute(
            "DELETE FROM resumes WHERE id = ?",
            (
                int(theResumeID),
            ),
        )