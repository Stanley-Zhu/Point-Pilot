# Liquibase for local migrations and CI. Pinned, so laptop and CI run the same version.
# Liquibase 5.0+ ships without database drivers, so add the Postgres JDBC driver here.
FROM liquibase/liquibase:5.0.3

RUN lpm add postgresql --global
