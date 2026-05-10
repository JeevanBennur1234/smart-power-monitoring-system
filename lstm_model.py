# ============================================================
#  lstm_model.py
#  LSTM time-series model for power consumption forecasting
#
#  What it does:
#    - Trains LSTM on historical power readings
#    - Predicts next hour's consumption
#    - Saves trained model to models/lstm_model.h5
#    - Shows prediction vs actual graph info
#
#  Run: python lstm_model.py
#  Requires: pip install tensorflow pandas numpy scikit-learn joblib
#
#  NOTE: Needs at least 100 rows of data in CSV
#        Run esp32_simulator.py for ~10 minutes to generate data
# ============================================================

import os
import numpy as np
import pandas as pd
import joblib
from datetime import datetime

os.makedirs("models", exist_ok=True)

# ── Try importing TensorFlow ──────────────────────────────────
try:
    import tensorflow as tf
    from tensorflow.keras.models import Sequential, load_model
    from tensorflow.keras.layers import LSTM, Dense, Dropout
    from tensorflow.keras.callbacks import EarlyStopping, ModelCheckpoint
    TF_OK = True
    print(f"[OK] TensorFlow {tf.__version__} loaded")
except ImportError:
    TF_OK = False
    print("[WARN] TensorFlow not installed.")
    print("  → Run: pip install tensorflow")
    print("  → Continuing with mock training for demonstration...")

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error

# ── Config ────────────────────────────────────────────────────
MODEL_PATH     = "models/lstm_model.h5"
SCALER_PATH    = "models/scaler_lstm.pkl"
DATA_CSV       = "clean_power_data.csv"
SEQUENCE_LEN   = 10     # use last 10 readings to predict next
EPOCHS         = 30     # increase for better accuracy
BATCH_SIZE     = 16
TEST_SPLIT     = 0.2    # 20% for testing


# ============================================================
#  LOAD AND PREPARE DATA
# ============================================================
def load_data():
    # Try different CSV files in order of preference
    for csv_file in ["clean_power_data.csv", "simulator_data.csv", "power_data.csv"]:
        if os.path.exists(csv_file):
            print(f"[DATA] Loading: {csv_file}")
            df = pd.read_csv(csv_file)
            break
    else:
        print("[ERROR] No CSV data file found!")
        print("  → Run esp32_simulator.py for 5-10 minutes first")
        return None

    print(f"[DATA] Rows loaded: {len(df)}")
    print(f"[DATA] Columns: {df.columns.tolist()}")

    # Extract power column
    if "power" not in df.columns:
        print(f"[ERROR] No 'power' column in CSV")
        print(f"  Available columns: {df.columns.tolist()}")
        return None

    df["power"] = pd.to_numeric(df["power"], errors="coerce")
    df = df.dropna(subset=["power"])

    if len(df) < SEQUENCE_LEN + 5:
        print(f"[ERROR] Not enough data: {len(df)} rows (need at least {SEQUENCE_LEN + 5})")
        print(f"  → Run esp32_simulator.py for longer to collect more data")
        return None

    print(f"[DATA] Clean rows: {len(df)}")
    print(f"[DATA] Power range: {df['power'].min():.1f}W - {df['power'].max():.1f}W")
    print(f"[DATA] Power mean : {df['power'].mean():.1f}W")

    return df["power"].values.reshape(-1, 1)


# ============================================================
#  CREATE SEQUENCES FOR LSTM
# ============================================================
def create_sequences(data_scaled, seq_len):
    """
    Convert flat array into (input_sequence, next_value) pairs.
    Example with seq_len=3: [1,2,3,4,5] →
      X=[[1,2,3],[2,3,4]]  y=[4,5]
    """
    X, y = [], []
    for i in range(seq_len, len(data_scaled)):
        X.append(data_scaled[i - seq_len:i, 0])
        y.append(data_scaled[i, 0])
    return np.array(X), np.array(y)


# ============================================================
#  BUILD LSTM MODEL
# ============================================================
def build_model(seq_len):
    model = Sequential([
        # First LSTM layer - return_sequences=True passes output to next LSTM
        LSTM(64, input_shape=(seq_len, 1), return_sequences=True),
        Dropout(0.2),   # prevents overfitting

        # Second LSTM layer
        LSTM(32, return_sequences=False),
        Dropout(0.2),

        # Output layer - predicts single next value
        Dense(1),
    ])

    model.compile(
        optimizer = "adam",
        loss      = "mse",           # mean squared error
        metrics   = ["mae"],         # mean absolute error shown during training
    )
    return model


# ============================================================
#  MAIN TRAINING FUNCTION
# ============================================================
def train():
    print("\n" + "=" * 55)
    print("  LSTM Power Consumption Forecaster")
    print("=" * 55)

    # ── Load data ─────────────────────────────────────────────
    data = load_data()
    if data is None:
        return False

    # ── Normalize data to 0-1 range ───────────────────────────
    # LSTM trains better on normalized data
    scaler = MinMaxScaler(feature_range=(0, 1))
    data_scaled = scaler.fit_transform(data)

    # Save scaler - needed later for prediction
    joblib.dump(scaler, SCALER_PATH)
    print(f"[OK] Scaler saved: {SCALER_PATH}")

    # ── Create sequences ──────────────────────────────────────
    X, y = create_sequences(data_scaled, SEQUENCE_LEN)
    X = X.reshape(X.shape[0], X.shape[1], 1)  # LSTM needs 3D input

    print(f"[DATA] Sequences created: {X.shape[0]}")
    print(f"[DATA] X shape: {X.shape}  y shape: {y.shape}")

    # ── Train / test split ────────────────────────────────────
    split_idx = int(len(X) * (1 - TEST_SPLIT))
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]

    print(f"\n[SPLIT] Training samples: {len(X_train)}")
    print(f"[SPLIT] Testing samples : {len(X_test)}")

    if not TF_OK:
        print("\n[MOCK] TensorFlow not available — showing what would happen:")
        print(f"  Would train LSTM({64} units) for {EPOCHS} epochs")
        print(f"  Would save to: {MODEL_PATH}")
        print("\n  Install TensorFlow: pip install tensorflow")
        return False

    # ── Build and train ───────────────────────────────────────
    print(f"\n[TRAIN] Building LSTM model...")
    model = build_model(SEQUENCE_LEN)
    model.summary()

    # Early stopping - stop if validation loss doesn't improve
    callbacks = [
        EarlyStopping(
            monitor  = "val_loss",
            patience = 5,           # stop after 5 epochs with no improvement
            restore_best_weights = True,
        ),
        ModelCheckpoint(
            filepath     = MODEL_PATH,
            save_best_only = True,
            monitor      = "val_loss",
        ),
    ]

    print(f"\n[TRAIN] Training for up to {EPOCHS} epochs...")
    history = model.fit(
        X_train, y_train,
        epochs          = EPOCHS,
        batch_size      = BATCH_SIZE,
        validation_split = 0.1,    # 10% of train for validation
        callbacks       = callbacks,
        verbose         = 1,
    )

    # ── Evaluate on test set ──────────────────────────────────
    print("\n[EVAL] Evaluating on test data...")
    y_pred_scaled = model.predict(X_test, verbose=0)

    # Inverse transform to get actual watt values
    y_pred = scaler.inverse_transform(y_pred_scaled)
    y_true = scaler.inverse_transform(y_test.reshape(-1, 1))

    mae  = mean_absolute_error(y_true, y_pred)
    rmse = np.sqrt(mean_squared_error(y_true, y_pred))

    print(f"\n[RESULTS]")
    print(f"  MAE  (Mean Absolute Error) : {mae:.2f} W")
    print(f"  RMSE (Root Mean Sq Error)  : {rmse:.2f} W")
    print(f"\n  Interpretation:")
    print(f"  On average, predictions are off by ±{mae:.1f}W")

    # Show a few sample predictions
    print(f"\n[SAMPLES] Actual vs Predicted (Watts):")
    print(f"  {'Actual':>10s}  {'Predicted':>10s}  {'Error':>8s}")
    print(f"  {'-'*32}")
    for i in range(min(8, len(y_true))):
        err = y_pred[i][0] - y_true[i][0]
        print(f"  {y_true[i][0]:10.1f}  {y_pred[i][0]:10.1f}  {err:+8.1f}")

    print(f"\n[SAVED] Model saved to: {MODEL_PATH}")
    print(f"[SAVED] Scaler saved to: {SCALER_PATH}")
    return True


# ============================================================
#  PREDICT NEXT VALUE (use after training)
# ============================================================
def predict_next(recent_readings_watts: list) -> float:
    """
    Given last SEQUENCE_LEN power readings (in Watts),
    returns predicted next reading in Watts.

    Usage:
        from lstm_model import predict_next
        next_w = predict_next([180, 195, 210, 185, ...])  # 10 values
    """
    if not TF_OK:
        return sum(recent_readings_watts) / len(recent_readings_watts)  # fallback: mean

    if not os.path.exists(MODEL_PATH) or not os.path.exists(SCALER_PATH):
        raise FileNotFoundError(
            f"Model files not found. Run: python lstm_model.py\n"
            f"Expected: {MODEL_PATH} and {SCALER_PATH}"
        )

    model  = load_model(MODEL_PATH)
    scaler = joblib.load(SCALER_PATH)

    arr    = np.array(recent_readings_watts[-SEQUENCE_LEN:]).reshape(-1, 1)
    scaled = scaler.transform(arr)
    X      = scaled.reshape(1, SEQUENCE_LEN, 1)

    pred_scaled = model.predict(X, verbose=0)
    pred_watts  = scaler.inverse_transform(pred_scaled)[0][0]

    return float(pred_watts)


# ============================================================
#  ENTRY POINT
# ============================================================
if __name__ == "__main__":
    success = train()
    if success:
        print("\n[DONE] LSTM training complete!")
        print(f"[NEXT] You can now use predict_next() in other scripts:")
        print(f"  from lstm_model import predict_next")
        print(f"  predicted_w = predict_next([180, 195, 210, ...])  # 10 values")
    else:
        print("\n[DONE] Training skipped — see messages above for what to fix")
