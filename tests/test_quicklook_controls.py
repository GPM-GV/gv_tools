"""Regression coverage for dependent archive menus and open date bounds."""
from pathlib import Path

import pytest


@pytest.fixture
def helpers(monkeypatch):
    pytest.importorskip("ipywidgets")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "examples"))
    import quicklook_controls
    return quicklook_controls


def test_archive_choices_and_open_ranges(tmp_path, helpers):
    for day, station, field in [("05", "PIERS0001", "TB"), ("07", "PIERS0001", "TB"),
                                ("09", "PIERS0001", "TB"), ("07", "PIERS0002", "WX")]:
        folder = tmp_path / "PIERS_Gauges_Daily" / station / "2026/12" / day
        folder.mkdir(parents=True)
        (folder / f"{station}_{field}_202612{day}_daily.csv").touch()
    rendered = []
    def render(instrument, unit, day, start, end, radar):
        rendered.append((day, start, end))
        path = tmp_path / f"{day}.png"
        path.write_bytes(b"preview")
        return day, path

    panel = helpers.QuicklookControls(tmp_path, render)
    assert panel.generate.disabled
    panel.instrument.value = "PIERS gauge"
    assert panel.station.options == ("PIERS0001",)
    assert panel.selected_dates() == ["2026-12-07"]
    panel.start_date.index = 0
    assert panel.selected_dates() == ["2026-12-05", "2026-12-07"]
    panel.end_date.index = 0
    assert len(panel.selected_dates()) == 3
    panel.generate.click()
    assert rendered == [(f"2026-12-{d}", "00:00", "24:00") for d in ("05", "07", "09")]
    panel.start_date.value = "2026-12-09"
    assert panel.selected_dates() == ["2026-12-09"]
    panel.end_date.value = "2026-12-05"
    assert panel.generate.disabled
    panel.instrument.value = "R.M. Young"
    assert panel.station.options == ("PIERS0002",)
    assert panel.selected_dates() == ["2026-12-07"]
    assert not panel.outputs


def test_catalog_only_lists_readable_archive_layouts(tmp_path, helpers):
    def touch(name, text=""):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    touch("RM60/RM60-1/2026/12/07/logger.csv", "latitude=1,longitude=2\ntime,x\n20261207000001,0\n")
    touch("RM60/RM60-1/2026/12/08/logger.csv", "time,x\n")
    touch("apu/apu07/202612/apu07_2026120704.zip")
    touch("apu/apu07/202612/apu07_2026120899.zip")
    touch("mrr/mrr2-02/NetCDF/202612/1207.ave.nc.zip")
    touch("mrr/mrrpro-01/NetCDF/202612/20261207/20261207_000000.nc.zip")
    touch("mrr/mrrpro-01/NetCDF/202612/20261208/20261208.log.zip")
    touch("2dvd/2dvd_sn37/ascii/V26341.drops.zip")
    touch("2dvd/2dvd_sn37/ascii/V26342.dsd.zip")
    catalog = helpers.ArchiveCatalog(tmp_path)
    for key, unit in [("RM60", "RM60-1"), ("APU Parsivel", "apu07"), ("MRR2", "mrr2-02"),
                      ("MRRPro", "mrrpro-01"), ("2DVD", "2dvd_sn37")]:
        assert catalog.units(key) == [unit]
        assert catalog.dates(key, unit) == ["2026-12-07"]
