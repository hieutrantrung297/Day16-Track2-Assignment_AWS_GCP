# LAB 16: Cloud AI Environment Setup trên GCP — Hướng dẫn Thực tế

Hướng dẫn này được viết lại dựa trên quá trình thực hành thực tế, bao gồm các lỗi thường gặp và cách xử lý.

**Mục tiêu:** Triển khai hạ tầng GCP hoàn chỉnh (VPC, Cloud NAT, CPU Node, Cloud Load Balancer) bằng Terraform, sau đó chạy benchmark ML (XGBoost/LightGBM) trên instance CPU.

---

## Kiến trúc tổng quan

```
Internet
    │
    ▼
[External HTTP Load Balancer - port 80]   ← nhận API request từ ngoài
    │
    ▼
[GPU/CPU Node - Private Subnet]           ← chạy ML workload
    │
    ▼ (Cloud NAT + Cloud Router)
[Internet]                                ← tải packages, dataset
    │
[IAP TCP Tunnel]                          ← SSH vào VM qua gcloud (không cần Bastion)
```

> **Điểm khác biệt với AWS:** GCP dùng **IAP (Identity-Aware Proxy)** thay cho Bastion Host — SSH trực tiếp vào VM private qua `gcloud compute ssh --tunnel-through-iap`, không tốn chi phí VM Bastion.

---

## Bảng lỗi thường gặp

| Lỗi | Nguyên nhân | Cách sửa |
|-----|-------------|----------|
| `Permission 'iam.serviceAccounts.create' denied` | `terraform-sa` thiếu quyền tạo SA | Thêm role `Service Account Admin` cho terraform-sa |
| `Cloud Resource Manager API has not been enabled` | API chưa bật | `gcloud services enable cloudresourcemanager.googleapis.com` |
| `Error 403: projectIamAdmin` | `terraform-sa` thiếu quyền gán IAM cho project | Thêm role `Project IAM Admin` cho terraform-sa |
| `resource not found: common-cu121-debian-11` | Image Deep Learning VM đã bị xóa | Đổi sang `debian-cloud/debian-11` |
| `does not have enough resources — n2-standard-8` | Zone hết tài nguyên | Đổi zone (`us-central1-b`, `us-central1-f`) hoặc đổi machine type |
| `credentials = file("terraform-sa-key.json")` — file not found | File key không nằm trong thư mục Terraform | Dùng biến môi trường `GOOGLE_APPLICATION_CREDENTIALS` thay vì hardcode path |
| `kaggle: command not found` | Kaggle CLI chưa được cài | `pip3 install kaggle && export PATH="$HOME/.local/bin:$PATH"` |

---

## Phần 1: Chuẩn bị tài khoản GCP và IAM

### Bước 1.1: Tạo GCP Project

1. Đăng nhập vào [Google Cloud Console](https://console.cloud.google.com/).
2. Nhấp vào menu chọn Project -> **New Project**.
3. Đặt tên Project (ví dụ: `ai-lab-16-gcp`) và nhấp **Create**.
4. Ghi lại **Project ID** (dạng `ai-lab-16-gcp-494613`) — dùng cho Terraform.
5. Bật **Billing** cho Project.

### Bước 1.2: Kích hoạt các API cần thiết

Mở **Cloud Shell** và chạy toàn bộ lệnh sau một lần (README gốc thiếu `cloudresourcemanager` — cần thiết cho Terraform gán IAM roles):

```bash
gcloud services enable \
  compute.googleapis.com \
  iam.googleapis.com \
  cloudresourcemanager.googleapis.com \
  iap.googleapis.com
```

> **Lỗi thường gặp:** Nếu bỏ qua `cloudresourcemanager.googleapis.com`, Terraform sẽ báo lỗi `Error 403: Cloud Resource Manager API has not been used` khi gán IAM roles cho Service Account.

### Bước 1.3: Tạo Service Account cho Terraform

Nếu dùng tài khoản cá nhân (Owner của Project) thì bỏ qua bước này — đã đủ quyền.

Nếu muốn dùng Service Account riêng cho Terraform (best practice):

**Cách 1 — Qua Cloud Shell (nhanh hơn):**

```bash
PROJECT_ID="your-project-id"

# Tạo Service Account
gcloud iam service-accounts create terraform-sa \
  --display-name="Terraform Service Account" \
  --project=$PROJECT_ID

# Cấp các role cần thiết (4 role — đủ để Terraform tạo toàn bộ hạ tầng)
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:terraform-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/compute.admin"

gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:terraform-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/iam.serviceAccountUser"

gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:terraform-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/iam.serviceAccountAdmin"

gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:terraform-sa@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/resourcemanager.projectIamAdmin"

# Tạo key JSON
gcloud iam service-accounts keys create terraform-sa-key.json \
  --iam-account="terraform-sa@${PROJECT_ID}.iam.gserviceaccount.com"
```

> **Tại sao cần 4 role?**
> - `compute.admin`: Tạo VM, VPC, Firewall, NAT, Load Balancer
> - `iam.serviceAccountUser`: Gán SA cho VM
> - `iam.serviceAccountAdmin`: Tạo SA mới (`gpu-node-sa`) cho VM
> - `resourcemanager.projectIamAdmin`: Gán IAM roles cho `gpu-node-sa` (logging, monitoring)

**Cách 2 — Qua Console:**

IAM & Admin → IAM → tìm SA → nhấp bút chì → thêm 4 role ở trên.

### Bước 1.4: Cấu hình credentials cho Terraform

**Không** hardcode path file trong `providers.tf`. Dùng biến môi trường:

```bash
# Git Bash / Linux
export GOOGLE_APPLICATION_CREDENTIALS="/path/to/terraform-sa-key.json"

# PowerShell
$env:GOOGLE_APPLICATION_CREDENTIALS = "C:\path\to\terraform-sa-key.json"
```

File [terraform-gcp/providers.tf](terraform-gcp/providers.tf) chỉ cần:

```hcl
provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}
```

Hoặc nếu dùng tài khoản cá nhân (không cần key file):

```bash
gcloud auth application-default login
```

### Bước 1.5: Xin tăng Quota GPU (nếu dùng phương án GPU)

GCP khóa GPU quota = 0 cho mọi project mới. Vào **Quotas** → tìm `NVIDIA T4 GPUs` → **Edit Quotas** → đặt = 1 → Submit.

> Quá trình duyệt có thể mất vài phút đến 24 giờ. Nếu bị từ chối, dùng **Phần 7** (CPU thay thế).

---

## Phần 2: Cài đặt môi trường Local

### Bước 2.1: Cài đặt gcloud CLI và xác thực

```bash
# Đăng nhập
gcloud auth login

# Cấp quyền Application Default (cho Terraform)
gcloud auth application-default login

# Set project
gcloud config set project <PROJECT_ID>
```

### Bước 2.2: Lấy Hugging Face Token (chỉ cần nếu chạy vLLM/Gemma)

1. Đăng nhập [Hugging Face](https://huggingface.co/) → Settings → Access Tokens → tạo token Read.
2. Đồng ý điều khoản trên trang model `google/gemma-4-E2B-it`.

Nếu chạy phương án CPU (XGBoost/LightGBM), đặt dummy token:

```bash
export TF_VAR_hf_token="dummy"
```

---

## Phần 3: Triển khai Hạ tầng với Terraform

### Bước 3.1: Thiết lập biến môi trường

```bash
export TF_VAR_project_id="ai-lab-16-gcp-494613"
export TF_VAR_hf_token="dummy"           # hoặc HF token thật nếu dùng GPU
export TF_VAR_machine_type="e2-standard-4"  # CPU thay thế, có sẵn rộng rãi
```

### Bước 3.2: Sửa image VM trong main.tf

Image gốc trong README (`common-cu121-debian-11`) đã bị xóa khỏi GCP. Dùng Debian 11 thay thế trong [terraform-gcp/main.tf](terraform-gcp/main.tf):

```hcl
boot_disk {
  initialize_params {
    image = "debian-cloud/debian-11"   # thay vì deeplearning-platform-release
    size  = 100
    type  = "pd-ssd"
  }
}
```

### Bước 3.3: Chọn zone có đủ tài nguyên

`us-central1-a` và `us-central1-b` thường hết tài nguyên cho `n2-standard-8`. Dùng `us-central1-f` hoặc truyền qua biến:

```bash
export TF_VAR_zone="us-central1-f"
```

Hoặc sửa default trong [terraform-gcp/variables.tf](terraform-gcp/variables.tf):

```hcl
variable "zone" {
  default = "us-central1-f"
}

variable "machine_type" {
  default = "e2-standard-4"   # 4 vCPU, 16GB RAM — có sẵn rộng rãi
}
```

> **Tại sao `e2-standard-4` thay vì `n2-standard-8`?**
> `e2-standard-4` rẻ hơn (~$0.134/giờ vs $0.382/giờ), có sẵn hầu hết các zone, và đủ dùng cho benchmark XGBoost/LightGBM trên creditcard.csv.

### Bước 3.4: Init và Apply

```bash
cd terraform-gcp
terraform init
terraform apply
```

Gõ `yes`. Hạ tầng GCP (VPC, NAT, Load Balancer) tạo thường < 5 phút.

---

## Phần 4: Kết nối vào VM và chạy Benchmark

### Bước 4.1: SSH vào VM qua IAP

```bash
gcloud compute ssh ai-gpu-node \
  --zone=us-central1-f \
  --project=ai-lab-16-gcp-494613 \
  --tunnel-through-iap
```

Lần đầu chạy sẽ tạo SSH key và cấu hình IAP tự động. Không cần file `.pem` hay Bastion Host.

### Bước 4.2: Cài môi trường Python trên VM

```bash
sudo apt-get update -y
sudo apt-get install -y python3 python3-pip python3-venv

pip3 install --upgrade pip
pip3 install xgboost scikit-learn pandas numpy kaggle

# Thêm vào PATH
export PATH="$HOME/.local/bin:$PATH"
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc

mkdir -p ~/ml-benchmark && cd ~/ml-benchmark
```

### Bước 4.3: Tải dataset từ Kaggle

**Lấy Kaggle API Key:**

1. Vào [kaggle.com](https://www.kaggle.com) → Account → Settings → API → **Create New Token** → tải `kaggle.json`
2. Thiết lập trên VM:

```bash
mkdir -p ~/.kaggle
cat > ~/.kaggle/kaggle.json << 'EOF'
{"username": "YOUR_KAGGLE_USERNAME", "key": "YOUR_KAGGLE_API_KEY"}
EOF
chmod 600 ~/.kaggle/kaggle.json

# Tải dataset Credit Card Fraud Detection
kaggle datasets download -d mlg-ulb/creditcardfraud --unzip -p ~/ml-benchmark/
```

### Bước 4.4: Upload benchmark.py từ máy local lên VM

Chạy lệnh này trên **máy local** (không phải trong SSH session):

```bash
gcloud compute scp /path/to/benchmark.py \
  <username>@ai-gpu-node:/home/<username>/ml-benchmark/ \
  --zone=us-central1-f \
  --project=ai-lab-16-gcp-494613 \
  --tunnel-through-iap
```

Thay `<username>` bằng kết quả của `whoami` khi SSH vào VM (thường là tên Google account dạng `hieutrantrung297_gmail_com`).

### Bước 4.5: Chạy benchmark

```bash
# Trong SSH session
cd ~/ml-benchmark
python3 benchmark.py
```

---

## Phần 5: Tiêu chí nộp bài

1. **Screenshot terminal** chạy `python3 benchmark.py` với toàn bộ output.
2. **Screenshot GCP Billing Reports** sau khi triển khai (Compute Engine, Cloud NAT, Load Balancing).
3. **Mã nguồn** thư mục `terraform-gcp/` đã chỉnh sửa.
4. **Báo cáo ngắn** (5–10 dòng): kết quả benchmark, lý do dùng CPU thay GPU nếu applicable.

---

## Phần 6: Dọn dẹp tài nguyên (BẮT BUỘC)

VM, Cloud NAT và External IP tính phí liên tục. Ngay sau khi chụp màn hình nộp bài:

```bash
cd terraform-gcp
terraform destroy
```

Gõ `yes`. Sau đó vào GCP Console → Compute Engine → kiểm tra không còn VM nào đang `Running`.

**Nếu `terraform destroy` thất bại**, xóa thủ công qua Cloud Shell:

```bash
# Xóa VM
gcloud compute instances delete ai-gpu-node --zone=us-central1-f --project=<PROJECT_ID> --quiet

# Xóa Cloud NAT và Router
gcloud compute routers nats delete ai-nat --router=ai-router --region=us-central1 --project=<PROJECT_ID> --quiet
gcloud compute routers delete ai-router --region=us-central1 --project=<PROJECT_ID> --quiet

# Xóa Load Balancer
gcloud compute forwarding-rules delete vllm-forwarding-rule --global --project=<PROJECT_ID> --quiet
gcloud compute target-http-proxies delete vllm-http-proxy --project=<PROJECT_ID> --quiet
gcloud compute url-maps delete vllm-url-map --project=<PROJECT_ID> --quiet
gcloud compute backend-services delete vllm-backend --global --project=<PROJECT_ID> --quiet

# Xóa VPC (sau khi xóa hết tài nguyên bên trong)
gcloud compute networks subnets delete ai-private-subnet --region=us-central1 --project=<PROJECT_ID> --quiet
gcloud compute networks delete ai-vpc --project=<PROJECT_ID> --quiet
```

---

## So sánh GCP vs AWS

| | GCP (lab này) | AWS (lab trước) |
|--|--|--|
| SSH vào VM private | IAP tunnel (`gcloud compute ssh --tunnel-through-iap`) | Bastion Host (EC2 t3.micro) |
| Chi phí Bastion | $0 | ~$0.01/giờ |
| NAT | Cloud NAT + Cloud Router | NAT Gateway (~$0.045/giờ) |
| Machine type dùng | `e2-standard-4` | `r5.2xlarge` |
| Image phổ biến | `debian-cloud/debian-11` | `ami-0102a36b3e9d5e4df` (Amazon Linux 2023) |
| Thời gian deploy | < 5 phút | ~5–10 phút |
