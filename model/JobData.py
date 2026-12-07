"""Single representation of a job posting, shared by every scraper."""

from dataclasses import dataclass

from model.Constants import MAX_DESCRIPTION_CHARS, NON_GEOCODABLE_LOCATIONS


# Common country and region names. Used to rescue jobs with weird location
# formats like "ABC - Venezuela" where the city key would extract "abc" but
# we'd rather group them by the recognized country. Checked only when the
# extracted city key is too short to be a real city.
COUNTRY_REGION_NAMES = frozenset({
    "afghanistan", "albania", "algeria", "andorra", "angola", "anguilla",
    "antarctica", "antigua", "argentina", "aruba", "australia", "austria",
    "azerbaijan", "bahamas", "bahrain", "bangladesh", "barbados", "belarus",
    "belgium", "belize", "benin", "bermuda", "bhutan", "bolivia", "bosnia",
    "botswana", "brazil", "brunei", "bulgaria", "burkina", "burundi",
    "cambodia", "cameroon", "canada", "cape verde", "cayman", "chad",
    "chile", "china", "colombia", "comoros", "congo", "cook", "costa rica",
    "croatia", "cuba", "cyprus", "czech", "czechia", "denmark", "djibouti",
    "dominica", "dominican", "ecuador", "egypt", "el salvador", "england",
    "equatorial", "eritrea", "estonia", "eswatini", "ethiopia", "fiji",
    "finland", "france", "gabon", "gambia", "georgia", "germany", "ghana",
    "gibraltar", "greece", "greenland", "grenada", "guadeloupe", "guam",
    "guatemala", "guernsey", "guinea", "guinea-bissau", "guyana", "haiti",
    "honduras", "hong kong", "hungary", "iceland", "india", "indonesia",
    "iran", "iraq", "ireland", "isle of man", "israel", "italy", "ivory coast",
    "jamaica", "japan", "jersey", "jordan", "kazakhstan", "kenya", "kiribati",
    "korea", "kosovo", "kuwait", "kyrgyzstan", "laos", "latvia", "lebanon",
    "lesotho", "liberia", "libya", "liechtenstein", "lithuania", "luxembourg",
    "macao", "madagascar", "malawi", "malaysia", "maldives", "mali", "malta",
    "marshall", "martinique", "mauritania", "mauritius", "mayotte", "mexico",
    "micronesia", "moldova", "monaco", "mongolia", "montenegro", "montserrat",
    "morocco", "mozambique", "myanmar", "namibia", "nauru", "nepal",
    "netherlands", "new zealand", "nicaragua", "niger", "nigeria", "niue",
    "norfolk", "north korea", "north macedonia", "northern ireland", "norway",
    "oman", "pakistan", "palau", "palestine", "panama", "png", "papua",
    "paraguay", "peru", "philippines", "poland", "polynesia", "portugal",
    "puerto rico", "qatar", "reunion", "romania", "russia", "rwanda",
    "samoa", "san marino", "sao tome", "saudi", "scotland", "senegal",
    "serbia", "seychelles", "sierra leone", "singapore", "slovakia", "slovenia",
    "solomon", "somalia", "south africa", "south korea", "south sudan",
    "spain", "sri lanka", "st. kitts", "st. lucia", "sudan", "suriname",
    "sweden", "switzerland", "syria", "taiwan", "tajikistan", "tanzania",
    "thailand", "timor", "togo", "tokelau", "tonga", "trinidad", "tunisia",
    "turkey", "turkmenistan", "turks", "tuvalu", "uganda", "ukraine",
    "united arab emirates", "united kingdom", "united states", "uruguay",
    "us", "usa", "uzbekistan", "vanuatu", "vatican", "venezuela", "vietnam",
    "virgin", "wales", "wallis", "yemen", "zambia", "zimbabwe",
    # us states
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
    "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
    "maine", "maryland", "massachusetts", "michigan", "minnesota",
    "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york", "north carolina",
    "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas",
    "utah", "vermont", "virginia", "washington", "west virginia",
    "wisconsin", "wyoming",
    # canadian provinces
    "alberta", "british columbia", "manitoba", "new brunswick",
    "newfoundland", "nova scotia", "ontario", "prince edward", "quebec",
    "saskatchewan", "yukon", "northwest territories", "nunavut",
})


def cleanText(theValue):
    """
    Normalise a free-text field.

    Args:
        theValue: Raw value from a board.

    Returns:
        Stripped string with collapsed whitespace.
    """

    return " ".join(
        str(theValue or "").split()
    )


def cityKey(theLocation):
    """
    Return the normalised city portion of a location.

    When a job lists multiple locations (e.g. "Frankfurt, Germany; Paris,
    France"), only the first one is used. Jobs are grouped by their primary
    location across the map and in the location drill-down page.

    Locations that can never be geocoded (Remote, Worldwide, etc.) return an
    empty string and will not appear on the map. For weirdly formatted entries
    like "ABC - Venezuela", if the city extraction yields something not in our
    country/region list, the function looks for recognizable country/region
    names in the original string and uses those instead.

    Defined here rather than in the database layer so scrapers can store the
    key alongside the posting. The map, the location page and the geocoder
    all agree on this one definition.

    Args:
        theLocation: Raw job location.

    Returns:
        Lowercase city or country name, or empty string for non-geocodable.
    """

    myLocation = cleanText(theLocation).lower()

    if not myLocation:
        return ""

    # Check non-geocodable locations first
    if myLocation in NON_GEOCODABLE_LOCATIONS:
        return ""

    # When multiple locations are listed, use only the first.
    if ";" in myLocation:
        myLocation = myLocation.split(";")[0]

    myExtracted = myLocation

    # "Seattle, WA" / "Seattle - WA" / "Seattle (Hybrid)"
    for mySeparator in (",", " - ", "\u2013", "(", "/"):

        if mySeparator in myExtracted:
            myExtracted = myExtracted.split(mySeparator)[0]

    myExtracted = myExtracted.strip()

    # Check if the extracted part is in non-geocodable set
    if myExtracted in NON_GEOCODABLE_LOCATIONS:
        return ""

    # If the extracted city name is recognized as a country/region, use it
    # (helps with "Austin, Texas" -> "austin" even though "texas" is in the set).
    # But if it's NOT in the set and looks like gibberish (short or unusual),
    # look for recognizable country/region names in the original string.
    if myExtracted not in COUNTRY_REGION_NAMES and len(myExtracted) <= 3:

        for myCountry in COUNTRY_REGION_NAMES:

            if myCountry in myLocation:
                return myCountry

    return myExtracted


@dataclass
class JobData:
    myID: str = ""
    myJobTitle: str = ""
    myCompany: str = ""

    myLocation: str = ""

    myURL: str = ""
    myPlatform: str = ""

    myFirstPublished: str = ""
    myLastUpdated: str = ""

    myApplicationDeadline: str = ""

    myDescription: str = ""
    myRawDescription: str = ""

    # Pay is free text on every board ("$120k - $160k", "Competitive", ...),
    # so it is stored as a string rather than a float.
    myPay: str = ""

    myScore: float = 0.0
    myRank: int = 0

    mySeen: bool = False

    # ------------------------------------------------------------------ #

    def isValid(self):
        """A posting is only useful if we can identify it and link to it."""

        return bool(
            self.myID
            and self.myJobTitle
            and str(self.myURL or "").startswith("http")
        )

    def getCityKey(self):
        """Return the city key used for map pins and location pages."""

        return cityKey(
            self.myLocation
        )

    def toParameters(self):
        """Named parameters for Constants.UPSERT_JOB."""

        myRaw = str(
            self.myRawDescription or ""
        )[:MAX_DESCRIPTION_CHARS]

        myDescription = str(
            self.myDescription or ""
        )[:MAX_DESCRIPTION_CHARS]

        return {
            "id": str(self.myID or ""),
            "title": cleanText(self.myJobTitle),
            "company": cleanText(self.myCompany),
            "location": cleanText(self.myLocation),
            "cityKey": self.getCityKey(),
            "url": str(self.myURL or "").strip(),
            "platform": cleanText(self.myPlatform),
            "description": myDescription,
            "rawDescription": myRaw,
            "pay": cleanText(self.myPay),
            "firstPublished": str(self.myFirstPublished or ""),
            "lastUpdated": str(self.myLastUpdated or ""),
            "applicationDeadline": str(self.myApplicationDeadline or ""),
            "score": float(self.myScore or 0.0),
            "rank": int(self.myRank or 0),
        }

    @classmethod
    def fromRow(cls, theRow):
        """Build a JobData from a sqlite3.Row (or any mapping)."""

        myRow = dict(theRow)

        return cls(
            myID=myRow.get("id", ""),
            myJobTitle=myRow.get("title", ""),
            myCompany=myRow.get("company", ""),
            myLocation=myRow.get("location", ""),
            myURL=myRow.get("url", ""),
            myPlatform=myRow.get("platform", ""),
            myFirstPublished=myRow.get("firstPublished", ""),
            myLastUpdated=myRow.get("lastUpdated", ""),
            myApplicationDeadline=myRow.get("applicationDeadline", ""),
            myDescription=myRow.get("description", ""),
            myRawDescription=myRow.get("rawDescription", ""),
            myPay=myRow.get("pay", ""),
            myScore=myRow.get("score", 0.0) or 0.0,
            myRank=myRow.get("rank", 0) or 0,
            mySeen=bool(myRow.get("seen", 0)),
        )