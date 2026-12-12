# Airline flights (generated)

The airline flights seen whole by the adsb.lol network on each of the last 30 days, one file per day and per
first two letters of the departure airport: `f/<day>/<XY>.json`. Each row is
`[callsign, registration, type, departure, arrival, off, on, out, in, hex]`; times are Unix seconds (UTC); `out` and `in`
are 0 when the aircraft was not seen moving on the ground, and are estimates otherwise (first and last movement on the
ground); `hex` is the aircraft's 24-bit ICAO address (missing in files written before 2026-12-11). Only callsigns of an airline flight (three letters and a number) are kept. Built 2026-12-12, 2026-12-03 to 2026-12-11.

For information only: ADS-B coverage has gaps, and these times are not the times of the flight's own records.

Database derived from adsb.lol data, under the Open Database License (ODbL) 1.0: "Contains data from adsb.lol, available under the Open Database License (ODbL) 1.0".
Method and code: the `main` branch of this repository.
