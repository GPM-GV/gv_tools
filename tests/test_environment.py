from gv_tools.environment import dependency_report


def test_required_dependency_report_has_stable_fields():
    report = dependency_report(("required",))
    assert {item["package"] for item in report} == {"numpy", "pandas", "python-dateutil", "xarray"}
    assert all(set(item) == {
        "group", "package", "minimum", "installed", "available", "compatible"
    } for item in report)
    assert next(item for item in report if item["package"] == "numpy")["minimum"] == "1.24"
    assert all(item["compatible"] for item in report)


def test_numpy_exclusive_upper_bound(monkeypatch):
    from gv_tools import environment

    monkeypatch.setattr(environment, "version", lambda package: "2.5.0")
    numpy = next(row for row in dependency_report(("required",)) if row["package"] == "numpy")
    assert numpy["available"] and not numpy["compatible"]
