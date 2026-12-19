# Alembic migrations

The baseline revision creates the Phase 2 master-data schema. It uses
latitude/longitude numeric columns rather than requiring PostGIS at migration
time; a PostGIS geography column can be added later for spatial indexing.
