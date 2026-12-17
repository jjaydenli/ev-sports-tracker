from core import pipeline_timing
from core.pipeline_timing import PipelineTimer


def test_timing_keeps_each_scrape_and_sums_the_other_stages(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(pipeline_timing.time, "perf_counter", lambda: clock[0])
    timer = PipelineTimer()
    for label, ended, detail in (
        ("betr auth", 0.2, None),
        ("scrape NBA", 1.7, lambda: "Betr 1.4s"),
        ("normalize", 1.8, None),
        ("match and price", 2.0, None),
    ):
        with timer.stage(label, detail):
            clock[0] = ended

    assert timer.format_summary(total=2.0).splitlines() == [
        "timing",
        "scrape NBA   1.50s  ███████████████       Betr 1.4s",
        "processing   0.50s  █████",
    ]
