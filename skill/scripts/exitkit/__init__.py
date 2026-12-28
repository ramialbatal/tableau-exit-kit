"""Tableau Exit Kit: shared code for the pipeline scripts."""

TOOL_VERSION = "0.6.4"

# Version of the inventory.json layout. Bump on any change a later stage
# would have to know about.
INVENTORY_SCHEMA_VERSION = 2

# Tableau's own two fields: which measure a value belongs to, and the value.
MEASURE_NAMES, MEASURE_VALUES = ":Measure Names", "Multiple Values"
