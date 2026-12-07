"""
Interactive map of job locations.

Built with Leaflet.js + OpenStreetMap tiles inside a QWebEngineView -- no API
key needed, unlike Google Maps. QtWebEngine is an optional PySide6 component
that isn't guaranteed to be present on every platform, so its import is
guarded: if it's missing, this widget falls back to an explanatory message
instead of crashing the whole application on startup.

Clicking a pin's popup link is bridged back into Python by intercepting a
custom "jobmap://" URL scheme rather than navigating to it -- this needs no
QWebChannel setup, just a QWebEnginePage subclass.

The page is built once. Later refreshes push new marker data into the
existing page through a small JavaScript entry point instead of reloading
Leaflet and re-fetching tiles.
"""

import json
from urllib.parse import parse_qs

from PySide6 import QtCore, QtWidgets

try:
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    WEB_ENGINE_AVAILABLE = True

except ImportError:
    WEB_ENGINE_AVAILABLE = False

import controller.Database.Database as myDatabase

DEFAULT_CENTER = (39.8, -98.6)  # roughly the middle of the continental US
DEFAULT_ZOOM = 4
FOCUSED_ZOOM = 10


if WEB_ENGINE_AVAILABLE:

    class _MapPage(QWebEnginePage):
        """Intercepts jobmap:// links raised from inside the page instead of
        letting the view actually navigate to them."""

        def __init__(self, theOnLocationSelected, theParent=None):
            super().__init__(theParent)

            self.theOnLocationSelected = theOnLocationSelected

        def acceptNavigationRequest(
                self,
                theUrl,
                theNavigationType,
                theIsMainFrame,
        ):

            if theUrl.scheme() == "jobmap":

                myQuery = parse_qs(theUrl.query())

                myCityKey = myQuery.get("city", [""])[0]
                myLocation = myQuery.get("location", [""])[0]

                if myCityKey or myLocation:

                    self.theOnLocationSelected(
                        myCityKey,
                        myLocation,
                    )

                return False

            return super().acceptNavigationRequest(
                theUrl,
                theNavigationType,
                theIsMainFrame,
            )

        def javaScriptConsoleMessage(self, *theArguments):
            """Silence Leaflet's console chatter."""


class MapWidget(QtWidgets.QWidget):

    backRequested = QtCore.Signal()
    locationSelected = QtCore.Signal(str, str)  # cityKey, display location
    geocodeRequested = QtCore.Signal()

    def __init__(self):
        super().__init__()

        self.myPageLoaded = False
        self.myPendingMarkers = None
        self.myPendingFocus = None

        self.setupUI()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def setupUI(self):
        myLayout = QtWidgets.QVBoxLayout(self)
        myLayout.setContentsMargins(10, 10, 10, 10)

        myTopBar = QtWidgets.QHBoxLayout()

        self.myBackButton = QtWidgets.QPushButton("  Back to Jobs")
        self.myBackButton.setFixedSize(120, 28)

        self.myStatusLabel = QtWidgets.QLabel()
        self.myStatusLabel.setStyleSheet(
            "QLabel { color: #666666; font-size: 12px; }"
        )

        self.myGeocodeButton = QtWidgets.QPushButton(
            "Find pins for new locations"
        )

        myTopBar.addWidget(self.myBackButton)
        myTopBar.addStretch()
        myTopBar.addWidget(self.myStatusLabel)
        myTopBar.addWidget(self.myGeocodeButton)

        self.myRefreshBar = QtWidgets.QProgressBar()
        self.myRefreshBar.setFixedHeight(4)
        self.myRefreshBar.setTextVisible(False)
        self.myRefreshBar.hide()

        myLayout.addLayout(myTopBar)
        myLayout.addWidget(self.myRefreshBar)

        if WEB_ENGINE_AVAILABLE:

            self.myView = QWebEngineView()
            self.myPage = _MapPage(self.handleLocationClicked, self.myView)
            self.myView.setPage(self.myPage)
            self.myView.loadFinished.connect(self.handleLoadFinished)

            myLayout.addWidget(self.myView, 1)

        else:

            self.myView = None
            self.myGeocodeButton.setEnabled(False)

            myFallback = QtWidgets.QLabel(
                "The interactive map needs Qt WebEngine, which this PySide6 "
                "install doesn't have.\n\n"
                "Try: pip install PySide6-Addons\n\n"
                "(pip install PySide6 normally pulls this in automatically "
                "on most platforms -- this usually only comes up on an "
                "unusual OS/architecture combination.)"
            )
            myFallback.setAlignment(QtCore.Qt.AlignCenter)
            myFallback.setWordWrap(True)
            myFallback.setStyleSheet("QLabel { color: #666666; }")

            myLayout.addWidget(myFallback, 1)

        self.myBackButton.clicked.connect(self.backRequested.emit)
        self.myGeocodeButton.clicked.connect(self.geocodeRequested.emit)

    def handleLocationClicked(self, theCityKey, theLocation):
        self.locationSelected.emit(theCityKey, theLocation)

    def handleLoadFinished(self, theSuccess):
        """Send any markers that arrived before the page finished loading."""

        self.myPageLoaded = bool(theSuccess)

        if not self.myPageLoaded:
            return

        if self.myPendingMarkers is not None:

            self.sendMarkers(self.myPendingMarkers)

            self.myPendingMarkers = None

        if self.myPendingFocus is not None:

            self.focusOnLocation(self.myPendingFocus)

            self.myPendingFocus = None

    # ------------------------------------------------------------------ #
    # Data / rendering
    # ------------------------------------------------------------------ #

    def reloadMarkers(self, theCenter=None, theZoom=None):
        """
        Refresh the pins from the database.

        Marker counts are aggregated by SQLite rather than by loading every
        job row into memory.
        """

        if not WEB_ENGINE_AVAILABLE:
            return

        myMarkers = myDatabase.getMapMarkers()

        myUnpinned = max(
            0,
            myDatabase.getUniqueCityCount() - len(myMarkers),
            )

        myStatus = f"{len(myMarkers):,} location(s) pinned"

        if myUnpinned > 0:

            myStatus += f" - {myUnpinned:,} not geocoded yet"

        self.myStatusLabel.setText(myStatus)

        if not self.myPageLoaded:

            self.myPendingMarkers = myMarkers

            self.myView.setHtml(
                self.buildHTML(
                    myMarkers,
                    theCenter or DEFAULT_CENTER,
                    theZoom or DEFAULT_ZOOM,
                    ),
                # A real https:// base URL (rather than none / a file://
                # base) keeps QtWebEngine from treating the CDN-hosted
                # Leaflet script and tiles as blocked mixed content.
                QtCore.QUrl("https://localhost/"),
            )

            return

        self.sendMarkers(myMarkers)

    def sendMarkers(self, theMarkers):
        """Push marker data into the already-loaded page."""

        if not (WEB_ENGINE_AVAILABLE and self.myView):
            return

        myJSON = json.dumps(
            self.markersToJSON(theMarkers)
        )

        self.myView.page().runJavaScript(
            f"window.setMarkers && window.setMarkers({myJSON});"
        )

    def focusOnLocation(self, theCityKey):
        """Pan/zoom to a specific pin and open its popup, e.g. after the
        person clicks "View on Map" from a job's detail page."""

        if not WEB_ENGINE_AVAILABLE:
            return

        if not self.myPageLoaded:

            self.myPendingFocus = theCityKey

            return

        myEncoded = json.dumps(
            myDatabase.cityKey(theCityKey)
        )

        self.myView.page().runJavaScript(
            f"window.focusPin && window.focusPin({myEncoded});"
        )

    @staticmethod
    def markersToJSON(theMarkers):
        """Reduce marker rows to the fields the page needs."""

        return [
            {
                "key": myMarker["cityKey"],
                "lat": myMarker["latitude"],
                "lon": myMarker["longitude"],
                "location": myMarker["location"],
                "count": myMarker["count"],
            }
            for myMarker in theMarkers
            if myMarker["latitude"] is not None
               and myMarker["longitude"] is not None
        ]

    @staticmethod
    def buildHTML(theMarkers, theCenter, theZoom):
        myMarkersJSON = json.dumps(
            MapWidget.markersToJSON(theMarkers)
        )

        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body, #map {{ height: 100%; margin: 0; padding: 0; }}
  .job-popup {{ font-family: Arial, sans-serif; font-size: 13px; }}
  .job-popup a {{
      display: inline-block;
      margin-top: 6px;
      color: #1a73e8;
      text-decoration: none;
      font-weight: 600;
  }}
  #empty {{
      position: absolute; top: 50%; left: 0; right: 0;
      text-align: center; font-family: Arial, sans-serif;
      color: #555; z-index: 500; display: none;
  }}
</style>
</head>
<body>
<div id="map"></div>
<div id="empty">No locations have been geocoded yet.</div>
<script>
  var map = L.map('map').setView([{theCenter[0]}, {theCenter[1]}], {theZoom});

  L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
      maxZoom: 18,
      attribution: '&copy; OpenStreetMap contributors'
  }}).addTo(map);

  var layer = L.layerGroup().addTo(map);
  var pins = {{}};

  function escapeHTML(value) {{
      return String(value).replace(/[&<>"']/g, function (character) {{
          return {{
              '&': '&amp;', '<': '&lt;', '>': '&gt;',
              '"': '&quot;', "'": '&#39;'
          }}[character];
      }});
  }}

  window.setMarkers = function (markers) {{
      layer.clearLayers();
      pins = {{}};

      document.getElementById('empty').style.display =
          markers.length ? 'none' : 'block';

      markers.forEach(function (m) {{
          // Busier cities get a slightly larger dot so the map reads at a
          // glance instead of every city looking identical.
          var radius = Math.min(18, 5 + Math.sqrt(m.count) * 1.4);

          var marker = L.circleMarker([m.lat, m.lon], {{
              radius: radius,
              color: "#1a73e8",
              fillColor: "#4285f4",
              fillOpacity: 0.75,
              weight: 2
          }}).addTo(layer);

          var name = escapeHTML(m.location);

          var html = '<div class="job-popup"><b>' + name + '</b><br>' +
                     m.count + ' job(s) here<br>' +
                     '<a href="jobmap://select?city=' +
                     encodeURIComponent(m.key) + '&location=' +
                     encodeURIComponent(m.location) + '">View ' + m.count +
                     ' job(s) &rarr;</a></div>';

          marker.bindPopup(html);
          marker.bindTooltip(name + ' (' + m.count + ')');

          pins[m.key] = marker;
      }});
  }};

  window.focusPin = function (key) {{
      var marker = pins[key];
      if (marker) {{
          map.setView(marker.getLatLng(), {FOCUSED_ZOOM});
          marker.openPopup();
      }}
  }};

  window.setMarkers({myMarkersJSON});
</script>
</body>
</html>
"""

    # ------------------------------------------------------------------ #
    # Background geocoding progress
    # ------------------------------------------------------------------ #

    def beginGeocoding(self):
        self.myRefreshBar.setRange(0, 0)
        self.myRefreshBar.show()
        self.myGeocodeButton.setEnabled(False)
        self.myStatusLabel.setText(
            "Looking up coordinates for new locations..."
        )

    def setGeocodingProgress(self, theDone, theTotal):
        if theTotal <= 0:
            return

        self.myRefreshBar.setRange(0, theTotal)
        self.myRefreshBar.setValue(theDone)

        self.myStatusLabel.setText(
            f"Geocoded {theDone:,} / {theTotal:,} locations"
        )

    def endGeocoding(self):
        self.myRefreshBar.hide()
        self.myGeocodeButton.setEnabled(WEB_ENGINE_AVAILABLE)

        self.reloadMarkers()