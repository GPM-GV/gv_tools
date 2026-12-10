# GV Tools 0.74.0

- Added Vaisala RM60 logger ingest, native diameter classes and an observed-data quicklook.
- Added an archive demonstration with eleven independent instrument cells, per-instrument dates and times, and editable plot settings. Figures are saved in the workspace Output directory.
- Updated the seven notebooks, tcsh installation directions, and offline HTML manual. Both source archives include the platform-independent wheel, examples and tests.
- Set `GV_TOOLS_ARCHIVE_ROOT` to point the archive and RM60 notebooks at a local distro mount on macOS or Rocky Linux.

# GV Tools 0.73.3

The archive notebook has eleven independent instrument cells. Each cell reads
the selected station and daily time window and displays a customizable
quicklook. The figures are saved under the workspace Output directory.

# GV Tools 0.73.2

The check_gv_tools notebook selects a single instrument, unit, date and time
period from the real archive. The instrument selector and the dedicated RM60
notebook write figures under the workspace Output directory.

# GV Tools 0.73.1

The RM60 quicklook reads all plotted measurements from the supplied logger
reports. For optional accumulated precipitation, pass `show_accumulation=True`
to plot the instrument's `precip_accum_mm` field on the intensity panel.

# GV Tools 0.73.0

Adds daily Vaisala RM60 logger ingest, native-bin xarray conversion, and
a precipitation quicklook adapted from `proc_rm60` 0.14.11. The example
and notebook run from bundled synthetic data or a supplied logger directory.
See the [RM60 guide](HTML/rm60.html) and
[local release validation](RELEASE_VALIDATION_0.73.0.txt).

# GV Tools 0.72.0

The GitHub checkout and tagged source downloads include the universal wheel,
Python source distribution, and SHA-256 checksums in `dist/`. The Python source
distribution includes the same wheel in its own `dist/`, so the installer also
works directly after extraction. Both platforms use the same six notebooks,
four example files, and offline HTML manual.

See [release validation](RELEASE_VALIDATION_0.72.0.txt) for the macOS and
Rocky Linux checks.

# GV Tools 0.71.0

Version 0.71.0 updates NASA APU and PIERS Parsivel quality control, repairs
MRR collection validation, and improves offline notebook demonstrations.
See [0.71.0 change details](https://github.com/GPM-GV/gv_tools/blob/v0.71.0/CHANGES_0.71.0.html) for examples of how the changes affect products.

## Scientific and data-integrity changes

- The default `max_sensor_status=1` excludes measurements from NASA APU or
  PIERS packets with status 2 (no usable measurement) or 3 (laser damaged).
  The filter also reads status in the original three-field APU format.
  Fault-only minutes remain on the time axis with missing measurements and
  zero usable telegrams, including input consisting entirely of an outage.
  The native header and minute maximum status retain fault information.
- A telegram whose header does not decode keeps its spectrum: drop-size
  products are the same with and without `include_header`. 0.70.0 dropped the
  whole telegram. `invalid_header_telegrams` counts such headers. A numeric
  visibility outside the accepted range is stored as missing while the
  other header fields remain available. `invalid_visibility_telegrams`
  counts these cases.
- One-minute header reflectivity converts the exact 16-bit and 32-bit
  no-echo codes (-9.99 and -9.999 dBZ) to zero linear Z. Other weak values
  remain measurements. A minute without any echo is exactly -9.99 dBZ.
- `header_sensor_status` is the highest packet status in the minute (0-3);
  0.70.0 reported 1 for any nonzero status.
- The `Unknown` rule uses the original sum of particle counts from usable,
  decoded packets with both SYNOP codes `00`. The sum must strictly exceed
  `synop_unknown_drop_threshold`, including in partial minutes.
- `header_precipitation_id` stays int16 with -1 across days without data in
  `read_parsivel`; 0.70.0 turned it into float64 with NaN.
- A header station that differs from the instrument the files are named for
  is reported; a second station in one read is still an error and now locates
  both stations' packets. Duplicate telegrams use the highest readable
  status across copies for both filtering and reporting.
  Conflicts are counted, and files contributing the final values appear in
  `source_files`. Rejected lines in files that add nothing to any produced
  day are reported.
- RHI quicklook titles use the circular mean azimuth of the plotted rays,
  excluding antenna transitions. MRR collections check static Doppler axes
  before concatenation. TAMU-CC site detection accepts the hyphenated
  university name and joined filenames. Parsivel ingest accepts IANA UTC
  aliases.
- The notebook demonstrations document source and wheel installation in
  `tcsh`. The default master-notebook PPI works without Natural Earth data.

# GV Tools 0.70.0

The release includes a platform-independent wheel, the source distribution,
and a rebuilt offline HTML manual. The manual covers installation with
Anaconda Python in `tcsh`, instrument input formats, derived quantities,
scientific assumptions, configurable plotting, and runnable examples.
The portable notebooks include reproducible demonstrations and user-selected
input options.

## Scientific and data-integrity changes

- NASA-format Parsivel minute header rain intensity and linear reflectivity
  use the duration of each sampled packet as the averaging weight. Reflectivity
  is converted back to dBZ after averaging. The bundled OTT code mapping
  classifies soft-hail codes 87 and 88 as hail evidence.
- Raw Parsivel ingest requires UTC logger timestamps. Cadence inferred from
  packet spacings remains sensitive to systematic gaps. Supply the known
  `telegram_interval_s` when the timestamps alone do not establish the cadence.
- MRR collection ingest checks indexed range and spectral dimensions before
  concatenating time records. Time-height quicklooks require fixed gate heights.
- Model sounding loading interprets relative humidity using its units when
  available and converts geopotential to geopotential height. Sounding wind
  and parcel diagnostics retain their documented input and model assumptions.
- Tipping-bucket rain processing rejects mixed stations and handles invalid
  counter values. Wind-rose occurrence counts include calm observations with
  valid speed and missing direction.

## Compatibility and portability

- The upper-air downloader now requires a provider base URL. Configure
  `GV_TOOLS_SOUNDING_BASE_URL`, pass `base_url=` to the Python function, or use
  `--base-url` on the CLI. The GRIB2 profile reader and offline plotting
  continue to accept a local file.
- AIO readers preserve supplied metadata and enforce one instrument identity
  per read. Full WS800 output applies the same field interpretation to both
  pandas and xarray products.
- The dependency checker includes the required python-dateutil package and
  honors the upper bounds declared for NumPy and python-dateutil.

# GV Tools 0.69.0

Version 0.69.0 adds a stable integer companion to the categorical one-minute
header precipitation type across APU, individual PIERS-packet, and PIERS-daily
ingest. DataFrames use `Header Precipitation ID`; Datasets use
`header_precipitation_id`. Values are 10 No Precip, 20 Liquid, 30 Mixed, 40
Snow, 50 Hail, and 99 Unknown. The variable is signed 16-bit integer; -1 marks
an unobserved minute whose text type is empty.

# GV Tools 0.68.0

Version 0.68.0 extends the nine-field NASA-modified Parsivel header decoder to
PIERS station identifiers such as `PIERS0034`. `include_header=True` now
retains PIERS native packet headers and adds the same one-minute station,
status, temperature, particle-count, rain-rate, reflectivity, visibility, and
combined SYNOP precipitation-type fields already supported for APU packets.
The optional `Unknown` threshold continues to apply to PIERS header products.

# GV Tools 0.67.0

Version 0.67.0 adds a user-configurable ``Unknown`` precipitation category to
the NASA APU one-minute header product. With ``include_header=True`` and
``synop_unknown_drop_threshold=N``, an otherwise ``No Precip`` minute becomes
``Unknown`` when both SYNOP streams contain only ``00`` but the summed
packet-reported particle count is greater than N. Equality remains
``No Precip``; ``None`` (the default) disables the rule. The threshold is
recorded in product provenance.

# GV Tools 0.66.1

Version 0.66.1 constrains `python-dateutil` to `>=2.9,<3`. Current pandas
requires at least 2.9, while botocore and aiobotocore require a version below
3. This prevents an `--upgrade` installation into a shared Anaconda
environment from selecting incompatible python-dateutil 4.x. Parsivel science,
schemas, and the demonstration notebook are unchanged from 0.66.0.

# GV Tools 0.66.0

Version 0.66.0 decodes and validates the nine-field NASA APU Parsivel header
documented by GHRC. With `include_header=True`, native packet values are kept
in a separate DataFrame and on an xarray `packet_time` coordinate. One-minute
station, status, temperature, particle-count, rain-rate, reflectivity,
visibility, and combined SYNOP precipitation-type fields are added alongside
the existing precipitation and DSD products. Reflectivity is averaged in
linear Z before conversion to dBZ; the two SYNOP fields produce one category:
`No Precip`, `Liquid`, `Mixed`, `Snow`, or `Hail`.

# GV Tools 0.65.0

Version 0.65.0 corrects the scientific processing of Parsivel spectra, rebuilds
how Parsivel days are assembled, and fixes the input-handling issues found in
0.50.0. Several products change value; [0.65.0 change details](https://github.com/GPM-GV/gv_tools/blob/v0.65.0/CHANGES_0.65.0.html) lists every change.
The release incorporates the reviewed 0.60.0 change set and promotes it as
0.65.0 after local integration with the retained 0.50.0 APIs, examples, radar
support, metadata helpers, and package documentation.

## Science corrections

- Parsivel N(D), concentration, LWC, Z, dBZ, Dm, sigma_m and moments: each
  count is divided by its own velocity class (or by Vt of its own diameter
  with `fall_speed="theoretical"`). 0.50.0 broadcast the terminal speed of
  diameter class *j* along the velocity axis.
- `mass_spectrum_width` is sigma_m in mm (0.50.0: the variance, in mm2).
- dBZ is NaN when Z = 0 (0.50.0 clamped every value below 0 dBZ to 0).
- Dm, sigma_m, Dmax are NaN when there are no drops (0.50.0: 0).
- Rates use the sampled duration. Each telegram's measuring interval is
  inferred from its neighbours when cadence is identifiable, and the
  telegram is counted in the minute
  holding the centre of its interval (`time_binning="stamp"` for 0.50.0's
  stamp binning).
- OTT manual size classes are the default; 0.50.0 tables are `classes="legacy"`.
- New: Nw, mean fall speed, raw (unfiltered) particle count, telegram count,
  sample duration, class widths, optional raw spectrum.
- WS800 `MixingRatio_*`/`RelPress_*` columns holding specific enthalpy and air
  density are renamed with kJ kg-1 and kg m-3 units (checked against the
  thermodynamics of each file).
- Model soundings: below-ground isobaric levels dropped, surface level added
  when available, RAP/HRRR/NAM (Lambert) and polar-stereographic
  grid-relative winds rotated to earth-relative, dew point from specific
  humidity when available.
- Wind roses report calms separately instead of as northerly wind.
- Parsivel quicklook colours N(D) on a log scale and shades outages.

## Input handling

- Any file name works: sources are ordered and days released by the telegram
  stamps found in the files, so raw PIERS `..._YYYYMMDDhhmmss.zip` and APU
  `apuNN_YYYYMMDDhh.zip` names, multi-day files and undated names all work.
- Days keep their last minutes from the next morning's first packet; a
  partial copy of a day can no longer replace the complete one.
- Telegrams with the wrong number of header fields are rejected instead of
  being read shifted by one diameter class.
- Minutes without telegrams are missing (NaN), with `telegram_count = 0`.
- Each telegram counted once across daily files, packets and archives; no
  scratch files; whole-telegram validation; non-UTF-8 bytes and stray quotes
  cost one telegram at most.
- `source` attributes no longer carry directories.
- Daily files and packets are read together for AIO and gauges (0.50.0
  dropped all packets when a daily file was present).
- Met One `HHMM = 2400` rows are kept as 00:00 of the next day.
- New `read_tipping_bucket` / `tipping_bucket_rain`: a counter drop is read
  as a reset, a dip (dropout, stale value) or a spike, whichever implies the
  calmest rain (a reset when they are close); long dropouts are recognised
  when the counter returns; a drop on the last record and impossible jumps
  have unknown tips; plausible-only wrap-arounds; reports binned by the
  minute they cover; unknown minutes NaN (gaps, multi-minute reports)
  without losing their tips; suspect rates flagged and blanked.
  `glitch_window=0` reads every drop as a reset, for counters cleared on a
  schedule.
- Parsivel: an equal spectrum logged twice within 2 s counts once (unless
  the pair fills a gap, as a late stamp does); stamps
  before 2005 or in the future (logger clock not set) are rejected; stamps a
  few seconds late no longer upset the interval inference; a file whose
  telegrams are all rejected is still reported in the provenance;
  `discover_input_dates` lists the days that hold stamps.
- Met One negative values (`08-005.6`) are kept; local time zones with
  daylight saving no longer abort AIO reads.
- Merged Parsivel products report telegram counts, rejected lines (once per
  file) and the interval correctly; `read_parsivel_raw` keeps the spectrum.
- `netcdf` extra requires h5netcdf>=1.8; an old h5netcdf now raises a clear
  ImportError.

## Performance

- Parsivel: about 10x faster and 4x less memory on a 145-packet day; holds
  at most about two days of telegrams at a time for long reads, and about one
  day inside a single long time-ordered file.
- 2DVD: vectorized parsing, about 2.4x faster with identical output.

# GV Tools 0.50.1

- Accepted valid hourly APU Parsivel archives when the hour was joined
  directly to the date, such as ``apu09_2024030615.zip``, as well as the
  conventional ``apu09_20240306_15.zip`` spelling.
- Continued to reject archives that decoded to no valid Parsivel observations.
- Version 0.65.0 generalizes this behavior by deriving product dates from
  valid telegram timestamps instead of filenames.

# GV Tools 0.50.0

Version 0.50.0 is a clean release focused on instrument ingestion and
user-directed plotting.

## Supported workflows

- Read R.M. Young AIO, Met One AIO, Lufft WS800, PIERS tipping-bucket,
  Parsivel/Parsivel2, MRR2/MRRPro, weather radar, and 2DVD observations.
- Return pandas DataFrames, xarray Datasets, or a Py-ART Radar object as
  appropriate for the source format.
- Plot selected time series, instrument quicklooks, radar sweeps, MRR
  time-height fields, Parsivel DSDs, and model sounding Skew-T diagrams.
- Require users to select every figure filename. The validation notebook writes
  figures to ``$WORKSPACE/Output`` and never inside the package.

## Cleanup and compatibility

- Removed the deprecated, ambiguous ``plot_timeseries`` alias; use
  ``plot_instrument_timeseries``.
- Removed the stale ``plot_directory`` and invalid top-level ``py_2dvd`` exports.
- Consolidated PIERS support around daily products while retaining explicit
  compatible file-list input.
- Bundled the required Parsivel decoding functionality; neither
  ``piers_gauge_tools`` nor ``process_piers_plus`` is required.
- Centralized runtime processing-version metadata on ``gv_tools.__version__``.
- Corrected optional dependency groups and expanded dependency checks.
- Refreshed examples, clean notebooks, API documentation, and HTML output.

Release artifacts are available from the GitHub `v0.50.0` release.
