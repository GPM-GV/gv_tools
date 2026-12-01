Parsivel processing
===================

``gv_tools.io.read_parsivel`` decodes OTT Parsivel / Parsivel2 telegrams from
APU and PIERS loggers and integrates the 32 x 32 raw spectrum (OTT field 93)
into one-minute drop-size-distribution products. The formulas below apply to
the retained spectrum under liquid-drop assumptions.

Inputs
------

* Plain ``.csv``/``.dat`` files and the ``.csv``/``.dat``/``.txt`` members of
  ``.zip`` archives, read in memory. No scratch files are written.
* The public readers select names matching ``apuNN_*`` or
  ``PIERS####_Parsivel_*``. The low-level decoder can scan a file with an
  arbitrary name. Each source is first scanned for its earliest
  and latest telegram stamp (a fast look at the 14 characters before every
  ``;``); sources are decoded in that order and a day is produced once no
  unread source can hold a telegram for it. A file holding parts of several
  days, or named for a day other than its content, is handled correctly.
  Inside a file whose stamps never go backwards a day is produced as soon as
  the file is 30 minutes past the day's end, so about one day of telegrams
  (about 2 kB each) is held in memory however long the file is; a file out of
  time order is held whole until it has been read.
* Raw telegram timestamps are interpreted as UTC. Convert locally logged
  timestamps to UTC before raw ingest. The raw reader and discovery reject
  a non-UTC source timezone.
* When a *directory* is read with ``start_date``/``end_date``, packet files
  (10-, 12- or 14-digit stamps) and ``*_daily`` files named more than a day
  outside the window are skipped without being opened; files you name
  explicitly are always scanned. Inside a file, lines stamped more than 30
  minutes outside the window are skipped before their spectrum is decoded
  (they are not counted in ``rejected_lines``), and a time-ordered file is
  closed at its first stamp after the window.
* Daily files and their packets may be mixed: every telegram is counted once
  (``duplicate_telegrams`` reports repeats, ``conflicting_telegrams`` reports
  equal time stamps with different spectra -- the first read is kept and a
  warning is logged). The Parsivel cannot send telegrams less than 10 s
  apart, so an equal spectrum stamped within 2 s of another is the same
  telegram logged twice and is counted once as well -- unless the pair
  fills a gap of about two intervals, as when a telegram stamped late lands
  just before the next one.
* A telegram stamped before 2005 or more than 30 days ahead of the
  computer's clock is rejected as a likely logger clock error.

A telegram is accepted only when it is complete: a valid 14-digit
``YYYYMMDDhhmmss`` stamp, ``;``, exactly ``spectrum_offset`` header fields (9
by default) followed by 1024 non-negative integer counts, with an optional
trailing comma. A telegram with one header field more or less would otherwise
be read with every count shifted into the neighbouring diameter class, so it
is rejected and a warning reports the field counts seen; set
``spectrum_offset`` (or ``strict_fields=False``) for a different logger
layout. A missing final newline, a stray ``"`` or a non-UTF-8 byte costs at
most the telegram that contains it (``rejected_lines``, counted once per
file and reported for every day the file's stamps cover, even when none of
its telegrams could be used). Two telegrams run together on one line are split at their time stamps,
and text before a time stamp is ignored.

Use ``spectrum_offset=3`` for the original NASA APU layout
``STATION,ST,TEMP,RAW_DATA``. Its sensor status is used for quality control.
The full header products require the nine-field layout below.

NASA-modified APU and PIERS packet headers
-------------------------------------------

For the GHRC/NASA layout
``STATION,ST,TEMP,N,R,Z,VIS,WX4680,WX4677,RAW_DATA``, where ``STATION`` is an
APU identifier such as ``APU07`` or a PIERS identifier such as ``PIERS0034``,
pass ``include_header=True``. The raw result's ``headers`` DataFrame has one row per
native packet, and the normalized Dataset has the same values on its
``packet_time`` coordinate as ``packet_station_id``, ``packet_sensor_status``,
``packet_sensor_temperature``, ``packet_particle_count``,
``packet_precipitation_rate``, ``packet_radar_reflectivity``,
``packet_visibility``, ``packet_synop_wawa_code``, and
``packet_synop_ww_code``. Descriptions of both SYNOP codes are retained too.

A packet whose header does not decode (a non-numeric or out-of-range field,
or an identifier that is not an APU or PIERS one) keeps its spectrum: the
drop-size products are the same with and without ``include_header``. Only
its full header values are missing. It has no ``packet_time`` row, and the
``invalid_header_telegrams`` attribute counts it. Any readable status still
contributes to quality control and the minute status. When the same telegram
appears in another file with a decodable header, that header can supply the
missing metadata. A numeric visibility outside 0–20,000 m is set to NaN in
the packet and excluded from the minute visibility mean. The other fields
are retained and ``invalid_visibility_telegrams`` counts affected packets.

The one-minute parameter DataFrame and Dataset also include
``header_station_id``, ``header_sensor_status``,
``header_sensor_temperature``, ``header_particle_count``,
``header_precipitation_rate``, ``header_radar_reflectivity``,
``header_visibility``, and ``header_precipitation_type``. The status is the
highest packet status in the minute (0-3), including packets left out for
their status (see `Sensor status`_); 0.70.0 reported 1 for any nonzero
status, so a dirty-but-usable minute looked the same as one with no usable
measurement. The other columns use only the packets that the drop-size
products use. Temperature and visibility are packet means. The decoder sums
particle counts and weights rain intensity and linear reflectivity by each
packet's sampled duration. The exact no-echo values are -9.99 dBZ for
the 16-bit field and -9.999 dBZ for the 32-bit field. Each is
averaged as Z = 0, so it dilutes the minute's echo as an equally long dry
interval does; a minute in which no packet has an echo is -9.99. (0.70.0
averaged -9.99 dBZ as 0.1 mm6 m-3, which raised weak minutes by up to several
dB.) The reflectivity is converted back to dBZ after averaging.

The station identifier must be constant: a packet naming a second station
is an error that gives the file and time of the first packet of each
station. When the reader knows the
instrument (the files are named for it), a header station that differs is
reported with a warning.

The two SYNOP fields yield ``No Precip`` when all codes are zero and
``Liquid`` when there is no frozen evidence. ``Snow`` and ``Hail`` require
agreement between both tables. The OTT Parsivel2 manual's code mapping
labels codes 87 and 88 as soft hail. The decoder uses ``Mixed`` for explicit
mixtures, freezing rain, coexistence of liquid and frozen indications, or
disagreement about frozen evidence. These are firmware-code reductions.
Use the original codes on ``packet_time`` when you need their individual
interpretations. A code outside the decoder's phase map is retained in the
native header and treated as liquid evidence by the reduction rule. Missing minute
summaries use NaN for continuous fields and empty strings for text.

The categorical type has a stable integer companion named
``Header Precipitation ID`` in the DataFrame and
``header_precipitation_id`` in the Dataset:

.. list-table:: Header precipitation IDs
   :header-rows: 1

   * - ID
     - Type
   * - 10
     - No Precip
   * - 20
     - Liquid
   * - 30
     - Mixed
   * - 40
     - Snow
   * - 50
     - Hail
   * - 99
     - Unknown

The ID is stored as a signed 16-bit integer. An unobserved minute, whose text
type is empty, uses ``-1``. The Dataset variable carries CF-style
``flag_values``, ``flag_meanings``, and ``missing_value`` attributes.

To flag particle detections that conflict with no-precipitation SYNOP codes,
pass ``synop_unknown_drop_threshold=N`` together with
``include_header=True``. If all usable decoded packets in a minute have
``00`` in both SYNOP fields and their summed particle count exceeds N,
``header_precipitation_type`` is ``Unknown``. The sum uses the observed
packets, including in a partial minute. Equality remains ``No Precip``.
The threshold must be a non-negative integer. The default ``None``
disables the rule. The selected value is stored as the Dataset attribute
``synop_unknown_drop_threshold``.

The ``PIERS0034_Single_Packet_Daily_Ingest.ipynb`` notebook shows the
native packet-header DataFrame, the one-minute DataFrame with aggregated
header columns, and the normalized Dataset containing both ``packet_time`` and
``time`` header variables for individual PIERS CSV packet files. The same
header schema and integer precipitation ID are produced when the input is a
PIERS ``*_daily.csv`` or ``*_daily.zip`` product.

Sensor status
-------------

The ``ST`` field of the NASA header is the OTT sensor status: 0 means the
sensor is working, 1 that the laser glass is dirty but measurement is still
possible, 2 that the glass is dirty or partly covered and **no usable
measurement is possible**, and 3 that the laser is damaged. Telegrams with a
status above ``max_sensor_status`` (default 1) are left out of every
product: a minute holding only such telegrams is missing (NaN,
``telegram_count == 0``), not dry, so a sensor head covered by snow no longer
reports a dry spell. ``telegram_count`` and ``sample_duration`` count only
the telegrams used, the ``unusable_status_telegrams`` attribute counts the
ones left out and a warning reports them. They still take part in finding
the telegram interval and in duplicate checks, and with ``include_header``
they are listed on ``packet_time`` and raise ``header_sensor_status``.
Status is read from the three- and nine-field NASA layouts, with or without
``include_header``. When copies identified as duplicates disagree on
status, the highest readable status governs filtering and the reported
status. ``conflicting_sensor_status_telegrams`` counts the disagreements.
``source_files`` includes the files that supplied selected header,
status, and visibility values. ``max_sensor_status=3`` or ``None`` includes all
statuses. ``max_sensor_status=0`` also excludes status 1.

Time base and sample duration
-----------------------------

A telegram holds the drops counted during the measuring interval that ends at
its stamp. The interval is inferred for every telegram from its neighbours:
the largest spacing of at least 10 s (the shortest Parsivel interval) that at
least 80 % of the surrounding spacings are whole multiples of (within 1 s) and
that itself occurs at least three times (15 spacings before, after and around
the telegram are tried, and the answer may not exceed the telegram's own
spacing). Missing telegrams can make different underlying cadences produce
the same observed gaps. Cadence changes and heavily thinned files can
therefore need an explicit interval. A telegram whose own neighbourhood
is inconclusive takes the interval of the nearest telegram (within 30)
that has one. When nothing nearby can tell, the most common interval of the
surrounding telegrams, then the previous day's, then that of later telegrams
is used; failing that 60 s is assumed with a warning.

A run of fewer than about 20 telegrams at a longer interval inside a stream at
a shorter one (ten 60 s telegrams in a 10 s day, say) looks exactly like lost
telegrams and gets the shorter interval. ``telegram_interval_s`` fixes the
interval when you know it.

Each telegram is counted in the UTC minute holding the centre of its
interval (``stamp - interval / 2``); minutes are labelled by their start. A
60 s telegram stamped 12:01:00 therefore belongs to 12:00, and one stamped
00:00:13 to 23:59 of the previous day. ``time_binning="stamp"`` bins by the
stamp instead, as 0.50.0 did.

A day product (``gv_tools.io.ParsivelAdapter.read``) has all 1440 minutes by
default. ``read_parsivel`` returns the span from the first to the last
minute that received a telegram, including fault-only minutes at either
end or throughout the input. Minutes without usable measurements have
NaN values and ``telegram_count == 0``. ``sample_duration`` sums the
intervals of the minute's usable telegrams. Rate calculations use that
sampled time.

Class definitions
-----------------

``classes="ott"`` (default) uses the OTT Parsivel2 class centres and widths
from the instrument manual (``data/parsivel/diameter.dat`` and
``velocity.dat``). ``classes="legacy"`` reproduces the 0.50.0 tables
(``parsivel_diameter_py.txt``), whose diameters and widths are the OTT values
multiplied by 1.03 and whose velocity centres between 0.85 and 3.8 m s-1 differ
from the OTT classes. The compatibility mask clears an isolated cell near
9.5 mm and 4.4 m s-1. Both class configurations use the current
integration formulas. The selected class definitions affect the
effective sampling area, filter, and diameter moments.

Velocity-diameter filter
------------------------

Counts are kept where the velocity-class centre lies within
``(1 +/- velocity_filter) x Vt(D)`` (default +/-50 %) and the diameter-class
centre is below ``max_diameter_mm`` (default 10 mm). ``Vt(D)`` is the
Gunn and Kinzer (1949) terminal speed near sea level, interpolated from
``data/parsivel/terminal_velocity_gunn_kinzer.txt`` with a ``D**2`` (Stokes)
tail below 0.1 mm and the 9.175 m s-1 plateau above the table. The filter
screens observations by their compatibility with the reference rain
fall-speed curve. Splash droplets, margin fallers, and frozen particles
can remain. Use ``velocity_filter=None`` and ``max_diameter_mm=None`` to
disable the respective OTT filters. The legacy option uses its packaged
mask.

Formulas
--------

Let ``n[i,j]`` be the filtered counts in diameter class *i* and velocity
class *j* during ``dt`` seconds. The diameter-class center ``D[i]``
and class width ``dD[i]`` are in mm. The effective sampling area uses
mm² for the liquid-volume flux and m² for the sampled air volume.

.. code-block:: text

   A[i]    = 180 × (30 − D[i]/2)                         [mm²]
   A_SI[i] = 10⁻⁶ × A[i]                                [m²]
   N(D[i]) = Σ_j n[i,j] / (A_SI[i] × dt × V[i,j] × dD[i]) [m⁻³ mm⁻¹]
   M[k]    = Σ_i N(D[i]) × D[i]ᵏ × dD[i]                 [m⁻³ mmᵏ]
   LWC     = (π/6) × 10⁻³ × M[3]                         [g m⁻³]
   Z       = M[6]                                       [mm⁶ m⁻³]
   R       = (3600/dt) × Σ_i,j (π D[i]³/6) × n[i,j]/A[i] [mm h⁻¹]
   Dm      = M[4]/M[3]                                   [mm]
   sigma_m = √(Σ_i N(D[i]) × D[i]³ × (D[i] − Dm)² × dD[i] / M[3])
   Nw      = (4⁴/6) × M[3]⁵ / M[4]⁴                      [m⁻³ mm⁻¹]

``V_ij`` is the measured velocity-class centre ``V_j`` (``fall_speed="measured"``,
default) or the terminal speed ``Vt(D_i)`` (``fall_speed="theoretical"``).
The LWC calculation assumes water density of 1 g cm-3 and volume-equivalent
spherical drops. Z is the sixth diameter moment under the liquid Rayleigh
approximation. The rain rate uses the volume flux through the beam and
has no inverse fall-speed term. Sampled rain depth in mm is
``precipitation_rate * sample_duration / 3600``. Sample duration can differ
from 60 s because the full packet is assigned to one minute. Use that
duration to integrate only the observed portion of a rainfall event.
``dBZ`` is ``10 log10(Z)`` and is NaN when ``Z = 0``. ``Dm``,
``sigma_m``, ``Nw``, ``Dmax`` and ``mean_fall_speed`` are NaN for observed
minutes without drops, while counts, concentration, LWC, Z and rain rate are 0.

Outputs
-------

.. list-table::
   :header-rows: 1

   * - Variable
     - Units
     - Meaning
   * - ``drop_size_distribution``
     - m-3 mm-1
     - N(D) on ``drop_diameter`` (with ``drop_diameter_width``)
   * - ``drop_size_moment``
     - m-3 mm^n
     - M0 ... M7
   * - ``precipitation_rate``
     - mm h-1
     - flux rain rate R
   * - ``liquid_water_content``
     - g m-3
     - LWC
   * - ``reflectivity_factor``
     - mm6 m-3
     - Z
   * - ``radar_reflectivity``
     - dBZ
     - 10 log10 Z
   * - ``number_concentration``
     - m-3
     - M0
   * - ``mass_weighted_mean_diameter``
     - mm
     - Dm
   * - ``mass_spectrum_width``
     - mm
     - sigma_m (a standard deviation; 0.50.0 stored the variance)
   * - ``normalized_intercept_parameter``
     - m-3 mm-1
     - Nw
   * - ``maximum_drop_diameter``
     - mm
     - centre of the largest class with drops
   * - ``mean_fall_speed``
     - m s-1
     - count-weighted mean velocity-class centre
   * - ``drop_count``
     - 1
     - filtered drops
   * - ``raw_drop_count``
     - 1
     - particles before the filter
   * - ``telegram_count``
     - 1
     - telegrams used in the minute (sensor status at most ``max_sensor_status``)
   * - ``sample_duration``
     - s
     - sum of the retained telegram sampling intervals
   * - ``raw_spectrum`` (optional)
     - 1
     - per-minute raw counts, ``include_spectrum=True``

Example
-------

.. code-block:: python

   from pathlib import Path

   import gv_tools

   inputs = Path("input/parsivel").resolve()
   day = inputs / "2026/08/10"
   nxt = inputs / "2026/08/11"
   ds = gv_tools.io.read_parsivel(
       [day, nxt], start_date="2026-08-10", end_date="2026-08-10",
       classes="ott", fall_speed="measured",
   )
   sampled = ds.where(ds.telegram_count > 0)
