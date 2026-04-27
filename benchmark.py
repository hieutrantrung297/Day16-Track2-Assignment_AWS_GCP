import time
import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score, accuracy_score, f1_score, precision_score, recall_score
import xgboost as xgb

DATA_PATH = "/home/ec2-user/ml-benchmark/creditcard.csv"

# Load data
t0 = time.time()
df = pd.read_csv(DATA_PATH)
load_time = time.time() - t0

X = df.drop("Class", axis=1)
y = df["Class"]

X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)

# Train
dtrain = xgb.DMatrix(X_train, label=y_train)
dtest  = xgb.DMatrix(X_test,  label=y_test)

params = {
    "objective":        "binary:logistic",
    "eval_metric":      "auc",
    "scale_pos_weight": (y_train == 0).sum() / (y_train == 1).sum(),
    "max_depth":        6,
    "eta":              0.1,
    "seed":             42,
}

evals_result = {}
t1 = time.time()
model = xgb.train(
    params,
    dtrain,
    num_boost_round=500,
    evals=[(dtest, "test")],
    early_stopping_rounds=20,
    evals_result=evals_result,
    verbose_eval=False,
)
train_time = time.time() - t1

# Evaluate
y_prob = model.predict(dtest)
y_pred = (y_prob >= 0.5).astype(int)

auc       = roc_auc_score(y_test, y_prob)
accuracy  = accuracy_score(y_test, y_pred)
f1        = f1_score(y_test, y_pred)
precision = precision_score(y_test, y_pred)
recall    = recall_score(y_test, y_pred)

# Inference latency (1 row)
single = xgb.DMatrix(X_test.iloc[[0]])
t2 = time.time()
for _ in range(100):
    model.predict(single)
latency_1row = (time.time() - t2) / 100 * 1000  # ms

# Inference throughput (1000 rows)
batch = xgb.DMatrix(X_test.iloc[:1000])
t3 = time.time()
model.predict(batch)
throughput_time = (time.time() - t3) * 1000  # ms

# Report
print("\n" + "=" * 45)
print(f"{'Metric':<30} {'Kết quả':>12}")
print("=" * 45)
print(f"{'Thời gian load data':<30} {load_time:>10.3f}s")
print(f"{'Thời gian training':<30} {train_time:>10.3f}s")
print(f"{'Best iteration':<30} {model.best_iteration:>12}")
print(f"{'AUC-ROC':<30} {auc:>12.4f}")
print(f"{'Accuracy':<30} {accuracy:>12.4f}")
print(f"{'F1-Score':<30} {f1:>12.4f}")
print(f"{'Precision':<30} {precision:>12.4f}")
print(f"{'Recall':<30} {recall:>12.4f}")
print(f"{'Inference latency (1 row)':<30} {latency_1row:>9.3f}ms")
print(f"{'Inference throughput (1000 rows)':<30} {throughput_time:>9.3f}ms")
print("=" * 45)
