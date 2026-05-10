from flask import Flask, render_template
from flask_socketio import SocketIO
import paho.mqtt.client as mqtt
import json

app = Flask(__name__)
# Explicitly use threading mode so external MQTT threads can emit socket messages safely
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

@app.route('/')
def index():
    return render_template('index.html')

# MQTT setup (with *args to handle paho-mqtt v1 and v2 interchangeably)
def on_connect(client, userdata, flags, rc, *args):
    if rc == 0:
        print("✅ MQTT Connected to Broker successfully!")
        client.subscribe("power/data")
    else:
        print("❌ MQTT Connection failed with code", rc)

def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode())
        print("🟢 Received Data:", data)
        # Safely emit the data to the web frontend from this background MQTT thread
        socketio.emit('new_data', data)
    except Exception as e:
        print("⚠️ Error processing MQTT message:", e)

print("Starting MQTT Client...")
# Handle paho-mqtt version differences safely
try:
    mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
except AttributeError:
    mqtt_client = mqtt.Client()

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

try:
    mqtt_client.connect("localhost", 1883, 60)
    mqtt_client.loop_start()
except Exception as e:
    print("⚠️ Could not connect to Mosquitto. Make sure it is running on port 1883!")
    print(e)

if __name__ == "__main__":
    print("🚀 Dashboard server is starting on http://localhost:5000")
    # use_reloader=False prevents double MQTT thread loops from starting
    socketio.run(app, debug=True, use_reloader=False)