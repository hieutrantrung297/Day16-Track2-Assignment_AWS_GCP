# Day 16 — Track 2 Assignment: Cloud AI Environment Setup

Triển khai hạ tầng Cloud AI hoàn chỉnh trên **AWS** và **GCP** bằng Terraform (Infrastructure as Code), chạy benchmark ML (XGBoost) trên CPU instance.

---

## Cấu trúc project

```
.
├── terraform/                  # AWS infrastructure (Terraform)
│   ├── main.tf                 # VPC, Bastion, CPU Node, ALB, NAT Gateway
│   ├── variables.tf
│   ├── outputs.tf
│   ├── providers.tf
│   └── user_data.sh            # Script khởi động trên EC2
│
├── terraform-gcp/              # GCP infrastructure (Terraform)
│   ├── main.tf                 # VPC, Cloud NAT, CPU Node, Cloud Load Balancer
│   ├── variables.tf
│   ├── outputs.tf
│   ├── providers.tf
│   └── user_data.sh            # Script khởi động trên Compute Engine
│
├── benchmark.py                # XGBoost benchmark trên creditcard.csv
├── README_aws.md               # Hướng dẫn gốc — AWS
├── README_gcp.md               # Hướng dẫn gốc — GCP
├── README_aws_updated.md       # Hướng dẫn thực tế — AWS (có ghi lỗi & fix)
├── README_gcp_updated.md       # Hướng dẫn thực tế — GCP (có ghi lỗi & fix)
├── .env.example                # Template biến môi trường
└── .gitignore
```

---

## Kiến trúc AWS

```
Internet
    │
    ▼
[ALB - port 80]                  ← External Load Balancer
    │
    ▼
[Bastion Host — t3.micro]        ← Public Subnet (Ubuntu), SSH jump host
    │  SSH tunnel
    ▼
[CPU Node — r5.2xlarge]          ← Private Subnet (Amazon Linux 2023)
    │                               8 vCPU, 32 GB RAM
    ▼ (NAT Gateway)
[Internet]                       ← tải packages, dataset
```

**Tài nguyên:** VPC, 2 Public Subnets, 2 Private Subnets, NAT Gateway, Internet Gateway, ALB, Security Groups, EC2 Key Pair.

## Kiến trúc GCP

```
Internet
    │
    ▼
[External HTTP Load Balancer]    ← Cloud Load Balancing (port 80)
    │
    ▼
[CPU Node — e2-standard-4]       ← Private Subnet (Debian 11)
    │                               4 vCPU, 16 GB RAM
    ▼ (Cloud NAT + Cloud Router)
[Internet]                       ← tải packages, dataset
    │
[IAP TCP Tunnel]                 ← SSH qua gcloud (không cần Bastion Host)
```

**Tài nguyên:** VPC, Private Subnet, Cloud Router, Cloud NAT, Firewall Rules, Compute Engine, Instance Group, Health Check, Backend Service, URL Map, HTTP Proxy, Forwarding Rule.

---

## Benchmark ML

**Dataset:** [Credit Card Fraud Detection](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud) — 284,807 giao dịch thực tế.

**Model:** XGBoost binary classifier (phát hiện gian lận thẻ tín dụng).

**Metrics đo:**

| Metric | Mô tả |
|--------|-------|
| Load time | Thời gian đọc CSV vào RAM |
| Train time | Thời gian huấn luyện XGBoost |
| AUC-ROC | Độ chính xác phân loại |
| Accuracy / F1 / Precision / Recall | Các chỉ số đánh giá model |
| Inference latency (1 row) | Thời gian dự đoán 1 giao dịch |
| Throughput (1000 rows) | Số giao dịch/giây |

---

## Hướng dẫn triển khai nhanh

### AWS

```bash
# 1. Tạo SSH key
ssh-keygen -t rsa -b 4096 -f terraform/lab-key -N ""

# 2. Set credentials
export AWS_ACCESS_KEY_ID="..."
export AWS_SECRET_ACCESS_KEY="..."
export AWS_DEFAULT_REGION="us-east-1"

# 3. Deploy
cd terraform
terraform init
terraform apply

# 4. SSH vào CPU Node qua Bastion
ssh -i lab-key -J ubuntu@<BASTION_IP> ec2-user@<CPU_NODE_PRIVATE_IP>

# 5. Dọn dẹp
terraform destroy
```

### GCP

```bash
# 1. Xác thực
gcloud auth application-default login

# 2. Bật API
gcloud services enable compute.googleapis.com iam.googleapis.com \
  cloudresourcemanager.googleapis.com iap.googleapis.com

# 3. Set biến
export TF_VAR_project_id="your-project-id"
export TF_VAR_hf_token="dummy"

# 4. Deploy
cd terraform-gcp
terraform init
terraform apply

# 5. SSH vào VM qua IAP
gcloud compute ssh ai-gpu-node --zone=us-central1-f --tunnel-through-iap

# 6. Upload file
gcloud compute scp benchmark.py <user>@ai-gpu-node:/home/<user>/ml-benchmark/ \
  --zone=us-central1-f --tunnel-through-iap

# 7. Dọn dẹp
terraform destroy
```

---

## Chi phí thực tế (1 lần chạy lab)

### AWS (~2 giờ)
| Dịch vụ | Chi phí |
|---------|---------|
| EC2 r5.2xlarge | ~$2.90 |
| Elastic Load Balancer | ~$0.90 |
| NAT Gateway | ~$0.52 |
| **Tổng** | **~$4.32** |

### GCP (~1 giờ)
| Dịch vụ | Chi phí ước tính |
|---------|-----------------|
| Compute Engine e2-standard-4 | ~$0.13 |
| Cloud NAT | ~$0.04 |
| Cloud Load Balancing | ~$0.01 |
| **Tổng** | **~$0.18** |

---

## Lỗi thường gặp

Xem chi tiết trong:
- [README_aws_updated.md](README_aws_updated.md) — AWS errors & fixes
- [README_gcp_updated.md](README_gcp_updated.md) — GCP errors & fixes

---

## Yêu cầu

- Terraform >= 1.0
- AWS CLI + credentials có quyền EC2, VPC, IAM
- gcloud CLI + GCP Project có Billing bật
- Python 3.8+ (để chạy benchmark.py)
