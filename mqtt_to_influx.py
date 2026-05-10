import json
import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point, WritePrecision

# 🔴 REPLACE THESE WITH YOUR VALUES
url = "http://localhost:8086"
token = "3Lc8wHh75mvTmzTwbQ6At4T7TIHLwm9BaC7EuhPV8RaHHfuKJu8W1GDuC1H5Qpl167BMnSpU9qRj79o-L3Nfyw=="
org = "iot_project"
bucket = "power_data"

client_influx = InfluxDBClient(url=url, token=token, org=org)
write_api = client_influx.write_api()

def on_connect(client, userdata, flags, rc):
    print("Connected to MQTT")
    client.subscribe("power/data")

def on_message(client, userdata, msg):
    data = json.loads(msg.payload.decode())

    point = (
        Point("power")
        .field("voltage", data["voltage"])
        .field("current", data["current"])
        .field("power", data["power"])
    )

    write_api.write(bucket=bucket, org=org, record=point)
    print("Saved to DB:", data)

mqtt_client = mqtt.Client()
mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

mqtt_client.connect("localhost", 1883, 60)
mqtt_client.loop_forever()