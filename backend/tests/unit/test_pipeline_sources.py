from config.pipeline_sources import SOURCE_TO_PLATFORM
from parsers.normalize import PLATFORM_CONFIG, SOURCE_TO_MASTER, SOURCE_TO_NORMALIZED


def test_every_source_maps_to_the_platform_that_reads_and_writes_its_files():
    problems = []
    for source, platform in SOURCE_TO_PLATFORM.items():
        files = PLATFORM_CONFIG[platform][:2]
        if files != (SOURCE_TO_MASTER[source], SOURCE_TO_NORMALIZED[source]):
            problems.append(f"{source} maps to {platform}, which uses {files}")
    assert not problems, problems
