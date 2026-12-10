"""Jupyter controls for selecting real observations from the GV archive."""
from html import escape
from pathlib import Path

import ipywidgets as widgets

from archive_catalog import ArchiveCatalog
from archive_quicklook import DEFAULT_UNITS, time_period


class QuicklookControls:
    """Discover sources on selection and generate daily figures on demand."""

    def __init__(self, root, render_day, preferred="2026-12-07", radar_file=None):
        self.root = Path(root)
        self.render_day = render_day
        self.preferred = preferred
        self.catalog = ArchiveCatalog(root, radar_file)
        self._loading = False
        self.days = []
        self.outputs = []
        self.observations = None
        style = {"description_width": "85px"}
        self.instrument = widgets.Dropdown(description="Instrument", options=list(DEFAULT_UNITS), style=style)
        self.station = widgets.Dropdown(description="Station", style=style)
        self.start_date = widgets.Dropdown(description="Start date", style=style)
        self.end_date = widgets.Dropdown(description="End date", style=style)
        self.start_time = widgets.TimePicker(description="Start time", value=None, step=60, style=style)
        self.end_time = widgets.TimePicker(description="End time", value=None, step=60, style=style)
        self.radar_file = widgets.Text(description="Radar file", value=str(radar_file or ""),
                                       placeholder="Volume filename, then click Refresh archive", style=style)
        self.refresh = widgets.Button(description="Refresh archive")
        self.generate = widgets.Button(description="Generate quicklook", button_style="primary",
                                       layout=widgets.Layout(width="auto"))
        self.coverage = widgets.HTML()
        self.selection = widgets.HTML()
        self.result = widgets.HTML()
        self.preview = widgets.Image(format="png", layout=widgets.Layout(max_width="900px", width="100%"))
        self.preview.layout.display = "none"
        self.view = widgets.VBox([
            widgets.HBox([self.instrument, self.station]), self.radar_file, self.refresh,
            self.coverage, widgets.HBox([self.start_date, self.end_date]),
            widgets.HBox([self.start_time, self.end_time]), self.selection, self.generate,
            self.result, self.preview,
        ])
        self.instrument.observe(self._load_stations, names="value")
        self.station.observe(self._load_dates, names="value")
        for control in (self.start_date, self.end_date, self.start_time, self.end_time):
            control.observe(self._selection_changed, names="value")
        self.radar_file.observe(self._radar_path_changed, names="value")
        self.refresh.on_click(self._refresh)
        self.generate.on_click(self.run)
        self._load_stations()

    def show(self):
        """Display the controls and reconnect once if the browser drops their models."""
        import asyncio
        from IPython.display import Markdown, display
        from ipywidgets.comm import get_comm_manager

        output = display(self.view, display_id=True)

        def disconnected(_message):
            output.update(Markdown(
                "**Archive menus disconnected.** Reload the browser tab and run all cells. "
                "To generate a figure directly, set `USE_DROPDOWNS = False` and run all cells."
            ))

        def reconnect():
            # Open children first so the browser can resolve the parent models' references.
            def restore(widget):
                for child in (*getattr(widget, "children", ()), getattr(widget, "layout", None),
                              getattr(widget, "style", None)):
                    if isinstance(child, widgets.Widget):
                        restore(child)
                if widget.model_id not in get_comm_manager().comms:
                    widget.comm = None
                    widget.open()

            restore(self.view)
            self.view.comm.on_close(disconnected)
            output.update(self.view)

        def retry(_message):
            # The browser may close every child in the same batch as the container.
            asyncio.get_running_loop().call_later(1, reconnect)

        self.view.comm.on_close(retry)

    def _refresh(self, *_):
        self.catalog = ArchiveCatalog(self.root, self.radar_file.value.strip() or None)
        self._load_stations()

    def _radar_path_changed(self, *_):
        if self.instrument.value == "Scanning radar":
            self.generate.disabled = True
            self.selection.value = "Click Refresh archive to read the selected volume."
            self._clear_result()

    def _clear_result(self):
        self.outputs = []
        self.observations = None
        self.result.value = ""
        self.preview.value = b""
        self.preview.layout.display = "none"

    def _load_stations(self, *_):
        instrument = self.instrument.value
        self._loading = True
        self.generate.disabled = True
        self.radar_file.layout.display = "" if instrument == "Scanning radar" else "none"
        self.coverage.value = "Reading station files…"
        old = self.station.value
        try:
            stations = self.catalog.units(instrument)
            self.station.options = stations
            if stations:
                default = DEFAULT_UNITS[instrument]
                self.station.value = old if old in stations else default if default in stations else stations[0]
        except (OSError, ValueError, ImportError) as exc:
            self.station.options = []
            self._set_dates([])
            self.coverage.value = escape(str(exc))
            self._loading = False
            self._selection_changed()
            return
        finally:
            self._loading = False
        self._load_dates()

    def _set_dates(self, days):
        self.days = list(days)
        for menu, label in ((self.start_date, "None (first available)"), (self.end_date, "None (last available)")):
            menu.options = [(label, None)] + [(day, day) for day in self.days]
            if self.days:
                day = self.preferred if self.preferred in self.days else self.days[-1]
                menu.index = self.days.index(day) + 1
            else:
                menu.index = 0
            menu.disabled = not self.days

    def _load_dates(self, *_):
        if self._loading:
            return
        self._loading = True
        unit = self.station.value
        try:
            days = self.catalog.dates(self.instrument.value, unit) if unit else []
            self._set_dates(days)
            if days:
                self.coverage.value = f"{len(days):,} available dates for {escape(unit)}, {days[0]} through {days[-1]}."
            elif self.instrument.value == "Scanning radar":
                self.coverage.value = "Enter a radar volume filename and click Refresh archive."
            else:
                self.coverage.value = f"No matching files found under {escape(str(self.root))}."
        except (OSError, ValueError, ImportError) as exc:
            self._set_dates([])
            self.coverage.value = escape(str(exc))
        finally:
            self._loading = False
        self._selection_changed()

    def selected_dates(self):
        first, last = self.start_date.value, self.end_date.value
        return [day for day in self.days if (first is None or first <= day) and (last is None or day <= last)]

    def _clock_bounds(self):
        start, end = self.start_time.value, self.end_time.value
        return (start.strftime("%H:%M") if start else "00:00", end.strftime("%H:%M") if end else "24:00")

    def _selection_changed(self, *_):
        if self._loading:
            return
        self._clear_result()
        days = self.selected_dates()
        self.generate.disabled = True
        if (self.instrument.value == "Scanning radar"
                and (self.radar_file.value.strip() or None) != self.catalog.radar_file):
            self.selection.value = "Click Refresh archive to read the selected volume."
            return
        if not days:
            self.selection.value = "Choose an available date range." if self.days else ""
            return
        begin, finish = self._clock_bounds()
        try:
            time_period(days[0], begin, finish)
        except ValueError as exc:
            self.selection.value = escape(str(exc))
            return
        self.generate.disabled = False
        self.generate.description = "Generate quicklook" if len(days) == 1 else f"Generate {len(days):,} quicklooks"
        self.selection.value = f"{len(days):,} selected day(s), {begin}–{finish} each day."

    def run(self, *_):
        if self.generate.disabled:
            return
        self.generate.disabled = True
        self._clear_result()
        days = self.selected_dates()
        begin, finish = self._clock_bounds()
        errors = []
        try:
            for number, day in enumerate(days, start=1):
                self.result.value = f"Reading {day} ({number:,} of {len(days):,})…"
                try:
                    data, path = self.render_day(self.instrument.value, self.station.value, day, begin, finish,
                                                 self.catalog.radar_file)
                except (OSError, ValueError, KeyError) as exc:
                    errors.append(f"{day} — {escape(str(exc))}")
                    continue
                self.outputs.append(path)
                self.observations = data
            parts = []
            if self.outputs:
                path = self.outputs[-1]
                self.preview.value = path.read_bytes()
                self.preview.layout.display = ""
                parts.append(f"Saved {len(self.outputs):,} quicklook(s). Showing {escape(str(path))}.")
            if errors:
                parts.append(f"<details open><summary>{len(errors):,} day(s) without a plot</summary>"
                             + "<br>".join(errors) + "</details>")
            self.result.value = "<br>".join(parts)
        finally:
            self.generate.disabled = False
