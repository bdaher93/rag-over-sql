#!/bin/bash
# Waits for SQL Server, then loads the demo database once. Runs in the mssql-init container.
set -e
SQLCMD=/opt/mssql-tools18/bin/sqlcmd
for i in $(seq 1 60); do
  if $SQLCMD -C -S mssql -U sa -P "$MSSQL_SA_PASSWORD" -Q "SELECT 1" >/dev/null 2>&1; then break; fi
  echo "waiting for SQL Server ($i)..."; sleep 2
done
seeded=$($SQLCMD -C -S mssql -U sa -P "$MSSQL_SA_PASSWORD" -h -1 -W -Q "SET NOCOUNT ON; SELECT CASE WHEN OBJECT_ID('SalesDemo.sales.OrderLine') IS NULL THEN 0 ELSE 1 END")
if [ "$(echo "$seeded" | tr -d '[:space:]')" = "1" ]; then
  echo "SalesDemo already loaded."
  exit 0
fi
echo "Loading SalesDemo..."
$SQLCMD -C -b -S mssql -U sa -P "$MSSQL_SA_PASSWORD" -i /demo/01_sales_demo.sql
echo "SalesDemo loaded."
