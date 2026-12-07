# Application Helper

Application Helper is a desktop application designed to simplify and organize the job application process. It automatically collects job postings from multiple job platforms, stores them locally, helps users search and filter opportunities, and analyzes uploaded resumes to extract useful information.

The project is built with Python and uses a PySide6 desktop interface with SQLite for local data storage.

## Features

### Job Aggregation

* Collects job postings from multiple job platforms
* Supports Greenhouse and Lever job listings
* Concurrently retrieves job postings using `asyncio` and `aiohttp`
* Stores job listings in a local SQLite database
* Prevents duplicate job listings
* Searches jobs by:

    * Keywords
    * Location
    * Platform
    * Relevance score
* Opens job listings directly from the application

### Resume Management

* Upload resumes directly through the application
* Supports:

    * PDF
    * DOCX
    * TXT
    * RTF
    * ODT
* Displays PDF resumes directly inside the application
* Supports multi-page resume previews
* Automatically scales resume pages with the application window
* Displays multiple resume pages side-by-side
* Stores uploaded resume information in SQLite

### Resume Analysis

The resume analyzer extracts and organizes information from uploaded resumes.

Currently supported:

* Email extraction
* Phone number extraction
* Resume section detection
* Skills extraction
* Work experience extraction
* Company extraction
* Job title extraction
* Employment date extraction
* Job description/bullet extraction

Example:

```text
Cloud Clearwater, Parking Attendant
Jul '19 - Current
Completed general valet and attendant duties...
Retrieved parking tickets from guests...
```

is converted into structured data:

```python
{
    "company": "Cloud Clearwater",
    "title": "Parking Attendant",
    "start": "Jul '19",
    "end": "Current",
    "description": [
        "Completed general valet and attendant duties...",
        "Retrieved parking tickets from guests..."
    ]
}
```

### Local Database

Application Helper uses SQLite to store application data locally.

The database currently stores:

* Job postings
* Resume files and extracted text
* Resume analysis
* Resume skills
* Resume metadata

This allows information to persist between application sessions without requiring an external database server.

## Technology Stack

| Technology    | Purpose                      |
| ------------- | ---------------------------- |
| Python        | Primary programming language |
| PySide6       | Desktop GUI                  |
| SQLite        | Local database               |
| asyncio       | Asynchronous task execution  |
| aiohttp       | Concurrent HTTP requests     |
| BeautifulSoup | Web/API response processing  |
| PyMuPDF       | PDF reading and rendering    |
| python-docx   | DOCX parsing                 |
| striprtf      | RTF parsing                  |
| odfpy         | ODT parsing                  |
| Git/GitHub    | Version control              |


## Installation

### Requirements

* Python 3.10+
* Git
* Windows, macOS, or Linux

### Clone the Repository

```bash
git clone https://github.com/your-username/application-helper.git
cd application-helper
```

### Create a Virtual Environment

Windows:

```bash
python -m venv .venv
.venv\Scripts\activate
```

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Run the Application

```bash
python main.py
```

## Database

The application automatically creates its SQLite database when initialized.

The database is stored locally in:

```text
database/application_helper.db
```

Resume-specific information is managed separately through:

```text
controller/Database/ResumeDatabase.py
```

This keeps resume-related database operations separate from the main job database.

## Resume Analysis

The resume analyzer uses a combination of regular expressions, section detection, and structural analysis.

For example, section headings are normalized before comparison:

```text
"Work Experience"
"WORK EXPERIENCE"
"Work-Experience"
```

can be normalized into a consistent representation before being matched against known section names.

Experience entries are then identified using employment dates as structural anchors.

This makes the parser more flexible across different resume formats.

## Current Development

Application Helper is actively being developed.

Planned improvements include:

* Improved resume parsing
* Support for two-line job headers
* More robust experience detection
* Resume-to-job matching
* Resume keyword analysis
* Missing keyword detection
* Resume scoring
* Job recommendation improvements
* Improved location matching
* Application tracking
* Resume history
* Improved GUI/UX
* Additional job platforms

## Goals

The long-term goal of Application Helper is to provide a centralized tool for managing the entire job application workflow:

```text
Resume
   │
   ▼
Resume Analysis
   │
   ▼
Job Aggregation
   │
   ▼
Job Matching
   │
   ▼
Recommendations
   │
   ▼
Applications
   │
   ▼
Application Tracking
```

Rather than manually searching multiple job boards and repeatedly comparing job postings against a resume, Application Helper aims to bring these processes together into one application.

## Why I Built This

I built Application Helper as a software engineering project to explore practical applications of:

* Object-oriented programming
* Asynchronous programming
* Web data collection
* API integration
* Database design
* Desktop GUI development
* Text parsing
* Regular expressions
* Data processing
* Software architecture

The project also serves as an ongoing portfolio project where new functionality can be added as the application develops.

## License

This project is currently intended as a personal portfolio project.

License information will be added in a future release.
