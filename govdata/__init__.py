"""A small governed data layer: a catalog of datasets and metrics with owners and definitions, read-only access,
quality checks and lineage. The demos' agents read data only through it."""
from .catalog import DATASETS, METRICS, describe_dataset, get_metric, list_datasets  # noqa: F401
from .store import quality_checks, query, records, table  # noqa: F401
