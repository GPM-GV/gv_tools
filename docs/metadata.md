# Metadata contract

Normalized adapter Datasets validated by `gv_tools.products.validate_product`
must identify their instrument, deployment, processing, and time reference.
The contract requires these global attributes.

- `instrument_id`, `instrument_type`, and `site_id`
- `processing_level`
- `processing_software` and `processing_software_version`
- `processing_time` and `source`
- `time_reference`, which must be `UTC`

Recommended deployment fields include manufacturer, model, serial number,
latitude, longitude, altitude, campaign, and source timezone. Variables must
include `units` and `long_name`; `source_field` records the input name when a
field has been normalized.

Times are represented by a sorted, unique `datetime64` coordinate. NumPy
`datetime64` does not carry a timezone, so `time_reference=UTC` is mandatory.

2DVD drop records use timezone-naive timestamps because their source format
does not identify the timezone. Py-ART volumes, MRR NetCDF data, gauge tables,
and raw adapter products retain their own format-specific metadata. Inspect
their reader documentation before combining time series from different sources.

