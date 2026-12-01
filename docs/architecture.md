# Architecture

GV Tools separates instrument-specific decoding from scientific products:

```text
raw files -> reader/adapter -> pandas or xarray object -> user analysis/output
```

Surface instrument adapters implement a shared decoding contract and may
partition their results by ISO date internally. Their `gv_tools.io` wrappers
select compatible input files, construct metadata, and merge compatible
partitions. Radar, MRR, gauges, and 2DVD have separate readers that preserve
their native product structures. The corresponding reader and plotting
references document interfaces that differ by instrument.

The Parsivel adapter calls the decoder bundled with GV Tools
(`gv_tools._parsivel`). The decoder streams every file and archive member in
memory, keys telegrams by their own time stamps (so a telegram is counted once
and lands in its own UTC day whatever file it is in), and holds only about two
days of telegrams at a time. `read_raw()` returns a typed `RawParsivelProduct`;
`read()` normalizes its parameter, DSD, and moment tables (and, on request,
the raw per-minute spectrum) into one dataset. Instrument-aware discovery
prevents files for another APU or PIERS platform from contributing dates.

The RM Young AIO adapter natively decodes PIERS `WX` packet files. Its
`read_raw()` method exposes a typed pandas product and source accounting, while
`read()` produces normalized daily partitions that `gv_tools.io.read_aio()`
merges chronologically for the user.

The Met One AIO adapter independently decodes monthly `AIO_SITE_YYYYMM.dat`
files. It validates the filename month against each year/Julian-day/HHMM row
(an `HHMM` of 2400 is 00:00 of the next day) and exposes the same
raw-versus-normalized workflow and ingest accounting.

The normalized adapter product uses `source` to describe the type of input.
Its `source_files` provenance lists basenames. Raw and native-format readers
document their own metadata.

MRR2 and MRRPro use a separate `gv_tools.io.read_mrr()` regime. MRR files
are already scientific NetCDF products, so they do not pass through a surface
instrument adapter or the scanning-radar Py-ART route. The reader identifies
MRR2, native MRRPro, and C. Williams post-processed MRRPro from the dataset
schema, normalizes MRR2 Unix timestamps, records the detected model, and
returns the native multidimensional `xarray.Dataset`. Multi-file inputs are
loaded, sorted, de-duplicated, and concatenated along time without Dask.

Scientific readers return data in memory or retain xarray's file-backed
behavior as described in their reference. Figure functions use the caller's
filename. Upper-air downloads save files to the selected directory. Lazy
top-level imports keep the dependency checker usable with optional libraries
absent.

## Adding an instrument

1. Add a module under `gv_tools.adapters`.
2. Subclass `InstrumentAdapter`.
3. Convert source timestamps to the normalized UTC `time` coordinate.
4. Apply `InstrumentMetadata` and processing provenance.
5. Call `validate_product()` before returning.
6. Register the adapter and add unit tests using a small representative fixture.

Radars, profiles, spectra, and surface time series may have different dimensions.
Only their identity, time, provenance, variable metadata, and QC conventions are
shared.

Radar volumes use the public `gv_tools.io.read_radar()` entry point because Py-ART's
`Radar` object preserves sweep, ray, gate, and instrument metadata. The ingest
inspects the file signature to choose a reader. A single-file call returns
one volume. Multiple inputs return a list. Gzip, bzip2, and single-file ZIP
compression are supported.

MRR retains the vertical profile's time and range coordinates in xarray.
