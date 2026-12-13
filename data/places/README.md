# Places (for prayer times)

`cities.json` is built by `scripts/build_places.py`, never by hand. Its source is the GeoNames
list of places with 15,000 people or more (`cities15000`), as the `geonamescache` 3.0.2 package
ships it (https://pypi.org/project/geonamescache/; the package's own code is MIT).

The data is GeoNames' (https://www.geonames.org/). Its about page says: "The GeoNames
geographical database is available for download free of charge under a creative commons
attribution license", and its footer: "This work is licensed under a Creative Commons
Attribution 4.0 License" (https://creativecommons.org/licenses/by/4.0/). Read 13 Dec 2026.
The Credits page names GeoNames with a link and the licence.
