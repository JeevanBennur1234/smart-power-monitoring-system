from influxdb_client import InfluxDBClient
import pandas as pd

url = "http://localhost:8086"
token = "3Lc8wHh75mvTmzTwbQ6At4T7TIHLwm9BaC7EuhPV8RaHHfuKJu8W1GDuC1H5Qpl167BMnSpU9qRj79o-L3Nfyw=="
org = "iot_project"
bucket = "power_data"

client = InfluxDBClient(url=url, token=token, org=org)

query_api = client.query_api()

query = f'''
from(bucket: "{bucket}")
  |> range(start: -10m)
  |> filter(fn: (r) => r._measurement == "power")
'''

tables = query_api.query(query)

data = []

for table in tables:
    for record in table.records:
        data.append({
            "time": record.get_time(),
            "field": record.get_field(),
            "value": record.get_value()
        })

df = pd.DataFrame(data)

print(df.head())
df.to_csv("power_data.csv", index=False)

df_pivot = df.pivot(index="time", columns="field", values="value")
df_pivot = df_pivot.reset_index()

# sort by time
df_pivot = df_pivot.sort_values("time")

print(df_pivot.head())

df_pivot.to_csv("clean_power_data.csv", index=False)